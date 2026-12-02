"""Background workers: queue reminders, play sessions, the match feed and the weekly recap."""

import asyncio
import logging
from copy import deepcopy
from datetime import datetime, timezone
from zoneinfo import ZoneInfoNotFoundError

import discord

from services import weekly_recap, weekly_stats
from services.account_registry import iter_linked_accounts
from services.discord_helpers import get_or_fetch_channel
from services.errors import is_unexpected
from services.json_store import JsonStoreError
from services.match_history import cached_match_detail
from services.matchfeed_cycle import MatchFeedCycle
from services.valorant_api import account_region, stored_matches_path
from utils.formatting import parse_time
from utils.queue_schedule import next_queue_start
from utils.riot_id import riot_key

logger = logging.getLogger(__name__)


MATCHFEED_POLL_SECONDS = 120
PLAY_SESSION_SEEN_LIMIT = 100


class Worker:
    """Waits for the bot to be ready, then runs one cycle every `interval` seconds until the bot closes.

    An unexpected error is logged and the next cycle still runs, so one bad poll can't stop the task.
    """
    name = "worker"
    interval = 60
    subtract_runtime = False  # True: start cycles `interval` apart rather than sleeping `interval` after each

    def __init__(self, client, app):
        self.client = client
        self.app = app

    def start(self):
        return asyncio.create_task(self.run(), name=self.name)

    async def run(self):
        await self.client.wait_until_ready()
        loop = asyncio.get_running_loop()
        while not self.client.is_closed():
            started = loop.time()
            try:
                await self.run_once()
            except Exception:
                logger.exception("Background task %s failed", self.name)
            elapsed = loop.time() - started if self.subtract_runtime else 0
            await asyncio.sleep(max(1, self.interval - elapsed))

    async def run_once(self):
        raise NotImplementedError


class QueueReminderWorker(Worker):
    """Posts the lineup reminder 30 minutes before each server's scheduled queue."""
    name = "queue-reminders"
    interval = 60

    async def run_once(self):
        state = self.app.state
        now = datetime.now(timezone.utc)
        try:
            configs = state.load_queue_schedules()
        except JsonStoreError as exc:
            logger.warning("Queue reminder state is unavailable: %s", exc)
            return
        original_configs = deepcopy(configs)
        dirty = False
        for guild_id, config in configs.items():
            try:
                queue_start = next_queue_start(config, now)
                if not queue_start:
                    continue
                seconds_until = (queue_start.astimezone(timezone.utc) - now).total_seconds()
                local_date = queue_start.date().isoformat()
                if 0 < seconds_until <= 30 * 60 and config.get("last_reminder_date") != local_date:
                    await self.send_reminder(guild_id, config, queue_start)
                    config["last_reminder_date"] = local_date
                    dirty = True
            except (KeyError, ValueError, ZoneInfoNotFoundError, discord.DiscordException) as exc:
                logger.warning("Queue reminder failed for guild %s: %s", guild_id, exc)
        if dirty:
            try:
                state.save_queue_reminder_dates(configs, original_configs)
            except JsonStoreError as exc:
                logger.warning("Could not save queue reminder state: %s", exc)

    async def send_reminder(self, guild_id, config, queue_start):
        channel = await get_or_fetch_channel(self.client, int(config["channel_id"]))
        label = queue_start.strftime("%A %H:%M %Z")
        embed, picked_user_ids, lineup_file = await self.client.build_lineup_reminder(
            f"Queue reminder · {label}", "Queue window starts in about 30 minutes.", self.client.get_guild(int(guild_id))
        )
        mentions = " ".join(f"<@{uid}>" for uid in picked_user_ids)
        send_args = {
            "content": "Players with agent picks:" + (f" {mentions}" if mentions else " nobody has picked an agent yet."),
            "embed": embed,
            "allowed_mentions": discord.AllowedMentions(users=[discord.Object(id=uid) for uid in picked_user_ids]),
        }
        if lineup_file:
            send_args["file"] = lineup_file
        await channel.send(**send_args)


class PlaySessionWorker(Worker):
    """Posts match cards for /play sessions in servers that have no match feed."""
    name = "play-sessions"
    interval = 300

    async def run_once(self):
        state = self.app.state
        try:
            sessions = state.load_play_sessions()
            accounts = state.load_accounts()
            matchfeeds = state.load_matchfeeds()
        except JsonStoreError as exc:
            logger.warning("Play session state is unavailable: %s", exc)
            return
        identities = {key: state.play_session_identity(session) for key, session in sessions.items()}
        dirty = False
        for key, session in list(sessions.items()):
            if str(session.get("guild_id")) in matchfeeds:
                continue  # the global match feed owns auto-posts for this guild
            try:
                tracked = self.tracked_accounts(session, accounts)
                fresh = await self.new_matches(session, tracked)
                dirty = True
                channel = await get_or_fetch_channel(self.client, int(session["channel_id"]))
                for match_id, _, region in sorted(fresh, key=lambda item: item[1]):
                    await self.post_match(channel, match_id, region, tracked)
            except Exception as exc:
                logger.warning("Play session poll failed for channel %s: %s", key, exc, exc_info=is_unexpected(exc))
        if dirty:
            try:
                state.save_play_session_progress(sessions, identities)
            except JsonStoreError as exc:
                logger.warning("Could not save play session state: %s", exc)

    def tracked_accounts(self, session, accounts):
        """{riot key: (account, is_smurf)} for every linked account of the session's players."""
        queue_ids = {str(uid) for uid in session.get("players", [])}
        return {riot_key(account): (account, smurf)
                for uid, account, smurf in iter_linked_accounts(accounts) if uid in queue_ids}

    async def new_matches(self, session, tracked):
        """(match ID, start time, region) for matches since the session started that it hasn't posted.

        Marks every match it finds as seen, including ones from before the session, so each is checked once.
        """
        candidates = {}
        for account, _ in tracked.values():
            region = account_region(account, self.app.settings.affinity)
            data = await self.app.api.cached(stored_matches_path(region, account["name"], account["tag"]),
                                             240, mode="competitive", size=10)
            for item in data or []:
                match_id = (item.get("meta") or {}).get("id")
                if match_id:
                    candidates.setdefault(match_id, {"item": item, "region": region})
        seen = set(session.get("seen", []))
        since = parse_time(session.get("started_at"))
        fresh = []
        for match_id, candidate in candidates.items():
            if match_id in seen:
                continue
            seen.add(match_id)
            started = parse_time((candidate["item"].get("meta") or {}).get("started_at"))
            if started and since and started >= since:
                fresh.append((match_id, started, candidate["region"]))
        session["seen"] = list(seen)[-PLAY_SESSION_SEEN_LIMIT:]
        session["started_at"] = session.get("started_at") or datetime.now(timezone.utc).isoformat()
        return fresh

    async def post_match(self, channel, match_id, region, tracked):
        """Post the card for a match if any of the session's accounts played in it."""
        app = self.app
        detail = await cached_match_detail(app.cache.get, app.history.match_detail, match_id, region)
        participants = detail.get("players", [])
        ours = [{**player, "is_smurf": tracked[riot_key(player)][1]}
                for player in participants if riot_key(player) in tracked]
        if not ours:
            return
        team = ours[0].get("team_id")
        teammates = [p for p in participants if p.get("team_id") == team]
        recap_players = [player for player in ours if player.get("team_id") == team]
        # A smurf's recap focuses on the session's players; otherwise the whole team is summarised.
        summary_players = recap_players if any(player["is_smurf"] for player in recap_players) else None
        card = await app.images.play_match_image(detail, teammates, teammates, ours[0], summary_players=summary_players)
        await channel.send(file=card, allowed_mentions=discord.AllowedMentions.none())


class MatchFeedWorker(Worker):
    """Posts once per match when registered players appear, then rank-change cards."""
    name = "match-feed"
    interval = MATCHFEED_POLL_SECONDS
    subtract_runtime = True

    async def run_once(self):
        state = self.app.state
        try:
            feeds = state.load_matchfeeds()
            accounts = state.load_accounts()
            rank_states = state.load_rank_states()
        except JsonStoreError as exc:
            logger.warning("Match feed state is unavailable: %s", exc)
            return
        if feeds and accounts:
            await MatchFeedCycle(self.client, self.app, feeds, accounts, rank_states).run()


class WeeklyRecapWorker(Worker):
    """Posts last week's recap on Sunday evening, warming the API cache shortly before the week closes."""
    name = "weekly-recap"
    interval = 60

    def __init__(self, client, app):
        super().__init__(client, app)
        self.prefetched_for = None  # week end whose data is already cached

    async def run_once(self):
        app = self.app
        sources = app.weekly_recap_sources()
        now = datetime.now(timezone.utc)
        upcoming = weekly_stats.next_week_end(now)
        if self.prefetched_for != upcoming:
            accounts = app.state.load_accounts()
            lead = weekly_stats.prefetch_lead(weekly_stats.unique_account_count(accounts))
            if now >= upcoming - lead and app.state.load_matchfeeds():
                self.prefetched_for = upcoming
                await weekly_recap.prefetch_weekly_recap(
                    accounts, cached_api=app.api.cached, is_cached=app.api.is_cached, history=app.history.history,
                    load_summaries=app.premier.load_summaries, affinity=app.settings.affinity,
                    start=weekly_stats.week_start_for(upcoming), end=upcoming)
                now = datetime.now(timezone.utc)
        await weekly_recap.run_weekly_recap(client=self.client, now=now, save_weekly_recaps=app.state.save_weekly_recaps,
                                            **sources)


WORKERS = (QueueReminderWorker, PlaySessionWorker, MatchFeedWorker, WeeklyRecapWorker)

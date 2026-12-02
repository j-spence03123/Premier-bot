"""Background workers: queue reminders, the match feed and the weekly recap."""

import asyncio
import logging
from copy import deepcopy
from datetime import datetime, timezone
from zoneinfo import ZoneInfoNotFoundError

import discord

from services import weekly_recap, weekly_stats
from services.discord_helpers import get_or_fetch_channel
from services.json_store import JsonStoreError
from services.matchfeed_cycle import MatchFeedCycle
from services.valorant_api import background_requests
from utils.queue_schedule import next_queue_start

logger = logging.getLogger(__name__)


MATCHFEED_POLL_SECONDS = 120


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
        with background_requests():  # commands go ahead of this worker's API requests
            await self._run()

    async def _run(self):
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


WORKERS = (QueueReminderWorker, MatchFeedWorker, WeeklyRecapWorker)

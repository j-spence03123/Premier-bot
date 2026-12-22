"""Background workers: queue reminders, the match feed, bet pings, the weekly recap and the website sync."""

from __future__ import annotations

import asyncio
import logging
from copy import deepcopy
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any
from zoneinfo import ZoneInfoNotFoundError

import discord

from services.bet_pings import ping_new_bets
from services.discord_helpers import get_or_fetch_channel
from services.json_store import JsonStoreError
from services.matchfeed_cycle import MatchFeedCycle
from services.site_sync import RequestBudget, SiteSync
from services.valorant_api import background_requests
from utils.queue_schedule import next_queue_start
from website.premier_state import STATUSES, PremierState
from website.store import SiteStore

if TYPE_CHECKING:
    from app import App
    from bot import BotClient

logger = logging.getLogger(__name__)


MATCHFEED_POLL_SECONDS = 120


class Worker:
    """Waits for the bot to be ready, then runs one cycle every `interval` seconds until the bot closes.

    An unexpected error is logged and the next cycle still runs, so one bad poll can't stop the task.
    """
    name = "worker"
    interval = 60
    subtract_runtime = False  # True: start cycles `interval` apart rather than sleeping `interval` after each

    def __init__(self, client: BotClient, app: App):
        self.client = client
        self.app = app

    def start(self) -> asyncio.Task:
        return asyncio.create_task(self.run(), name=self.name)

    async def run(self) -> None:
        with background_requests():  # commands go ahead of this worker's API requests
            await self._run()

    async def _run(self) -> None:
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

    async def run_once(self) -> None:
        raise NotImplementedError


class QueueReminderWorker(Worker):
    """Posts the lineup reminder 30 minutes before each server's scheduled queue."""
    name = "queue-reminders"
    interval = 60

    async def run_once(self) -> None:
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

    async def send_reminder(self, guild_id: str, config: dict[str, Any], queue_start: datetime) -> None:
        channel = await get_or_fetch_channel(self.client, int(config["channel_id"]))
        label = queue_start.strftime("%A %H:%M %Z")
        embed, picked_user_ids, lineup_file = await self.client.build_lineup_reminder(
            f"Queue reminder · {label}", "Queue window starts in about 30 minutes.", self.client.get_guild(int(guild_id))
        )
        mentions = " ".join(f"<@{uid}>" for uid in picked_user_ids)
        answers = await asyncio.get_running_loop().run_in_executor(None, self.website_availability, guild_id,
                                                                   queue_start)
        send_args = {
            "content": "Players with agent picks:" + (f" {mentions}" if mentions else " nobody has picked an agent yet.")
            + (f"\n{answers}" if answers else ""),
            "embed": embed,
            "allowed_mentions": discord.AllowedMentions(users=[discord.Object(id=uid) for uid in picked_user_ids]),
        }
        if lineup_file:
            send_args["file"] = lineup_file
        await channel.send(**send_args)


    def website_availability(self, guild_id: str, queue_start: datetime) -> str | None:
        """The website's availability answers for this queue window, as one line; None when there are none."""
        settings = self.app.settings
        path = getattr(settings, "premier_state_file", None)
        if str(getattr(settings, "site_guild_id", None) or "") != str(guild_id) or path is None or not path.exists():
            return None
        window = queue_start.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        try:
            answers = PremierState(path).availability([window]).get(window) or {}
        except Exception as exc:  # the reminder matters more than the extra line
            logger.warning("Website availability unavailable for the queue reminder: %s", exc)
            return None
        counts = {status: sum(value == status for value in answers.values()) for status in STATUSES}
        if not any(counts.values()):
            return None
        return (f"Website availability: {counts['available']} available, {counts['maybe']} maybe, "
                f"{counts['unavailable']} unavailable.")


class MatchFeedWorker(Worker):
    """Posts once per match when registered players appear, then rank-change cards."""
    name = "match-feed"
    interval = MATCHFEED_POLL_SECONDS
    subtract_runtime = True

    async def run_once(self) -> None:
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


class BetPingWorker(Worker):
    """Tells players in the match feed channel when someone bets on them on the website."""
    name = "bet-pings"
    interval = 15

    async def run_once(self) -> None:
        try:
            await ping_new_bets(self.client, self.app)
        except JsonStoreError as exc:
            logger.warning("Match feed state is unavailable for bet pings: %s", exc)


class WeeklyRecapWorker(Worker):
    """Posts last week's recap on Sunday evening, warming the API cache shortly before the week closes."""
    name = "weekly-recap"
    interval = 60

    async def run_once(self) -> None:
        recap = self.app.weekly_recap
        await recap.prefetch_if_due(datetime.now(timezone.utc))
        await recap.post_due(self.client, datetime.now(timezone.utc))


class SiteSyncWorker(Worker):
    """Publishes the squad website's data every SITE_SYNC_SECONDS, when SITE_GUILD_ID is set."""
    name = "site-sync"
    subtract_runtime = True

    def __init__(self, client: BotClient, app: App):
        super().__init__(client, app)
        settings = app.settings
        self.interval = settings.site_sync_seconds
        self.store = SiteStore(settings.site_db_file) if settings.site_guild_id else None
        self.premier_state = PremierState(settings.premier_state_file) if settings.site_guild_id else None

    async def _run(self) -> None:
        if self.store is None:
            logger.info("Website sync is off; set SITE_GUILD_ID to publish website data")
            return
        await super()._run()

    async def run_once(self) -> None:
        settings = self.app.settings
        assert self.store is not None and settings.site_guild_id
        await SiteSync(self.client, self.app, self.store, settings.site_guild_id,
                       budget=RequestBudget(settings.site_request_budget), premier_state=self.premier_state).run()


WORKERS = (QueueReminderWorker, MatchFeedWorker, BetPingWorker, WeeklyRecapWorker, SiteSyncWorker)

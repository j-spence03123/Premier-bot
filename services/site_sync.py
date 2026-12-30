"""Publish the squad website's data during scheduled syncs.

A sync reads the account registry, keeps the accounts of members of the website's Discord server (the same
people /registeredusers lists), and publishes their ranks, matches and scoreboards to the site store in one
transaction. It reuses what the bot already fetched: the match feed refreshes every linked account's match
history and rank every poll, and saves match details for 30 days, so most syncs make no HenrikDev requests.
Anything still missing is fetched through the same client, so it shares the bot's rate limit and waits behind
commands, and at most ``budget`` requests are made per sync; the rest is picked up by later syncs.

A sync that can't trust what it sees (the registry is unreadable, or Discord can't confirm who is in the server)
publishes nothing, so the website keeps the last good data and shows when it last updated.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta, timezone
from typing import TYPE_CHECKING, Any

import discord

from services.account_registry import account_puuid, iter_linked_accounts
from services.discord_helpers import find_guild_members
from services.errors import is_unexpected
from services.match_history import cached_match_detail, match_detail_key, peek_match_detail
from services.matchfeed_cycle import MATCHFEED_CACHE_SECONDS
from services.premier_sync import AI_INSIGHTS_PER_SYNC, PremierSync, write_insight
from services.recap_store import pick_recaps
from services.valorant_api import (
    RequestPacer,
    account_region,
    is_not_found,
    mmr_history_path,
    mmr_path,
    stored_matches_path,
    stored_mmr_history_path,
)
from utils.riot_id import riot_key
from website.build import (
    DETAIL_VERSION,
    asset_catalog,
    current_rank,
    parse_detail,
    rank_points_v1,
    rank_points_v2,
    stored_match,
)
from website.premier_state import PremierState
from website.store import SiteStore

if TYPE_CHECKING:
    from app import App

logger = logging.getLogger(__name__)

# Requests shared with the match feed are saved with the feed's TTL, so the feed's own refresh is unchanged.
SHARED_TTL = MATCHFEED_CACHE_SECONDS
# A response the feed saved within this long is recent enough for the website.
REUSE_SECONDS = 15 * 60
# The feed's own match history request; asking for the same thing means sharing its cached copy.
HISTORY_PARAMS: dict[str, Any] = {"mode": "competitive", "size": 10}
# Older games and RR changes are backfilled a page of this many at a time, until the account's stored history runs
# out; pages already saved are reused for a day. (The page size must stay the same: saved progress counts pages.)
BACKFILL_SIZE = 30
BACKFILL_TTL = 86400
HISTORY_KINDS = ("matches", "rr")
# Scoreboards are looked up for matches up to this old; HenrikDev may not have older ones anyway.
DETAIL_LOOKBACK = timedelta(days=30)
# A recent match without an RR entry yet makes the sync check the RR history again.
RR_LOOKBACK = timedelta(days=1)


class SyncFailed(RuntimeError):
    """The sync can't trust what it sees, so it publishes nothing."""


class RequestBudget:
    """How many HenrikDev requests this sync may still make."""

    def __init__(self, limit: int):
        self.left = limit
        self.skipped = 0

    def take(self) -> bool:
        if self.left <= 0:
            self.skipped += 1
            return False
        self.left -= 1
        return True


def _is_manager(member: Any) -> bool:
    """Team managers on the website are the server's administrators, as for /assignagent and the imports."""
    permissions = getattr(member, "guild_permissions", None)
    return bool(getattr(permissions, "administrator", False))


def _iso(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


class SiteSync:
    """One website sync."""

    def __init__(self, client: discord.Client, app: App, store: SiteStore, guild_id: str, *,
                 budget: RequestBudget, pacer: RequestPacer | None = None,
                 premier_state: PremierState | None = None, ai_insights: bool = True):
        self.premier_state = premier_state
        self.ai_insights = ai_insights
        self.client = client
        self.app = app
        self.store = store
        self.guild_id = guild_id
        self.budget = budget
        self.pacer = pacer or RequestPacer()

    async def run(self, now: datetime | None = None) -> bool:
        """Collect and publish; on failure keep the published data and note the failed attempt."""
        now = now or datetime.now(timezone.utc)
        loop = asyncio.get_running_loop()
        try:
            snapshot = await self.collect(now)
            await loop.run_in_executor(None, self.store.publish, snapshot)
        except Exception as exc:
            reason = str(exc) if isinstance(exc, SyncFailed) else f"{type(exc).__name__}: {exc}"
            logger.warning("Website sync failed; the site keeps its last good data: %s", reason,
                           exc_info=is_unexpected(exc) and not isinstance(exc, SyncFailed))
            try:
                await loop.run_in_executor(None, self.store.record_failure, _iso(now), reason)
            except Exception:
                logger.exception("Could not record the failed website sync")
            return False
        logger.info("Website sync published %d members and %d accounts (%d requests left, %d deferred)",
                    len(snapshot["members"]), len(snapshot["accounts"]), self.budget.left, self.budget.skipped)
        if self.ai_insights:
            try:
                await self.write_insights(now)
            except Exception as exc:
                logger.warning("Premier insights weren't refreshed: %s", exc, exc_info=is_unexpected(exc))
        return True

    async def write_insights(self, now: datetime) -> int:
        """Ask the AI to word the insights whose facts changed since they were last written, a few per sync.
        Pages show the plain-statistics version of any insight without a current AI version."""
        from website.premier_views import insight_requests
        from website.store import open_reader
        loop = asyncio.get_running_loop()

        def wanted() -> list[tuple[str, dict[str, Any], str]]:
            with open_reader(self.store.path) as reader:
                return insight_requests(reader)

        requests = await loop.run_in_executor(None, wanted)
        known = await loop.run_in_executor(None, self.store.insight_hashes)
        written = 0
        for key, facts, digest in requests:
            if written >= AI_INSIGHTS_PER_SYNC:
                break
            if known.get(key) == digest:
                continue
            answer = await write_insight(self.app, facts)
            if answer is None:
                return written  # AI is off or unavailable: try again next sync
            await loop.run_in_executor(None, self.store.save_insight, key, digest, answer[0], answer[1], _iso(now))
            written += 1
        return written

    # ---------- API ----------
    async def get(self, path: str, max_age: float, ttl: float | None = SHARED_TTL, **params: Any) -> Any:
        """A recent saved response, else a request if the budget allows, else an older saved one, else None."""
        found, data = self.app.api.recent(path, max_age, **params)
        if found:
            return data
        if not self.budget.take():
            return self.app.api.recent(path, float("inf"), **params)[1]
        if not self.app.api.is_cached(path, **params):
            await self.pacer.wait()
        try:
            return await self.app.api.cached(path, ttl, **params)
        except Exception as exc:
            logger.warning("Website sync request failed for %s: %s", path.split("/")[3], exc,
                           exc_info=is_unexpected(exc))
            return None

    async def get_detail(self, match_id: str, region: str | None) -> Any:
        entry = self.app.cache.peek(match_detail_key(match_id))
        if isinstance(entry, dict) and isinstance(entry.get("data"), dict):
            return entry["data"]
        if not self.budget.take():
            return None
        if not self.app.cache.is_fresh(match_detail_key(match_id)):
            await self.pacer.wait()
        try:
            return await cached_match_detail(self.app.cache.get, self.app.history.match_detail, match_id, region)
        except Exception as exc:
            logger.warning("Website sync could not fetch match %s: %s", match_id, exc, exc_info=is_unexpected(exc))
            return None

    # ---------- Collecting ----------
    async def collect(self, now: datetime) -> dict[str, Any]:
        accounts = self.app.state.load_accounts()  # an unreadable registry fails the sync
        guild = self.client.get_guild(int(self.guild_id))
        if guild is None:
            raise SyncFailed("The bot can't see the website's Discord server; check SITE_GUILD_ID")
        linked = [(int(uid), account, smurf) for uid, account, smurf in iter_linked_accounts(accounts)
                  if uid.isdecimal()]
        try:
            members = await find_guild_members(guild, (uid for uid, _, _ in linked))
        except discord.HTTPException as exc:
            raise SyncFailed(f"Couldn't check the server member list: {exc}") from exc
        state = await asyncio.get_running_loop().run_in_executor(None, self.store.sync_state, DETAIL_VERSION)

        ordered = sorted(members, key=lambda uid: (members[uid].display_name.casefold(), uid))
        snapshot: dict[str, Any] = {
            "synced_at": _iso(now), "guild_name": getattr(guild, "name", "") or "",
            "members": [{"discord_id": str(uid), "display_name": members[uid].display_name} for uid in ordered],
            "accounts": [], "matches": [], "rows": [], "details": {}, "rank_points": [], "catalog": None,
        }
        collected = []
        positions: dict[int, int] = {}
        for uid, account, smurf in linked:
            if uid not in members:
                continue
            positions[uid] = positions.get(uid, -1) + 1
            region = account_region(account, self.app.settings.affinity)
            collected.append((uid, account, smurf, positions[uid], region,
                              await self.collect_account(account, region, state, now)))

        matches: dict[str, dict[str, Any]] = {}
        regions: dict[str, str] = {}
        for _, _, _, _, region, data in collected:
            for match, row in data["entries"]:
                matches.setdefault(match["match_id"], match)
                regions.setdefault(match["match_id"], match.get("region") or region)
                snapshot["rows"].append({"match_id": match["match_id"], "puuid": data["puuid"], "row": row})
            snapshot["rank_points"].extend({**point, "puuid": data["puuid"]} for point in data["points"])

        # Scoreboards: new matches first, then older ones still missing, newest first, within the budget.
        squad = {data["puuid"] for *_, data in collected if data["puuid"]}
        wanted = [match_id for match_id, match in sorted(matches.items(), key=lambda item: item[1]["started_at"],
                                                         reverse=True) if match_id not in state["detailed"]]
        cutoff = _iso(now - DETAIL_LOOKBACK)
        for row in state["missing_detail"]:
            if row["match_id"] not in matches and (row["started_at"] or "") >= cutoff:
                wanted.append(row["match_id"])
                regions.setdefault(row["match_id"], row["region"] or self.app.settings.affinity)
        for match_id in wanted:
            started = matches.get(match_id, {}).get("started_at") or ""
            if started and started < cutoff:
                continue
            detail = await self.get_detail(match_id, regions.get(match_id))
            parsed = parse_detail(detail) if isinstance(detail, dict) else None
            if not parsed:
                continue
            match, document, rows = parsed
            matches[match_id] = {**matches.get(match_id, {}), **{k: v for k, v in match.items() if v is not None}}
            snapshot["details"][match_id] = document
            # Every linked account in the match gets its row, even one whose own history missed the match.
            for puuid, row in rows.items():
                if puuid in squad:
                    snapshot["rows"].append({"match_id": match_id, "puuid": puuid, "row": row})

        # Scoreboards stored in an older format are rebuilt from match details the bot still has cached: no requests.
        for match_id in state["outdated_detail"]:
            if match_id in snapshot["details"]:
                continue
            cached = peek_match_detail(self.app.cache, match_id)
            parsed = parse_detail(cached) if isinstance(cached, dict) else None
            if parsed:
                snapshot["details"][match_id] = parsed[1]

        # Older games, page by page, with whatever budget is left after the current data.
        backfilling: dict[str, tuple[dict[str, Any], str]] = {}
        for _, account, _, _, region, data in collected:
            if data["puuid"]:
                backfilling.setdefault(data["puuid"], (account, region))
        pages = {puuid: dict(state["pages"].get(puuid) or {kind: 1 for kind in HISTORY_KINDS}) for puuid in backfilling}
        for puuid, (entries, points) in (await self.backfill(backfilling, pages)).items():
            for match, row in entries:
                matches.setdefault(match["match_id"], match)
                snapshot["rows"].append({"match_id": match["match_id"], "puuid": puuid, "row": row})
            snapshot["rank_points"].extend({**point, "puuid": puuid} for point in points)

        for uid, account, smurf, position, region, data in collected:
            snapshot["accounts"].append({
                "discord_id": str(uid), "slot": "smurf" if smurf else "main", "position": position,
                "puuid": data["puuid"], "riot_key": riot_key(account), "name": data["name"], "tag": data["tag"],
                "region": region, "rank": data["rank"], "pages": pages.get(data["puuid"] or ""),
                "history_checked": data["history_checked"],
            })
        snapshot["matches"] = list(matches.values())
        snapshot["recaps"] = self.recaps()
        snapshot["catalog"] = await self.catalog()
        snapshot["managers"] = [str(uid) for uid, member in members.items() if _is_manager(member)]
        snapshot["premier"] = await self.collect_premier(now, squad | set(backfilling), state.get("premier") or {})
        return snapshot

    async def collect_premier(self, now: datetime, squad: set[str], stored: dict[str, Any]) -> dict[str, Any] | None:
        """The Premier part of the snapshot, or None (keeping the last good Premier data) if it fails."""
        try:
            premier = PremierSync(self, self.premier_state)
            data = await premier.collect(now, squad, stored)
            data["scouts"] = await premier.scouts(now, stored.get("scouts") or {})
            return data
        except Exception as exc:
            logger.warning("Website sync couldn't collect Premier data; keeping the last good copy: %s", exc,
                           exc_info=is_unexpected(exc))
            return None

    async def collect_account(self, account: dict[str, Any], region: str, state: dict[str, Any],
                              now: datetime) -> dict[str, Any]:
        """Rank, recent matches and RR history for one linked account."""
        name, tag = account["name"], account["tag"]
        mmr = await self.get(mmr_path(region, name, tag), REUSE_SECONDS)
        rank = current_rank(mmr, now)
        resolved = (mmr.get("account") or {}) if isinstance(mmr, dict) else {}
        history = await self.get(stored_matches_path(region, name, tag), REUSE_SECONDS, **HISTORY_PARAMS)
        entries, puuids = [], []
        for item in history if isinstance(history, list) else []:
            parsed = stored_match(item) if isinstance(item, dict) else None
            if parsed:
                match, row, puuid = parsed
                entries.append((match, row))
                puuids.append(puuid)
        puuid = account_puuid(account) or str(resolved.get("puuid") or "").lower() or next(filter(None, puuids), None)
        # get() falls back on an older response, or nothing, so ask whether this one is as recent as it should be.
        checked = isinstance(history, list) and self.app.api.recent(
            stored_matches_path(region, name, tag), REUSE_SECONDS, **HISTORY_PARAMS)[0]
        # Rows from a history are that player's own, so they're only kept once the account's PUUID is known.
        data = {"puuid": puuid, "name": resolved.get("name") or name, "tag": resolved.get("tag") or tag,
                "rank": rank, "entries": entries if puuid else [], "points": [],
                "history_checked": _iso(now - timedelta(seconds=REUSE_SECONDS)) if checked else None}
        if not puuid:
            return data
        ranked = state["ranked"].get(puuid)
        recent = _iso(now - RR_LOOKBACK)
        awaiting_rr = [match["match_id"] for match, _ in entries
                       if match["started_at"] >= recent and match["match_id"] not in (ranked or ())]
        if ranked is None or awaiting_rr:
            rr_history = await self.get(mmr_history_path(region, name, tag), SHARED_TTL if awaiting_rr else REUSE_SECONDS)
            data["points"] = rank_points_v1(rr_history)
        return data

    async def backfill(self, accounts: dict[str, tuple[dict[str, Any], str]],
                       pages: dict[str, dict[str, int | None]]) -> dict[str, tuple[list, list]]:
        """PUUID -> (match entries, RR points) from the next pages of each account's stored history.

        ``pages`` holds each account's next page of match and RR history, or None once that history is complete,
        and is moved on past every page read. Accounts take turns, a page each, so every history fills in at the
        same pace; when the budget runs out (or a request fails) the rest waits for the next sync.
        """
        found: dict[str, tuple[list, list]] = {puuid: ([], []) for puuid in accounts}
        queue = [(puuid, kind) for puuid in accounts for kind in HISTORY_KINDS if pages[puuid][kind]]
        while queue:
            more = []
            for puuid, kind in queue:
                account, region = accounts[puuid]
                page = pages[puuid][kind] or 1
                status, items = await self.history_page(kind, account, region, page)
                if status == "later":
                    continue
                entries, points = found[puuid]
                if kind == "matches":
                    for item in items:
                        parsed = stored_match(item) if isinstance(item, dict) else None
                        if parsed:
                            entries.append(parsed[:2])
                else:
                    points.extend(rank_points_v2(items))
                pages[puuid][kind] = page + 1 if status == "more" else None
                if status == "more":
                    more.append((puuid, kind))
            queue = more
        return found

    async def history_page(self, kind: str, account: dict[str, Any], region: str, page: int) -> tuple[str, list]:
        """One page of an account's stored match ("matches") or RR ("rr") history, as ("more", items) when a full
        page came back, ("end", items) for the last page, or ("later", []) to try again next sync."""
        name, tag = account["name"], account["tag"]
        if kind == "matches":
            path, params = stored_matches_path(region, name, tag), {"mode": "competitive", "size": BACKFILL_SIZE}
        else:
            path, params = stored_mmr_history_path(region, name, tag), {"size": BACKFILL_SIZE}
        params["page"] = page
        saved, data = self.app.api.recent(path, BACKFILL_TTL, **params)
        if not saved:
            if not self.budget.take():
                saved, data = self.app.api.recent(path, float("inf"), **params)
                if not saved:
                    return "later", []
            else:
                if not self.app.api.is_cached(path, **params):
                    await self.pacer.wait()
                try:
                    data = await self.app.api.cached(path, BACKFILL_TTL, **params)
                except Exception as exc:
                    if page > 1 and is_not_found(exc):  # the player exists, so this page is past the end
                        return "end", []
                    logger.warning("Website sync couldn't backfill %s for %s#%s (page %d): %s", kind, name, tag, page,
                                   exc, exc_info=is_unexpected(exc))
                    return "later", []
        items = data if isinstance(data, list) else []
        return ("more" if len(items) >= BACKFILL_SIZE else "end"), items

    def recaps(self) -> dict[str, dict[str, Any]]:
        """The match feed's saved recaps that this server posted; none rather than a failed sync."""
        try:
            return pick_recaps(self.app.state.load_recaps(), self.guild_id)
        except Exception as exc:
            logger.warning("Website sync couldn't read the match feed's recaps: %s", exc, exc_info=is_unexpected(exc))
            return {}

    async def catalog(self) -> dict[str, Any] | None:
        """Agent, rank and map art and the act calendar from valorant-api.com (not HenrikDev), or None to keep the
        saved one."""
        try:
            icon_maps = await self.app.assets.icon_maps()
            maps = await self.app.assets.map_catalog()
            acts = await self.app.assets.acts()
        except Exception as exc:
            logger.warning("Website asset catalog unavailable: %s", exc, exc_info=is_unexpected(exc))
            return None
        return asset_catalog(icon_maps, maps, acts)


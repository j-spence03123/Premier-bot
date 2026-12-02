"""Premier season, ranks, match summaries and scoreboard images."""

import asyncio
import logging
from functools import partial

import discord

from graphics.schedule import render_schedule_card
from graphics.scoreboard import draw_scoreboard
from services.errors import is_unexpected
from services.json_store import JsonStoreError, read_json
from services.valorant_api import mmr_path
from utils.formatting import parse_time
from utils.statistics import summarise_match

logger = logging.getLogger(__name__)


class PremierService:
    """Reads season.json and builds Premier summaries and images from the HenrikDev API."""

    def __init__(self, *, match_history, assets, cache, cached_api, affinity, team_name, season_file):
        self.match_history = match_history
        self.assets = assets
        self.cache = cache
        self.cached_api = cached_api
        self.affinity = affinity
        self.team_name = team_name
        self.season_file = season_file

    def load_season(self):
        """season.json, or None when it is missing or unreadable."""
        try:
            return read_json(self.season_file, None)
        except JsonStoreError as exc:
            logger.warning("Could not load season configuration: %s", exc)
            return None

    def season_maps(self):
        season = self.load_season()
        return [w["map"] for w in season["weeks"] if "Playoffs" not in w["map"]] if season else []

    def summarise(self, detail, members, premier_team_id=None, premier_team_name=None, premier_team_tag=None):
        return summarise_match(detail, members, premier_team_id, premier_team_name, premier_team_tag, self.team_name)

    async def load_summaries(self, matches):
        """(match, summary) pairs, with {'error': ...} for matches that could not be loaded."""
        members = await self.match_history.team_members()

        async def one(match):
            async def build():
                return self.summarise(await self.match_history.match_detail(match["id"]), members)
            try:
                return match, await self.cache.get(f"summary5:{match['id']}", None, build)
            except Exception as exc:
                logger.warning("Match summary unavailable for %s: %s", match["id"], exc, exc_info=is_unexpected(exc))
                return match, {"error": str(exc)}

        return await asyncio.gather(*(one(m) for m in matches))

    async def current_rank(self, name, tag):
        """(tier id, tier name) from the v3 MMR endpoint, cached 6 hours."""
        if not name or not tag:
            return None
        try:
            data = await self.cached_api(mmr_path(self.affinity, name, tag), 6 * 3600)
        except Exception as exc:
            logger.warning("Current rank unavailable for %s#%s: %s", name, tag, exc, exc_info=is_unexpected(exc))
            return None
        current = (data.get("current") or {}) if isinstance(data, dict) else {}
        tier = current.get("tier") or {}
        return tier.get("id") or 0, tier.get("name") or "Unrated"

    async def render_scoreboard(self, summary, filename):
        summary = {**summary, "rows": [dict(r) for r in summary["rows"]],
                   "enemy_rows": [dict(r) for r in summary["enemy_rows"]]}
        rows = summary["rows"] + summary["enemy_rows"]
        ranks = await asyncio.gather(*(self.current_rank(r.get("name"), r.get("tag")) for r in rows))
        for row, rank in zip(rows, ranks):
            if rank:
                row["tier"], row["tier_name"] = rank
        try:
            maps = await self.assets.icon_maps()
        except Exception as exc:
            logger.warning("Scoreboard icon catalog unavailable: %s", exc, exc_info=is_unexpected(exc))
            maps = {"agents": {}, "tiers": {}}
        keys, jobs = [], []
        for row in rows:
            keys.append(("a", row["agent_id"]))
            jobs.append(self.assets.icon_img(maps["agents"].get(row["agent_id"]), 44))
            keys.append(("t", row["tier"]))
            jobs.append(self.assets.icon_img(maps["tiers"].get(str(row["tier"])), 32))
        icons = dict(zip(keys, await asyncio.gather(*jobs)))
        try:
            map_path = await self.assets.map_art(summary.get("map_id"), summary.get("map", ""))
        except Exception as exc:
            logger.warning("Scoreboard map art unavailable: %s", exc, exc_info=is_unexpected(exc))
            map_path = None
        loop = asyncio.get_running_loop()
        image = await loop.run_in_executor(None, draw_scoreboard, summary, icons, map_path)
        return discord.File(image, filename=filename)

    async def season_results(self, season):
        """{week start: {"wins", "losses", "points"}} for weeks with Premier matches in the team history."""
        weeks = [week for week in (season or {}).get("weeks", []) if week.get("start") and week.get("end")]
        if not weeks:
            return {}
        first, last = min(week["start"] for week in weeks), max(week["end"] for week in weeks)
        entries = []
        for match in await self.match_history.history():
            started = parse_time(match.get("started_at"))
            if started and first <= started.date().isoformat() <= last:
                entries.append((started.date().isoformat(), match))
        if not entries:
            return {}
        pairs = await self.load_summaries([match for _, match in entries])
        results = {}
        for (day, match), (_, summary) in zip(entries, pairs):
            week = next((week for week in weeks if week["start"] <= day <= week["end"]), None)
            if not week or not isinstance(summary, dict) or "error" in summary:
                continue
            row = results.setdefault(week["start"], {"wins": 0, "losses": 0, "points": None})
            row["wins" if summary.get("won") else "losses"] += 1
            if "points_after" in match:
                row["points"] = (row["points"] or 0) + (match.get("points_after") or 0) - (match.get("points_before") or 0)
        return results

    async def schedule_card_file(self, season, today, *, picks=None, queue=None):
        """The schedule card; ``picks`` are this week's agent names and ``queue`` is (chips, time zone label)."""
        try:
            week_results = await self.season_results(season)
        except Exception as exc:
            logger.warning("Season results unavailable for the schedule: %s", exc, exc_info=is_unexpected(exc))
            week_results = {}
        pick_icons = {}
        if picks:
            try:
                catalog = await self.assets.icon_maps()
                uuid_by_name = {name.casefold(): uuid for uuid, name in catalog.get("agent_names", {}).items()}
                names = list(dict.fromkeys(str(agent).casefold() for agent in picks))
                urls = [catalog.get("agents", {}).get(uuid_by_name.get(name, "")) for name in names]
                loaded = await asyncio.gather(*(self.assets.icon_img(url, 72) for url in urls))
                pick_icons = dict(zip(names, loaded))
            except Exception as exc:
                logger.warning("Schedule agent icons unavailable: %s", exc, exc_info=is_unexpected(exc))
        map_art = {}
        try:
            catalog = await self.assets.map_catalog()
            by_name = {str(item.get("displayName", "")).casefold(): item for item in catalog}
            jobs = {}
            for week in season.get("weeks", []):
                map_name = week.get("map", "")
                map_uuid = (by_name.get(map_name.casefold()) or {}).get("uuid")
                if map_uuid:
                    jobs[map_name.casefold()] = self.assets.map_background_path(map_uuid, map_name)
            paths = await asyncio.gather(*jobs.values()) if jobs else []
            map_art = dict(zip(jobs.keys(), paths))
        except Exception as exc:
            logger.warning("Schedule map art unavailable: %s", exc, exc_info=is_unexpected(exc))
        loop = asyncio.get_running_loop()
        buffer = await loop.run_in_executor(None, partial(render_schedule_card, season, map_art, today,
                                                          week_results=week_results, picks=picks,
                                                          pick_icons=pick_icons, queue=queue))
        return discord.File(buffer, filename="premier-schedule.png")

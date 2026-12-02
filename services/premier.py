"""Premier season, ranks, match summaries and scoreboard images."""

import asyncio
import logging

import discord

from graphics.schedule import render_schedule_card
from graphics.scoreboard import draw_scoreboard
from services.errors import is_unexpected
from services.json_store import JsonStoreError, read_json
from services.valorant_api import mmr_path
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
                return match, await self.cache.get(f"summary4:{match['id']}", None, build)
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
            jobs.append(self.assets.icon_img(maps["agents"].get(row["agent_id"]), 36))
            keys.append(("t", row["tier"]))
            jobs.append(self.assets.icon_img(maps["tiers"].get(str(row["tier"])), 30))
        icons = dict(zip(keys, await asyncio.gather(*jobs)))
        loop = asyncio.get_running_loop()
        image = await loop.run_in_executor(None, draw_scoreboard, summary, icons)
        return discord.File(image, filename=filename)

    async def schedule_card_file(self, season, today):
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
        buffer = await loop.run_in_executor(None, render_schedule_card, season, map_art, today)
        return discord.File(buffer, filename="premier-schedule.png")

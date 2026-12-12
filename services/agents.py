"""Agent picks for each Premier map and the planned lineup card."""

import asyncio
import logging
from contextlib import nullcontext
from datetime import datetime, timezone
from functools import partial

import discord

from graphics.lineup import render_lineup_card
from services.errors import is_unexpected

logger = logging.getLogger(__name__)

FALLBACK_AGENTS = (
    "Astra", "Breach", "Brimstone", "Chamber", "Clove", "Cypher", "Deadlock", "Fade", "Gekko", "Harbor",
    "Iso", "Jett", "KAY/O", "Killjoy", "Neon", "Omen", "Phoenix", "Raze", "Reyna", "Sage", "Skye",
    "Sova", "Tejo", "Viper", "Vyse", "Waylay", "Yoru",
)
LINEUP_SIZE = 5


def matching_map_key(data, map_name):
    normalized = map_name.strip().casefold()
    return next((key for key in data if key.strip().casefold() == normalized), map_name)


def week_pick_key(week, guild_id):
    return f"week:{guild_id}:{week['start']}:{week['map'].casefold()}"


def pick_storage_key(data, map_name, week, guild_id):
    if week and guild_id:
        key = week_pick_key(week, guild_id)
        if key in data:
            return key
    return matching_map_key(data, map_name)


def find_lineup_week(season, *, map_name="", label=""):
    weeks = (season or {}).get("weeks", [])
    if label:
        label = label.strip().casefold()
        return next((week for week in weeks if label in (week["label"].casefold(), week["start"])), None)
    today = datetime.now(timezone.utc).date().isoformat()
    if not map_name:
        return next((week for week in weeks if week["end"] >= today), None)
    matching = [week for week in weeks if week["map"].casefold() == map_name.strip().casefold()]
    return next((week for week in matching if week["end"] >= today), matching[-1] if matching else None)


class AgentService:
    """Saves agent picks per map and week, and renders the lineup card."""

    def __init__(self, *, load_agents, save_agents, load_season, assets, lock_agents=None):
        self.load_agents = load_agents
        self.lock_agents = lock_agents or nullcontext
        self.save_agents = save_agents
        self.load_season = load_season
        self.assets = assets

    async def names(self):
        """Playable agent names, or the built-in list when valorant-api.com is slow or down."""
        try:
            maps = await asyncio.wait_for(self.assets.icon_maps(), timeout=2.5)
            names = sorted(maps.get("agent_names", {}).values())
            if names:
                return names
        except Exception as exc:
            logger.warning("Agent list unavailable; using the built-in list: %s", exc, exc_info=is_unexpected(exc))
        return list(FALLBACK_AGENTS)

    def current_week(self):
        return find_lineup_week(self.load_season())

    def resolve_map(self, text):
        """Map name from typed text (matched against season.json), or this week's map."""
        season = self.load_season()
        if text:
            if not season:
                return text.strip().title()
            return next((w["map"] for w in season["weeks"] if w["map"].lower() == text.strip().lower()), None)
        week = self.current_week()
        return week["map"] if week else None

    def assign(self, map_name, user_id, agent, *, guild_id=None):
        """Save a pick. Returns (error message or None, number of picks on that map)."""
        week = find_lineup_week(self.load_season(), map_name=map_name)
        with self.lock_agents():
            return self._assign(map_name, user_id, agent, week, guild_id)

    def _assign(self, map_name, user_id, agent, week, guild_id):
        data = self.load_agents()
        storage_key = pick_storage_key(data, map_name, week, guild_id)
        picks = data.setdefault(storage_key, {})
        user_id = str(user_id)
        for uid, taken in picks.items():
            if uid != user_id and taken.lower() == agent.lower():
                return f"{agent} is already taken on {map_name} by <@{uid}>. Pick another agent.", len(picks)
        if (week and storage_key == week_pick_key(week, guild_id) and user_id not in picks
                and len(picks) >= LINEUP_SIZE):
            return f"The planned lineup on {map_name} already has five players.", len(picks)
        picks[user_id] = agent
        self.save_agents(data)
        return None, len(picks)

    async def lineup_card_file(self, map_name, week_label, slots):
        agent_icons = {}
        try:
            catalog = await self.assets.icon_maps()
            uuid_by_name = {name.casefold(): uuid for uuid, name in catalog.get("agent_names", {}).items()}
            icon_jobs = {}
            for slot in slots:
                agent = slot.get("agent")
                if not agent:
                    continue
                agent_uuid = uuid_by_name.get(agent.casefold())
                url = catalog.get("agents", {}).get(agent_uuid) if agent_uuid else None
                if url and agent.casefold() not in icon_jobs:
                    icon_jobs[agent.casefold()] = self.assets.icon_img(url, 120)
            loaded_icons = await asyncio.gather(*icon_jobs.values()) if icon_jobs else []
            agent_icons = dict(zip(icon_jobs.keys(), loaded_icons))
        except Exception as exc:
            logger.warning("Lineup agent icons unavailable: %s", exc, exc_info=is_unexpected(exc))
        try:
            map_path = await self.assets.map_art(None, map_name)
        except Exception as exc:
            logger.warning("Lineup map art unavailable: %s", exc, exc_info=is_unexpected(exc))
            map_path = None
        loop = asyncio.get_running_loop()
        buffer = await loop.run_in_executor(None, partial(render_lineup_card, map_name, week_label, slots, agent_icons,
                                                          map_path=map_path))
        return discord.File(buffer, filename="lineup.png")

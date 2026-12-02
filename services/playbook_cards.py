"""Playbook map menus and the images shown for a strategy."""

import asyncio
import logging
import re
from functools import partial
from pathlib import Path

import discord

from graphics.playbook_card import render_playbook_card, render_strategy_card
from services.errors import is_unexpected
from services.playbook_store import PlaybookDataError

logger = logging.getLogger(__name__)

LOCAL_MAP_ART = Path(__file__).resolve().parents[1] / "assets" / "playbook_maps"


class PlaybookCards:
    """Lists playbook maps and renders strategy cards with their tactical map."""

    def __init__(self, *, playbook_service, assets, competitive_maps):
        self.playbook_service = playbook_service
        self.assets = assets
        self.competitive_maps = tuple(competitive_maps)

    async def menu_maps(self):
        """The competitive map pool, without duplicates, sorted for menus."""
        unique = {}
        for name in self.competitive_maps:
            if name:
                unique.setdefault(name.casefold(), name)
        return sorted(unique.values(), key=str.casefold)

    def find_map(self, maps, map_name):
        """The menu map matching map_name, or a map that only has saved strategies (e.g. rotated out)."""
        if not map_name:
            return None
        key = map_name.strip().casefold()
        picked = next((name for name in maps if name.casefold() == key), None)
        if picked:
            return picked
        return next((s["map"] for s in self.playbook_service.list() if s["map"].casefold() == key), None)

    async def diagram_file(self, strategy, *, header=True):
        """The strategy's uploaded image, or its markers drawn on a top-down map (with a title unless ``header`` is off)."""
        diagram = strategy.get("diagram") or {}
        if image_asset := diagram.get("image_asset"):
            try:
                image_path = self.playbook_service.image_path(image_asset)
                if image_path.is_file():
                    return discord.File(image_path, filename="playbook-map." + image_path.suffix.lstrip("."))
            except (OSError, PlaybookDataError):
                pass
        if not (diagram.get("markers") or []):
            return None
        map_name = strategy.get("map", "")
        slug = re.sub("[^a-z0-9]+", "-", map_name.casefold()).strip("-")
        local_path = LOCAL_MAP_ART / f"{slug}.png"
        background = local_path if slug and local_path.is_file() else None
        if background is None:
            try:
                catalog = await self.assets.map_catalog()
                entry = next((item for item in catalog
                              if str(item.get("displayName", "")).casefold() == map_name.casefold()), {})
                background = await self.assets.icon_img(entry.get("displayIcon"), 928)
            except Exception as exc:
                logger.warning("Playbook map image unavailable: %s", exc, exc_info=is_unexpected(exc))
        if background is None:
            return None
        loop = asyncio.get_running_loop()
        buffer = await loop.run_in_executor(None, partial(render_playbook_card, map_name, strategy.get("side", ""),
                                                          strategy.get("name", ""), background,
                                                          diagram.get("markers", []), header=header))
        return discord.File(buffer, filename="playbook-map.png") if buffer else None

    async def role_icons(self, page_text):
        """Icons for agents named at the start of numbered lines ("1. Jett — entry"), keyed by agent name."""
        lines = [re.sub(r"^\s*\d+[.)]\s*", "", line).casefold() for line in str(page_text or "").splitlines()
                 if re.match(r"^\s*\d+[.)]\s", line)]
        if not lines:
            return {}
        try:
            catalog = await self.assets.icon_maps()
        except Exception as exc:
            logger.warning("Agent icons unavailable for playbook roles: %s", exc, exc_info=is_unexpected(exc))
            return {}
        wanted = {name: uuid for uuid, name in catalog.get("agent_names", {}).items()
                  if any(line.startswith(name.casefold()) for line in lines)}
        loaded = await asyncio.gather(*(self.assets.icon_img(catalog.get("agents", {}).get(uuid), 80)
                                        for uuid in wanted.values()))
        return {name: icon for name, icon in zip(wanted, loaded) if icon is not None}

    async def strategy_file(self, strategy, page_text):
        """(card file, whether it includes a map image) for one page of a strategy."""
        diagram_file = await self.diagram_file(strategy, header=False)
        image_bytes = None
        if diagram_file:
            try:
                image_bytes = await asyncio.to_thread(diagram_file.fp.read)
            finally:
                diagram_file.close()
        loop = asyncio.get_running_loop()
        agent_icons = await self.role_icons(page_text)
        buffer = await loop.run_in_executor(None, render_strategy_card, strategy, page_text, image_bytes, agent_icons)
        return discord.File(buffer, filename="playbook.png"), bool(image_bytes)

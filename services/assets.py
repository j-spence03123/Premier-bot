"""valorant-api.com catalogues and the local cache of icons and map art."""

import asyncio
import hashlib
import logging
from datetime import datetime, timezone

from graphics.assets import load_icon_image
from services.errors import is_unexpected
from utils.formatting import parse_time

logger = logging.getLogger(__name__)

VALORANT_API = "https://valorant-api.com/v1"


class AssetService:
    """Fetches game content from valorant-api.com and keeps downloaded images in icon_dir."""

    def __init__(self, cache, icon_dir, *, load_image=load_icon_image):
        self.cache = cache
        self.icon_dir = icon_dir
        self._load_image = load_image
        self._locks = {}
        self._session = None

    def bind_session(self, session):
        """Use the bot-owned HTTP session, opened in setup_hook."""
        self._session = session

    @property
    def session(self):
        if self._session is None:
            raise RuntimeError("Asset HTTP session is not ready")
        return self._session

    async def _get_json(self, url):
        async with self.session.get(url) as response:
            response.raise_for_status()
            return await response.json()

    async def icon_maps(self):
        """Agent image URLs and rank tier icons, cached a week."""

        async def fetch():
            agents_data, tiers_data = await asyncio.gather(
                self._get_json(f"{VALORANT_API}/agents?isPlayableCharacter=true"),
                self._get_json(f"{VALORANT_API}/competitivetiers"),
            )
            agents, tiers = agents_data["data"], tiers_data["data"]

            def portraits(agent):
                return (agent.get("displayIcon"), agent.get("bustPortrait"),
                        agent.get("killfeedPortrait"), agent.get("fullPortrait"))

            def role(agent):
                data = agent.get("role") or {}
                return {"name": data.get("displayName"), "icon": data.get("displayIcon")} if data else None

            return {
                "agent_roles": {a["uuid"].lower(): role(a) for a in agents},
                "agent_portraits": {a["uuid"].lower(): a.get("fullPortrait") or a.get("bustPortrait") for a in agents},
                "agent_colours": {a["uuid"].lower(): ["#" + c[:6] for c in (a.get("backgroundGradientColors") or [])
                                                      if isinstance(c, str) and len(c) >= 6][:4] for a in agents},
                "agents": {a["uuid"].lower(): next((url for url in portraits(a) if url), None) for a in agents},
                "agent_icon_urls": {a["uuid"].lower(): list(dict.fromkeys(url for url in portraits(a) if url))
                                    for a in agents},
                "agent_names": {a["uuid"].lower(): a["displayName"] for a in agents},
                "tiers": {str(t["tier"]): t.get("smallIcon") for t in tiers[-1]["tiers"]},
            }

        try:
            return await self.cache.get("icons:maps7", 7 * 86400, fetch)
        except Exception as exc:
            logger.warning("Agent and rank icon catalog unavailable (%s); trying the older saved copy", exc, exc_info=is_unexpected(exc))
            return await self.cache.get("icons:maps2", None, fetch)

    async def icon_img(self, url, size):
        """A downloaded image resized to size, or None when it can't be loaded."""
        if not url:
            return None
        path = self.icon_dir / (hashlib.md5(url.encode()).hexdigest() + ".png")
        try:
            async with self._locks.setdefault(url, asyncio.Lock()):
                if not path.exists():
                    async with self.session.get(url) as response:
                        if response.status != 200:
                            return None
                        path.write_bytes(await response.read())
            loop = asyncio.get_running_loop()
            return await loop.run_in_executor(None, self._load_image, path, size)
        except Exception as exc:
            logger.warning("Icon unavailable from %s: %s", url, exc, exc_info=is_unexpected(exc))
            return None

    async def map_catalog(self):
        """Every map from valorant-api.com, cached a week."""

        async def fetch():
            return (await self._get_json(f"{VALORANT_API}/maps")).get("data", [])

        return await self.cache.get("valorant:map-catalog", 7 * 86400, fetch)

    async def map_background_path(self, map_uuid, map_name="Unknown"):
        """Path to the map's splash art, downloading it the first time."""
        path = self.icon_dir / f"map_{map_uuid}.jpg"
        if path.exists():
            return path
        try:
            map_info = (await self._get_json(f"{VALORANT_API}/maps/{map_uuid}")).get("data", {})
            image_url = map_info.get("splash") or map_info.get("listViewIcon")
            if image_url:
                async with self.session.get(image_url) as response:
                    response.raise_for_status()
                    path.write_bytes(await response.read())
        except Exception as exc:
            logger.warning("Map art unavailable for %s: %s", map_name, exc, exc_info=is_unexpected(exc))
            return None
        return path if path.exists() else None

    async def agent_art(self, agent_id, agent_name):
        """Agent icon, looked up by name when the ID is missing."""
        if not agent_id:
            try:
                catalog = await self.icon_maps()
            except Exception as exc:
                logger.warning("Agent catalog unavailable for %s's icon: %s", agent_name, exc, exc_info=is_unexpected(exc))
                catalog = {}
            by_name = {name.casefold(): uuid for uuid, name in catalog.get("agent_names", {}).items()}
            agent_id = by_name.get(str(agent_name).casefold())
        if not agent_id:
            return None
        return await self.icon_img(f"https://media.valorant-api.com/agents/{agent_id}/displayicon.png", 112)

    async def tier_art(self, tier_id):
        """Small rank badge for a competitive tier id, or None when it can't be loaded."""
        try:
            url = (await self.icon_maps()).get("tiers", {}).get(str(tier_id))
        except Exception as exc:
            logger.warning("Rank icon catalog unavailable for tier %s: %s", tier_id, exc, exc_info=is_unexpected(exc))
            return None
        return await self.icon_img(url, 64)

    async def map_art(self, map_id, map_name):
        """Splash art path for a map, looked up by name in the map catalog, falling back to its ID."""
        try:
            catalog = await self.map_catalog()
        except Exception as exc:
            logger.warning("Map catalog unavailable for %s's art: %s", map_name, exc, exc_info=is_unexpected(exc))
            catalog = []
        by_name = {str(item.get("displayName", "")).casefold(): item.get("uuid") for item in catalog or []}
        map_uuid = by_name.get(str(map_name).casefold()) or map_id
        return await self.map_background_path(map_uuid, map_name) if map_uuid else None

    async def acts(self):
        """VALORANT acts that have started, newest first."""

        async def fetch():
            return (await self._get_json(f"{VALORANT_API}/seasons")).get("data", [])

        data = await self.cache.get("valorant:acts", 86400, fetch)
        now = datetime.now(timezone.utc)
        parents = {item.get("uuid"): item.get("displayName") for item in data if item.get("uuid")}
        acts = []
        for item in data:
            if not (item.get("type") or "").casefold().endswith("act"):
                continue
            start = parse_time(item.get("startTime"))
            end = parse_time(item.get("endTime"))
            if not start or not end:
                continue
            if start.tzinfo is None:
                start = start.replace(tzinfo=timezone.utc)
            if end.tzinfo is None:
                end = end.replace(tzinfo=timezone.utc)
            if start <= now:
                acts.append({"id": item.get("uuid") or item.get("id"),
                             "name": item.get("displayName") or item.get("name") or "VALORANT Act",
                             "episode": parents.get(item.get("parentUuid")) or None,
                             "start": start, "end": end})
        return sorted(acts, key=lambda act: act["start"], reverse=True)

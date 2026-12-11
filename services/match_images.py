"""Load assets and render match and rank announcement images."""

import asyncio
import logging

import discord

from graphics.match_card import card_recap_text, draw_play_result
from graphics.rank_change import draw_rank_change_card
from services.ai_recap import generate_recap, recap_with_deadline
from services.errors import is_unexpected
from services.local_recap import local_matchfeed_recap
from services.squad_lore import squad_callback_used

logger = logging.getLogger(__name__)


class MatchCardFile(discord.File):
    __slots__ = ("squad_callback_used", "recap")


class MatchImageService:
    """Renders match feed and rank change cards, asking the recap writer for the match story."""

    def __init__(self, *, assets, groq_api_key=None, groq_model=None, write_recap=generate_recap,
                 recap_deadline=None, draw_match=draw_play_result, draw_rank_change=draw_rank_change_card):
        self.assets = assets
        self.groq_api_key = groq_api_key
        self.groq_model = groq_model
        self.write_recap = write_recap
        self.recap_deadline = recap_deadline
        self.draw_match = draw_match
        self.draw_rank_change = draw_rank_change
        self._session = None

    def bind_session(self, session):
        """Use the bot-owned HTTP session (for Groq), opened in setup_hook."""
        self._session = session

    async def _map_art(self, detail):
        map_data = (detail.get("metadata", {}).get("map") or {})
        map_uuid = map_data.get("id") or map_data.get("uuid")
        map_name = map_data.get("name", "Unknown")
        return await self.assets.map_background_path(map_uuid, map_name) if map_uuid else None

    async def _players_with_art(self, queued_players):
        raw_agents = [p.get("agent") or p.get("character") or {} for p in queued_players]
        needs_catalog = any(
            not ((agent.get("id") or agent.get("uuid")) if isinstance(agent, dict) else "")
            for agent in raw_agents
        )
        catalog = {}
        if needs_catalog:
            try:
                catalog = await self.assets.icon_maps()
            except Exception as exc:
                logger.warning("Agent catalog unavailable; loading by player agent IDs: %s", exc, exc_info=is_unexpected(exc))
        ids_by_name = {name.casefold(): agent_id for agent_id, name in catalog.get("agent_names", {}).items()}
        icon_jobs = {}
        agent_names_by_puuid = {}
        for player in queued_players:
            agent_obj = player.get("agent") or player.get("character") or {}
            if isinstance(agent_obj, dict):
                agent_name = agent_obj.get("name") or agent_obj.get("display_name") or agent_obj.get("displayName") or ""
                raw_agent_id = agent_obj.get("id") or agent_obj.get("uuid") or ""
            else:
                agent_name, raw_agent_id = str(agent_obj), ""
            agent_id = str(raw_agent_id).lower()
            if agent_id not in catalog.get("agents", {}):
                agent_id = ids_by_name.get(agent_name.casefold(), agent_id)
            direct_icon_url = f"https://media.valorant-api.com/agents/{agent_id}/displayicon.png" if agent_id else None
            icon_urls = ([
                direct_icon_url,
                f"https://media.valorant-api.com/agents/{agent_id}/bustportrait.png",
                f"https://media.valorant-api.com/agents/{agent_id}/killfeedportrait.png",
            ] if direct_icon_url else [])
            icon_urls.extend(catalog.get("agent_icon_urls", {}).get(agent_id) or [catalog.get("agents", {}).get(agent_id)])
            icon_urls = list(dict.fromkeys(url for url in icon_urls if url))
            puuid = player.get("puuid")
            if icon_urls and puuid:
                agent_names_by_puuid[puuid] = agent_name
                async def fetch_agent_icon(urls=icon_urls):
                    for url in urls:
                        image = await self.assets.icon_img(url, 96)
                        if image is not None:
                            return image
                    return None
                icon_jobs[puuid] = fetch_agent_icon()
        loaded = await asyncio.gather(*icon_jobs.values()) if icon_jobs else []
        icons_by_puuid = dict(zip(icon_jobs, loaded))
        missing = [agent_names_by_puuid[puuid] for puuid, icon in icons_by_puuid.items() if icon is None]
        if missing:
            logger.warning("Agent art unavailable for match card: %s", ", ".join(missing))
        # Keep rendering input local; API response objects remain unchanged.
        return [dict(p, _play_icon=icons_by_puuid.get(p.get("puuid"))) for p in queued_players]

    async def play_match_image(self, detail, queued_players, all_teammates, representative, summary_players=None,
                               tone="no_filter", *, footer=None, recap_context=None, discord_names=None,
                               squad_context=None):
        focus = summary_players if summary_players is not None else all_teammates
        path, render_players, recap = await asyncio.gather(
            self._map_art(detail),
            self._players_with_art(queued_players),
            recap_with_deadline(self.write_recap(
                self._session, self.groq_api_key, self.groq_model, detail, focus, representative,
                registered_only=summary_players is not None, tone=tone, recap_context=recap_context,
                squad_context=squad_context,
            ), self.recap_deadline),
        )
        written_by_ai = bool(recap)
        if not recap:
            recap = local_matchfeed_recap(detail, focus, representative, recap_context=recap_context,
                                         squad_context=squad_context, tone=tone)
        buffer = await asyncio.to_thread(self.draw_match, detail, render_players, all_teammates,
                                         representative, path, recap, summary_players, tone, footer, "",
                                         discord_names)
        card = MatchCardFile(buffer, filename="match.png")
        card.squad_callback_used = squad_callback_used(squad_context, f"{recap['headline']} {recap['recap']}")
        # The recap as the card shows it, for the website (the match feed saves it once the card is posted).
        card.recap = {**card_recap_text(recap, focus, discord_names), "ai": written_by_ai}
        return card

    async def rank_change_image(self, player_name, from_id, from_name, to_id, to_name, direction,
                                from_rr=None, to_rr=None, rr_change=None, *, context=None):
        """Build a rank-change card in the same dark, coral-accented style as match cards."""
        try:
            tier_icons = (await self.assets.icon_maps()).get("tiers", {})
        except Exception as exc:
            logger.warning("Rank icon catalog unavailable: %s", exc, exc_info=is_unexpected(exc))
            tier_icons = {}
        old_icon, new_icon = await asyncio.gather(
            self.assets.icon_img(tier_icons.get(str(from_id)), 132),
            self.assets.icon_img(tier_icons.get(str(to_id)), 132),
        )
        loop = asyncio.get_running_loop()
        buffer = await loop.run_in_executor(
            None, self.draw_rank_change, player_name, from_name, to_name, direction, old_icon, new_icon,
            from_rr, to_rr, rr_change, context
        )
        return discord.File(buffer, filename="rank-change.png")

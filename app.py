"""The bot's services, built once from Settings and shared by commands and background tasks."""

from __future__ import annotations

import functools
from dataclasses import dataclass
from datetime import datetime, timezone

import aiohttp
import anthropic

from config import Settings
from services import clutch_store, weekly_recap
from services.accounts import AccountService
from services.agents import AgentService
from services.ai_recap import CLAUDE_RECAP_DEADLINE_SECONDS, RECAP_DEADLINE_SECONDS, generate_recap
from services.assets import AssetService
from services.bot_state import BotState
from services.cache import SqliteCache
from services.google_sheet_import import read_google_sheet
from services.match_history import MatchHistoryService, peek_match_detail
from services.match_images import MatchImageService
from services.playbook_cards import PlaybookCards
from services.playbook_service import PlaybookService
from services.premier import PremierService
from services.valorant_api import CachedApi, HenrikDevClient


@dataclass(eq=False)
class App:
    settings: Settings
    state: BotState
    cache: SqliteCache
    henrik: HenrikDevClient
    api: CachedApi
    claude: anthropic.AsyncAnthropic | None
    history: MatchHistoryService
    assets: AssetService
    images: MatchImageService
    premier: PremierService
    agents: AgentService
    accounts: AccountService
    playbooks: PlaybookService
    playbook_cards: PlaybookCards
    http_session: aiohttp.ClientSession | None = None

    def bind_session(self, session):
        """Share the bot's HTTP session, opened in setup_hook, with every service that makes requests."""
        self.http_session = session
        for service in (self.henrik, self.assets, self.images):
            service.bind_session(session)

    async def close(self):
        """Release clients and save pending cache changes; the bot closes the HTTP session itself."""
        if self.claude is not None:
            await self.claude.close()
        await self.cache.close()

    async def read_google_sheet(self, link):
        return await read_google_sheet(self.http_session, link)

    def peek_match_detail(self, match_id):
        return peek_match_detail(self.cache, match_id)

    def record_clutches(self, match_id, started, detail, riot_keys):
        """Save linked players' clutch rounds from a match feed scan for the weekly recap awards."""
        store = clutch_store.record_match(self.state.load_clutches(), match_id, started,
                                          clutch_store.match_clutches(detail, riot_keys), datetime.now(timezone.utc))
        self.state.save_clutches(store)

    def weekly_recap_sources(self):
        """Where the weekly recap reads its data, shared by the posting loop and the admin preview."""
        return dict(
            load_matchfeeds=self.state.load_matchfeeds, load_accounts=self.state.load_accounts,
            load_weekly_recaps=self.state.load_weekly_recaps, cached_api=self.api.cached,
            is_cached=self.api.is_cached, history=self.history.history, load_summaries=self.premier.load_summaries,
            affinity=self.settings.affinity, groq_api_key=self.settings.groq_api_key,
            groq_model=self.settings.groq_model, map_art=self.assets.map_art, agent_art=self.assets.agent_art,
            load_clutches=self.state.load_clutches, peek_detail=self.peek_match_detail,
        )

    async def preview_weekly_recap(self, guild, previous=False):
        return await weekly_recap.preview_weekly_recap(
            guild, now=datetime.now(timezone.utc), previous=previous, http_session=self.http_session,
            **self.weekly_recap_sources(),
        )


def build_app(settings: Settings) -> App:
    state = BotState(settings)
    cache = SqliteCache(settings.cache_file, settings.legacy_cache_file)
    henrik = HenrikDevClient(settings.api_base, settings.henrik_api_key, max_concurrency=3)
    api = CachedApi(henrik, cache)
    claude = (anthropic.AsyncAnthropic(api_key=settings.anthropic_api_key, timeout=25.0, max_retries=1)
              if settings.anthropic_api_key and settings.recap_provider == "claude" else None)
    history = MatchHistoryService(api.cached, api.get, settings.affinity, settings.roster, settings.team_id,
                                  settings.team_name, settings.team_tag)
    assets = AssetService(cache, settings.icon_dir)
    images = MatchImageService(
        assets=assets, groq_api_key=settings.groq_api_key, groq_model=settings.groq_recap_model,
        write_recap=functools.partial(generate_recap, claude_client=claude, claude_model=settings.claude_recap_model,
                                      claude_effort=settings.claude_recap_effort),
        recap_deadline=CLAUDE_RECAP_DEADLINE_SECONDS if claude else RECAP_DEADLINE_SECONDS,
    )
    premier = PremierService(match_history=history, assets=assets, cache=cache, cached_api=api.cached,
                             affinity=settings.affinity, team_name=settings.team_name, season_file=settings.season_file)
    playbooks = PlaybookService(settings.playbook_file)
    return App(
        settings=settings, state=state, cache=cache, henrik=henrik, api=api, claude=claude, history=history,
        assets=assets, images=images, premier=premier,
        agents=AgentService(load_agents=state.load_agents, save_agents=state.save_agents,
                            load_season=premier.load_season, assets=assets),
        accounts=AccountService(load_accounts=state.load_accounts),
        playbooks=playbooks,
        playbook_cards=PlaybookCards(playbook_service=playbooks, assets=assets,
                                     competitive_maps=settings.competitive_maps),
    )

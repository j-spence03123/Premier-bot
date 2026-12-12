"""The bot's services, built once from Settings and shared by commands and background tasks."""

from __future__ import annotations

import functools
from dataclasses import dataclass
from datetime import datetime, timezone

import aiohttp
import anthropic

from config import Settings
from services import clutch_store, recap_store
from services.accounts import AccountService
from services.agents import AgentService
from services.ai_recap import CLAUDE_RECAP_DEADLINE_SECONDS, RECAP_DEADLINE_SECONDS, generate_recap
from services.assets import AssetService
from services.bot_state import BotState
from services.cache import SqliteCache
from services.google_sheet_import import read_google_sheet
from services.match_history import MatchHistoryService
from services.match_images import MatchImageService
from services.playbook_cards import PlaybookCards
from services.playbook_service import PlaybookService
from services.premier import PremierService
from services.valorant_api import CachedApi, HenrikDevClient
from services.weekly_recap import WeeklyRecapService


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
    weekly_recap: WeeklyRecapService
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

    def record_clutches(self, match_id, started, detail, riot_keys):
        """Save linked players' clutch rounds from a match feed scan for the weekly recap awards."""
        store = clutch_store.record_match(self.state.load_clutches(), match_id, started,
                                          clutch_store.match_clutches(detail, riot_keys), datetime.now(timezone.utc))
        self.state.save_clutches(store)

    def record_recap(self, match_id, started, guild_key, recap, tone):
        """Save a posted match card's recap for the website."""
        store = recap_store.record_recap(self.state.load_recaps(), match_id, started, guild_key, recap, tone,
                                         datetime.now(timezone.utc))
        self.state.save_recaps(store)

    async def preview_weekly_recap(self, guild, previous=False):
        return await self.weekly_recap.preview(guild, datetime.now(timezone.utc), previous=previous,
                                               http_session=self.http_session)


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
        agents=AgentService(load_agents=state.load_agents, save_agents=state.save_agents, lock_agents=state.lock_agents,
                            load_season=premier.load_season, assets=assets),
        accounts=AccountService(load_accounts=state.load_accounts),
        playbooks=playbooks,
        playbook_cards=PlaybookCards(playbook_service=playbooks, assets=assets,
                                     competitive_maps=settings.competitive_maps),
        weekly_recap=WeeklyRecapService(state=state, api=api, match_history=history, premier=premier, assets=assets,
                                        cache=cache, affinity=settings.affinity, groq_api_key=settings.groq_api_key,
                                        groq_model=settings.groq_model),
    )

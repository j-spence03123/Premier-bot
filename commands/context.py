"""The services and bot features that command Cogs use."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from discord import app_commands

from config import Settings
from services.accounts import AccountService
from services.agents import AgentService
from services.assets import AssetService
from services.bot_state import BotState
from services.cache import SqliteCache
from services.match_history import MatchHistoryService
from services.match_images import MatchImageService
from services.playbook_cards import PlaybookCards
from services.playbook_service import PlaybookService
from services.premier import PremierService
from services.valorant_api import CachedApi

if TYPE_CHECKING:
    from app import App


@dataclass(frozen=True, slots=True)
class CommandContext:
    """Dependencies used by command handlers and their autocomplete callbacks."""
    settings: Settings
    state: BotState
    cache: SqliteCache
    api: CachedApi
    history: MatchHistoryService
    assets: AssetService
    images: MatchImageService
    premier: PremierService
    agents: AgentService
    accounts: AccountService
    playbooks: PlaybookService
    playbook_cards: PlaybookCards
    tree: app_commands.CommandTree
    display_name: Callable[[Any, int], Awaitable[str]]
    build_lineup_reminder: Callable[..., Awaitable[Any]]
    read_google_sheet: Callable[[str], Awaitable[str]]
    preview_weekly_recap: Callable[..., Awaitable[Any]]

    @classmethod
    def for_bot(cls, app: App, bot) -> CommandContext:
        """Context for Cogs on a bot that provides display_name, build_lineup_reminder and a command tree."""
        return cls(
            settings=app.settings, state=app.state, cache=app.cache, api=app.api, history=app.history,
            assets=app.assets, images=app.images, premier=app.premier, agents=app.agents, accounts=app.accounts,
            playbooks=app.playbooks, playbook_cards=app.playbook_cards, tree=bot.tree,
            display_name=bot.display_name, build_lineup_reminder=bot.build_lineup_reminder,
            read_google_sheet=app.read_google_sheet, preview_weekly_recap=app.preview_weekly_recap,
        )

"""Discord client: installs the command Cogs, runs the background tasks and syncs slash commands."""

import asyncio
import logging

import aiohttp
import discord
from discord.ext import commands

from app import App, build_app
from commands import install_command_cogs
from commands.context import CommandContext
from config import load_settings
from services import discord_helpers
from services.background_tasks import WORKERS
from services.errors import is_unexpected
from services.update_notes import announce_update_notes
from utils.private_files import keep_private

logger = logging.getLogger(__name__)


class BotClient(commands.Bot):
    def __init__(self, app: App, **kwargs):
        kwargs.setdefault("command_prefix", commands.when_mentioned)
        kwargs.setdefault("intents", discord.Intents.default())
        kwargs.setdefault("help_command", None)
        super().__init__(**kwargs)
        self.app = app
        self.http_session = None
        self._command_cogs_loaded = False
        self._background_tasks = []
        self._commands_synced = False
        self._icons_warmed = False
        self._icon_warm_task = None
        self._update_notes_task = None

    # ---------- Lifecycle ----------
    async def setup_hook(self):
        await super().setup_hook()
        removed = self.app.state.remove_duplicate_accounts()
        if removed:
            logger.info("Removed %s duplicate account registration(s); a backup was saved.", len(removed))
        if not self._command_cogs_loaded:
            await install_command_cogs(self, CommandContext.for_bot(self.app, self))
            self._command_cogs_loaded = True
        if self._background_tasks:
            return
        self.app.settings.icon_dir.mkdir(parents=True, exist_ok=True)
        timeout = aiohttp.ClientTimeout(total=15, connect=5)
        self.http_session = aiohttp.ClientSession(
            timeout=timeout, connector=aiohttp.TCPConnector(limit=20, ttl_dns_cache=300))
        self.app.bind_session(self.http_session)
        self._background_tasks = [worker(self, self.app).start() for worker in WORKERS]

    async def close(self):
        tasks = list(self._background_tasks)
        if self._icon_warm_task is not None:
            tasks.append(self._icon_warm_task)
        for task in tasks:
            if not task.done():
                task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        if self.http_session and not self.http_session.closed:
            await self.http_session.close()
        await self.app.close()
        await super().close()

    async def on_ready(self):
        settings = self.app.settings
        if not self._commands_synced:
            if settings.guild_id:
                guild = discord.Object(id=int(settings.guild_id))
                self.tree.copy_global_to(guild=guild)
                await self.tree.sync(guild=guild)
            else:
                await self.tree.sync()
            self._commands_synced = True
        if not self._icons_warmed and (self._icon_warm_task is None or self._icon_warm_task.done()):
            self._icon_warm_task = asyncio.create_task(self.warm_icon_cache(), name="warm-icon-cache")
        if self._update_notes_task is None:  # on_ready fires again after reconnects; announce once per start
            self._update_notes_task = asyncio.create_task(announce_update_notes(
                client=self, notes_path=settings.update_notes_file, load_matchfeeds=self.app.state.load_matchfeeds,
                load_announced=self.app.state.load_announced_updates,
                save_announced=self.app.state.save_announced_updates,
            ), name="update-notes")
        logger.info("Logged in as %s", self.user)
        logger.info("Match recaps: %s", f"Claude ({settings.claude_recap_model}, {settings.claude_recap_effort} effort)"
                    + (", Groq as backup" if settings.groq_api_key else "") if self.app.claude
                    else ("Groq" if settings.groq_api_key else "local only (no AI key set)"))
        logger.info("Team lookup: %s", f"ID {settings.team_id}" if settings.team_id
                    else f"name {settings.team_name}#{settings.team_tag}")

    async def warm_icon_cache(self):
        try:
            await self.app.assets.icon_maps()
        except Exception as exc:
            logger.warning("Could not warm icon cache: %s", exc, exc_info=is_unexpected(exc))
        else:
            self._icons_warmed = True

    # ---------- Discord helpers used by commands ----------
    async def display_name(self, guild, user_id):
        return await discord_helpers.discord_display_name(guild, user_id, client=self)

    async def build_lineup_reminder(self, title, intro, guild=None):
        return await discord_helpers.build_lineup_reminder(title, intro, guild, agents=self.app.agents,
                                                           display_name=self.display_name)


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    settings = load_settings()
    keep_private(settings.cache_file.parent)
    client = BotClient(build_app(settings))
    client.run(settings.discord_token, log_handler=None)  # discord.py logs through the root config above


if __name__ == "__main__":
    main()

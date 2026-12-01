import dataclasses
from types import SimpleNamespace
from unittest.mock import AsyncMock

import discord
import pytest
from discord.ext import commands

from app import build_app
from commands.context import CommandContext
from config import load_settings


@pytest.fixture
def settings(tmp_path):
    """Settings whose state files live in a temporary folder."""
    base = load_settings({"DISCORD_TOKEN": "test-token", "HENRIK_API_KEY": "test-key"})
    files = {field.name: tmp_path / getattr(base, field.name).name for field in dataclasses.fields(base)
             if field.name.endswith("_file") and field.name != "update_notes_file"}
    return dataclasses.replace(base, icon_dir=tmp_path / "icons", **files)


@pytest.fixture
def app(settings):
    return build_app(settings)


@pytest.fixture
def command_context(app):
    """Context for Cogs on a bot whose Discord helpers are mocks."""
    bot = SimpleNamespace(tree=commands.Bot(command_prefix="!", intents=discord.Intents.none()).tree,
                          display_name=AsyncMock(return_value="Member"), build_lineup_reminder=AsyncMock())
    return CommandContext.for_bot(app, bot)

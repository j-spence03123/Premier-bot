from pathlib import Path

import pytest

from config import load_settings

REQUIRED = {"DISCORD_TOKEN": "token", "HENRIK_API_KEY": "key"}


def test_defaults_keep_state_in_the_working_directory():
    settings = load_settings(dict(REQUIRED))
    assert settings.affinity == "eu" and settings.recap_provider == "claude"
    assert settings.claude_recap_effort == "medium" and settings.guild_id is None
    assert settings.accounts_file == Path("accounts.json") and settings.cache_file == Path("cache.sqlite3")
    assert settings.update_notes_file.name == "UPDATES.md" and settings.update_notes_file.is_absolute()


def test_data_dir_moves_state_cache_and_icons_but_not_bundled_files():
    settings = load_settings({**REQUIRED, "DATA_DIR": "/var/lib/premier-bot"})
    assert settings.matchfeeds_file == Path("/var/lib/premier-bot/matchfeeds.json")
    assert settings.legacy_cache_file == Path("/var/lib/premier-bot/cache.json")
    assert settings.icon_dir == Path("/var/lib/premier-bot/icons")
    assert "premier-bot" not in str(settings.font_dir) and settings.font_dir.name == "fonts"


def test_values_are_normalised():
    settings = load_settings({**REQUIRED, "AFFINITY": " NA ", "RECAP_PROVIDER": "Groq", "CLAUDE_RECAP_EFFORT": "XHigh",
                              "GUILD_ID": " 123 "})
    assert (settings.affinity, settings.recap_provider, settings.claude_recap_effort, settings.guild_id) == (
        "na", "groq", "xhigh", "123")


def test_missing_required_values_are_reported_together():
    with pytest.raises(RuntimeError, match="DISCORD_TOKEN, HENRIK_API_KEY"):
        load_settings({})


def test_invalid_values_are_reported_together_at_startup():
    with pytest.raises(RuntimeError) as error:
        load_settings({**REQUIRED, "AFFINITY": "euw", "RECAP_PROVIDER": "openai", "CLAUDE_RECAP_EFFORT": "huge",
                       "GUILD_ID": "my-server"})
    message = str(error.value)
    for name in ("AFFINITY='euw'", "RECAP_PROVIDER='openai'", "CLAUDE_RECAP_EFFORT='huge'", "GUILD_ID='my-server'"):
        assert name in message

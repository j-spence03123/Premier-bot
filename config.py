"""Application settings loaded from the process environment or a local .env file."""

import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

REGIONS = ("eu", "na", "ap", "kr", "latam", "br")
RECAP_PROVIDERS = ("claude", "groq")
CLAUDE_EFFORTS = ("low", "medium", "high", "xhigh", "max")
DEFAULT_COMPETITIVE_MAPS = ("Abyss", "Bind", "Corrode", "Haven", "Lotus", "Summit", "Sunset")


@dataclass(frozen=True)
class Settings:
    discord_token: str
    henrik_api_key: str
    team_id: str | None
    team_name: str
    team_tag: str
    roster: tuple[str, ...]
    affinity: str
    guild_id: str | None
    api_base: str
    cache_file: Path
    legacy_cache_file: Path
    queue_schedule_file: Path
    season_file: Path
    playbook_file: Path
    accounts_file: Path
    agents_file: Path
    play_sessions_file: Path
    matchfeeds_file: Path
    rankstates_file: Path
    weekly_recaps_file: Path
    clutches_file: Path
    update_notes_file: Path
    announced_updates_file: Path
    icon_dir: Path
    font_dir: Path
    groq_api_key: str | None
    groq_model: str
    groq_recap_model: str
    anthropic_api_key: str | None
    recap_provider: str
    claude_recap_model: str
    claude_recap_effort: str
    competitive_maps: tuple[str, ...]


def load_settings(environ: Mapping[str, str] | None = None) -> Settings:
    """Read settings, reporting all missing or invalid variables at once."""
    if environ is None:
        load_dotenv()
        environ = os.environ
    source = environ

    def value(name: str, default: str = "") -> str:
        return (source.get(name) or "").strip() or default

    discord_token = value("DISCORD_TOKEN")
    henrik_api_key = value("HENRIK_API_KEY")
    missing = [name for name, setting in (("DISCORD_TOKEN", discord_token), ("HENRIK_API_KEY", henrik_api_key))
               if not setting]
    if missing:
        raise RuntimeError(
            "Missing required configuration: " + ", ".join(missing) + ". "
            "Set these in the process environment or in a local .env file."
        )

    affinity = value("AFFINITY", "eu").lower()
    recap_provider = value("RECAP_PROVIDER", "claude").lower()
    claude_effort = value("CLAUDE_RECAP_EFFORT", "medium").lower()
    guild_id = value("GUILD_ID") or None
    invalid = [
        f"{name}={setting!r} (use one of: {', '.join(allowed)})"
        for name, setting, allowed in (("AFFINITY", affinity, REGIONS), ("RECAP_PROVIDER", recap_provider, RECAP_PROVIDERS),
                                       ("CLAUDE_RECAP_EFFORT", claude_effort, CLAUDE_EFFORTS))
        if setting not in allowed
    ]
    if guild_id and not guild_id.isdigit():
        invalid.append(f"GUILD_ID={guild_id!r} (use the server's numeric ID)")
    if invalid:
        raise RuntimeError("Invalid configuration: " + "; ".join(invalid) + ".")

    data_dir = Path(value("DATA_DIR", "."))  # where state files, the cache and downloaded icons are kept
    code_dir = Path(__file__).resolve().parent

    return Settings(
        discord_token=discord_token,
        henrik_api_key=henrik_api_key,
        team_id=value("TEAM_ID") or None,
        team_name=value("TEAM_NAME"),
        team_tag=value("TEAM_TAG"),
        roster=tuple(entry.strip() for entry in value("ROSTER").split(",") if entry.strip()),
        affinity=affinity,
        guild_id=guild_id,
        api_base="https://api.henrikdev.xyz",
        cache_file=data_dir / "cache.sqlite3",
        legacy_cache_file=data_dir / "cache.json",  # imported into cache_file once, then renamed
        queue_schedule_file=data_dir / "queue_schedule.json",
        season_file=data_dir / "season.json",
        playbook_file=data_dir / "playbooks.json",
        accounts_file=data_dir / "accounts.json",
        agents_file=data_dir / "agents.json",
        play_sessions_file=data_dir / "play_sessions.json",
        matchfeeds_file=data_dir / "matchfeeds.json",
        rankstates_file=data_dir / "rankstates.json",
        weekly_recaps_file=data_dir / "weekly_recaps.json",
        clutches_file=data_dir / "clutches.json",
        update_notes_file=code_dir / "UPDATES.md",
        announced_updates_file=data_dir / "announced_updates.json",
        icon_dir=data_dir / "icons",
        font_dir=code_dir / "assets" / "fonts",
        groq_api_key=value("GROQ_API_KEY") or None,
        groq_model=value("GROQ_MODEL", "qwen/qwen3.8-27b"),
        groq_recap_model=value("GROQ_RECAP_MODEL", "openai/gpt-oss-120b"),
        anthropic_api_key=value("ANTHROPIC_API_KEY") or None,
        recap_provider=recap_provider,
        claude_recap_model=value("CLAUDE_RECAP_MODEL", "claude-sonnet-5-5"),
        claude_recap_effort=claude_effort,
        competitive_maps=tuple(name.strip() for name in value("COMPETITIVE_MAPS").split(",")
                               if name.strip()) or DEFAULT_COMPETITIVE_MAPS,
    )

"""Settings for the website server, from the process environment, ``.env.site`` or the bot's ``.env`` file.

The server needs no HenrikDev key or bot token: it only reads the data the bot publishes. Only the settings named in
``SETTING_NAMES`` are taken from the file, so the bot's secrets never enter the website's process. With a ``.env.site``
the bot's ``.env`` isn't opened at all, and ``deploy/premier-site.service`` hides it from the site.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from dotenv import dotenv_values, find_dotenv

from website.premier_state import STATE_DB_NAME
from website.store import SITE_DB_NAME

CODE_DIR = Path(__file__).resolve().parent.parent
DEFAULT_SITE_NAME = "Premier"
SITE_ENV_FILE = CODE_DIR / ".env.site"
SETTING_NAMES = ("SITE_GUILD_ID", "DISCORD_CLIENT_ID", "DISCORD_CLIENT_SECRET", "SITE_URL", "SITE_HOST", "SITE_PORT",
                 "SITE_NAME", "SITE_STATIC_DIR", "DATA_DIR")


@dataclass(frozen=True)
class SiteSettings:
    site_db_file: Path
    session_db_file: Path
    static_dir: Path
    guild_id: str
    client_id: str
    client_secret: str
    public_url: str
    host: str = "127.0.0.1"
    port: int = 8090
    site_name: str = DEFAULT_SITE_NAME
    demo: bool = False
    data_dir: Path = Path(".")  # the bot's data folder: agent picks, playbooks and the website's own Premier state

    @property
    def agents_file(self) -> Path:
        return self.data_dir / "agents.json"

    @property
    def playbook_file(self) -> Path:
        return self.data_dir / "playbooks.json"

    @property
    def premier_state_file(self) -> Path:
        return self.data_dir / STATE_DB_NAME

    @property
    def redirect_uri(self) -> str:
        return self.public_url.rstrip("/") + "/auth/callback"

    @property
    def secure_cookies(self) -> bool:
        return self.public_url.startswith("https://")


def _environment() -> dict[str, str]:
    """The website's own settings from its file, with the process environment taking precedence."""
    path = str(SITE_ENV_FILE) if SITE_ENV_FILE.is_file() else find_dotenv()
    saved = dotenv_values(path) if path else {}
    return {**{name: saved[name] or "" for name in SETTING_NAMES if name in saved}, **os.environ}


def load_site_settings(environ: Mapping[str, str] | None = None) -> SiteSettings:
    """Read the server's settings, reporting every missing or invalid one at once."""
    if environ is None:
        environ = _environment()

    def value(name: str, default: str = "") -> str:
        return (environ.get(name) or "").strip() or default

    data_dir = Path(value("DATA_DIR", "."))
    required = {name: value(name) for name in ("SITE_GUILD_ID", "DISCORD_CLIENT_ID", "DISCORD_CLIENT_SECRET", "SITE_URL")}
    problems = [f"{name} is missing" for name, setting in required.items() if not setting]
    if required["SITE_GUILD_ID"] and not required["SITE_GUILD_ID"].isdigit():
        problems.append("SITE_GUILD_ID must be the server's numeric ID")
    if required["SITE_URL"] and not required["SITE_URL"].startswith(("https://", "http://localhost", "http://127.0.0.1")):
        problems.append("SITE_URL must start with https:// (http is only allowed for localhost)")
    port = value("SITE_PORT", "8090")
    if not port.isdigit() or not 0 < int(port) < 65536:
        problems.append(f"SITE_PORT={port!r} is not a port number")
    if problems:
        raise RuntimeError("Website configuration: " + "; ".join(problems) + ". See docs/website.md.")
    return SiteSettings(
        site_db_file=data_dir / SITE_DB_NAME,
        session_db_file=data_dir / "site_sessions.sqlite3",
        static_dir=Path(value("SITE_STATIC_DIR", str(CODE_DIR / "web" / "dist"))),
        guild_id=required["SITE_GUILD_ID"],
        client_id=required["DISCORD_CLIENT_ID"],
        client_secret=required["DISCORD_CLIENT_SECRET"],
        public_url=required["SITE_URL"].rstrip("/"),
        host=value("SITE_HOST", "127.0.0.1"),
        port=int(port),
        site_name=value("SITE_NAME", DEFAULT_SITE_NAME)[:40],
        data_dir=data_dir,
    )


def demo_settings(folder: Path, port: int = 8090) -> SiteSettings:
    """Settings for the local demo: synthetic data in ``folder`` and no sign-in."""
    return SiteSettings(
        site_db_file=folder / SITE_DB_NAME, session_db_file=folder / "site_sessions.sqlite3",
        static_dir=CODE_DIR / "web" / "dist", guild_id="1", client_id="", client_secret="",
        public_url=f"http://127.0.0.1:{port}", port=port, demo=True, data_dir=folder,
    )

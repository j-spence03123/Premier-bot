"""Keeps the bot's and website's data files readable only by the user they run as."""

from __future__ import annotations

import logging
import os
from pathlib import Path

logger = logging.getLogger(__name__)


def keep_private(folder: str | Path) -> None:
    """Create every file from now on for this user only, and tighten the databases already in ``folder``.

    This changes modes by name and never opens a database: closing a second handle on a SQLite file would drop the
    locks this process holds on it.
    """
    os.umask(0o077)
    for path in Path(folder).glob("*.sqlite3*"):
        try:
            if path.stat().st_mode & 0o077:
                path.chmod(0o600)
        except OSError as exc:
            logger.warning("Couldn't make %s private: %s", path, exc)

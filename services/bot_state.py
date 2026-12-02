"""Access the bot's JSON-backed state files."""

import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

from .account_registry import deduplicate_accounts
from .json_store import JsonStoreError, read_json, write_json

State = dict[str, Any]  # a JSON state file: {key: record}


class BotState:
    """Loads and saves the bot's JSON state files.

    Saves replace the whole file, so a change can be lost if something else saves the same file between your
    load and your save. Within one event loop that can only happen across an ``await``. So either load, change
    and save with no ``await`` in between, or load again after the last ``await`` (as /register does), or merge
    your changes into the latest copy (as save_matchfeed_progress and the other ``save_*_progress`` methods do).
    """

    def __init__(self, settings: Any):  # config.Settings, or a stand-in with the *_file paths
        self.settings = settings

    def _read(self, path: Path) -> State:
        return read_json(path, {})

    def _write(self, path: Path, value: State) -> None:
        write_json(path, value, indent=1)

    def load_accounts(self) -> State:
        return self._read(self.settings.accounts_file)

    def save_accounts(self, value: State) -> None:
        self._write(self.settings.accounts_file, value)

    def remove_duplicate_accounts(self) -> list:
        """Back up existing account data and remove duplicate links on startup."""
        accounts = self.load_accounts()
        cleaned, removed = deduplicate_accounts(accounts)
        if not removed:
            return []
        path = Path(self.settings.accounts_file)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        backup = path.with_name(f"{path.name}.duplicates-{stamp}-{uuid4().hex[:8]}.bak")
        try:
            raw = path.read_bytes()
            with backup.open("xb") as output:
                output.write(raw)
                output.flush()
                os.fsync(output.fileno())
        except OSError as exc:
            raise JsonStoreError(f"Could not back up {path.name}; duplicate cleanup was not performed") from exc
        self.save_accounts(cleaned)
        return removed

    def load_play_sessions(self) -> State:
        return self._read(self.settings.play_sessions_file)

    def save_play_sessions(self, value: State) -> None:
        self._write(self.settings.play_sessions_file, value)

    def load_matchfeeds(self) -> State:
        return self._read(self.settings.matchfeeds_file)

    def save_matchfeeds(self, value: State) -> None:
        self._write(self.settings.matchfeeds_file, value)

    def save_matchfeed_progress(self, snapshot: State, guild_key: str) -> bool:
        """Save a feed's seen matches and counts without replacing newer admin settings."""
        updated = snapshot.get(guild_key)
        latest = self.load_matchfeeds()
        current = latest.get(guild_key)
        if not updated or not current:
            return False
        if (current.get("channel_id"), current.get("started_at")) != (updated.get("channel_id"), updated.get("started_at")):
            return False
        current["seen"] = list(updated.get("seen", []))
        if "match_counts" in updated:
            current["match_counts"] = updated["match_counts"]
        self.save_matchfeeds(latest)
        return True

    @staticmethod
    def play_session_identity(session: dict[str, Any]) -> tuple:
        """What makes a /play session the same session, so progress isn't saved onto a restarted one."""
        return session.get("owner_id"), session.get("started_at"), tuple(session.get("players", []))

    def save_play_session_progress(self, sessions: State, identities: dict[str, tuple]) -> None:
        """Save seen matches for sessions whose identity still matches ``identities``, keeping other changes."""
        latest = self.load_play_sessions()
        for key, updated in sessions.items():
            current = latest.get(key)
            if current and self.play_session_identity(current) == identities.get(key):
                current["seen"] = list(updated.get("seen", []))
                current["started_at"] = updated.get("started_at")
        self.save_play_sessions(latest)

    def load_rank_states(self) -> State:
        return self._read(self.settings.rankstates_file)

    def save_rank_states(self, value: State) -> None:
        self._write(self.settings.rankstates_file, value)

    def load_weekly_recaps(self) -> State:
        return self._read(self.settings.weekly_recaps_file)

    def save_weekly_recaps(self, value: State) -> None:
        self._write(self.settings.weekly_recaps_file, value)

    def load_clutches(self) -> State:
        return self._read(self.settings.clutches_file)

    def save_clutches(self, value: State) -> None:
        self._write(self.settings.clutches_file, value)

    def load_announced_updates(self) -> State:
        return self._read(self.settings.announced_updates_file)

    def save_announced_updates(self, value: State) -> None:
        self._write(self.settings.announced_updates_file, value)

    def load_queue_schedules(self) -> State:
        return self._read(self.settings.queue_schedule_file)

    def save_queue_schedules(self, value: State) -> None:
        write_json(self.settings.queue_schedule_file, value, indent=2)

    def save_queue_reminder_dates(self, updated: State, original: State) -> None:
        """Save each server's last reminder date unless an admin changed its schedule since ``original``."""
        def schedule(config: dict[str, Any]) -> dict[str, Any]:
            return {key: value for key, value in config.items() if key != "last_reminder_date"}

        latest = self.load_queue_schedules()
        for guild_id, config in updated.items():
            before, current = original.get(guild_id), latest.get(guild_id)
            if before and current and schedule(before) == schedule(current):
                current["last_reminder_date"] = config.get("last_reminder_date")
        self.save_queue_schedules(latest)

    def load_agents(self) -> State:
        return self._read(self.settings.agents_file)

    def save_agents(self, value: State) -> None:
        self._write(self.settings.agents_file, value)

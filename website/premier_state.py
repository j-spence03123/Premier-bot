"""Editable Premier state shared by the bot and the website: availability, lineup layouts, favourite strategies,
team notes, team settings and scouting requests.

It lives in its own SQLite file, ``DATA_DIR/premier_state.sqlite3``, apart from the site store the bot replaces on
every sync, so a sync can never delete what people entered on the website. Both processes write it; SQLite's
locking keeps those writes whole. Every record says who changed it and when, and records people edit together
(lineups, notes) carry a revision, so a save based on an older copy is refused instead of overwriting newer work.

Agent picks are the exception: they stay in the bot's ``agents.json``, which ``/agent``, ``/lineup``, the queue
reminders and the lineup sheet import already use. :func:`edit_agents` is the one way both processes change it, under
a file lock, so a pick made on Discord and a lineup saved on the website can't overwrite each other.
"""

from __future__ import annotations

import json
import os
import sqlite3
import time
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from services.json_store import JsonStoreError, read_json, write_json

STATE_DB_NAME = "premier_state.sqlite3"
STATUSES = ("available", "maybe", "unavailable")
LOCK_TIMEOUT_SECONDS = 5.0

# Each entry upgrades the file from the version before it; a file is never downgraded and nothing is dropped.
MIGRATIONS = (
    """
    CREATE TABLE IF NOT EXISTS availability (
        window_start TEXT NOT NULL, discord_id TEXT NOT NULL, status TEXT NOT NULL, updated_at TEXT NOT NULL,
        PRIMARY KEY (window_start, discord_id));
    CREATE TABLE IF NOT EXISTS lineups (
        week_key TEXT PRIMARY KEY, layout TEXT NOT NULL, revision INTEGER NOT NULL, updated_at TEXT NOT NULL,
        updated_by TEXT);
    CREATE TABLE IF NOT EXISTS favourites (
        discord_id TEXT NOT NULL, strategy_id TEXT NOT NULL, created_at TEXT NOT NULL,
        PRIMARY KEY (discord_id, strategy_id));
    CREATE TABLE IF NOT EXISTS notes (
        key TEXT PRIMARY KEY, body TEXT NOT NULL, revision INTEGER NOT NULL, updated_at TEXT NOT NULL,
        updated_by TEXT);
    CREATE TABLE IF NOT EXISTS team_config (
        key TEXT PRIMARY KEY, value TEXT NOT NULL, updated_at TEXT NOT NULL, updated_by TEXT);
    CREATE TABLE IF NOT EXISTS scout_requests (
        id INTEGER PRIMARY KEY AUTOINCREMENT, team_key TEXT NOT NULL, name TEXT NOT NULL, tag TEXT NOT NULL,
        requested_by TEXT, requested_at TEXT NOT NULL, status TEXT NOT NULL, finished_at TEXT, message TEXT);
    CREATE INDEX IF NOT EXISTS scout_requests_status ON scout_requests (status, requested_at);
    """,
)


class Conflict(RuntimeError):
    """The record changed since the caller read it."""

    def __init__(self, message: str, current: Any = None):
        super().__init__(message)
        self.current = current


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def team_key(name: str, tag: str) -> str:
    return f"{name.strip().casefold()}#{tag.strip().casefold()}"


class PremierState:
    def __init__(self, path: str | Path):
        self.path = Path(path)

    @contextmanager
    def _db(self) -> Iterator[sqlite3.Connection]:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(self.path, isolation_level=None, timeout=10)
        try:
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("PRAGMA busy_timeout=10000")
            self._migrate(db)
            db.execute("BEGIN IMMEDIATE")
            try:
                yield db
            except BaseException:
                db.execute("ROLLBACK")
                raise
            db.execute("COMMIT")
        finally:
            db.close()

    @staticmethod
    def _migrate(db: sqlite3.Connection) -> None:
        version = db.execute("PRAGMA user_version").fetchone()[0]
        if version >= len(MIGRATIONS):
            return
        db.execute("BEGIN IMMEDIATE")
        try:
            version = db.execute("PRAGMA user_version").fetchone()[0]  # another process may have just migrated
            for number, script in enumerate(MIGRATIONS[version:], start=version + 1):
                for statement in filter(str.strip, script.split(";")):
                    db.execute(statement)
                db.execute(f"PRAGMA user_version = {number}")
        except BaseException:
            db.execute("ROLLBACK")
            raise
        db.execute("COMMIT")

    def schema_version(self) -> int:
        with self._db() as db:
            return int(db.execute("PRAGMA user_version").fetchone()[0])

    # ---------- Availability ----------
    def set_availability(self, window: str, discord_id: str, status: str | None) -> None:
        """Set (or with None, clear) one member's answer for a queue window."""
        if status is not None and status not in STATUSES:
            raise ValueError(f"Unknown availability {status!r}")
        with self._db() as db:
            if status is None:
                db.execute("DELETE FROM availability WHERE window_start = ? AND discord_id = ?", (window, discord_id))
            else:
                db.execute("INSERT INTO availability VALUES (?, ?, ?, ?) ON CONFLICT (window_start, discord_id) DO UPDATE "
                           "SET status = excluded.status, updated_at = excluded.updated_at",
                           (window, discord_id, status, now_iso()))

    def availability(self, windows: list[str]) -> dict[str, dict[str, str]]:
        """window -> {discord ID: status} for these windows."""
        if not windows:
            return {}
        with self._db() as db:
            rows = db.execute(f"SELECT window_start, discord_id, status FROM availability WHERE window_start IN "
                              f"({','.join('?' * len(windows))})", windows).fetchall()
        found: dict[str, dict[str, str]] = {}
        for window, discord_id, status in rows:
            found.setdefault(window, {})[discord_id] = status
        return found

    # ---------- Lineup layouts ----------
    def layout(self, week_key: str) -> dict[str, Any]:
        """The website's extras for a week's lineup: starter order, bench, a draft and the Discord sync choice."""
        with self._db() as db:
            row = db.execute("SELECT layout, revision, updated_at, updated_by FROM lineups WHERE week_key = ?",
                             (week_key,)).fetchone()
        if not row:
            return {"order": [], "bench": [], "draft": None, "sync_discord": True, "revision": 0, "updated_at": None,
                    "updated_by": None}
        return {**json.loads(row[0]), "revision": row[1], "updated_at": row[2], "updated_by": row[3]}

    def save_layout(self, week_key: str, layout: dict[str, Any], expected_revision: int, user: str) -> int:
        keep = {key: layout.get(key) for key in ("order", "bench", "draft", "sync_discord")}
        with self._db() as db:
            row = db.execute("SELECT revision FROM lineups WHERE week_key = ?", (week_key,)).fetchone()
            current = row[0] if row else 0
            if current != expected_revision:
                raise Conflict("The lineup layout changed since it was opened")
            db.execute("INSERT INTO lineups VALUES (?, ?, ?, ?, ?) ON CONFLICT (week_key) DO UPDATE SET "
                       "layout = excluded.layout, revision = excluded.revision, updated_at = excluded.updated_at, "
                       "updated_by = excluded.updated_by", (week_key, json.dumps(keep), current + 1, now_iso(), user))
        return current + 1

    # ---------- Favourites ----------
    def favourites(self, discord_id: str) -> set[str]:
        with self._db() as db:
            return {row[0] for row in db.execute("SELECT strategy_id FROM favourites WHERE discord_id = ?", (discord_id,))}

    def set_favourite(self, discord_id: str, strategy_id: str, on: bool) -> None:
        with self._db() as db:
            if on:
                db.execute("INSERT OR IGNORE INTO favourites VALUES (?, ?, ?)", (discord_id, strategy_id, now_iso()))
            else:
                db.execute("DELETE FROM favourites WHERE discord_id = ? AND strategy_id = ?", (discord_id, strategy_id))

    # ---------- Notes ----------
    def note(self, key: str) -> dict[str, Any]:
        with self._db() as db:
            row = db.execute("SELECT body, revision, updated_at, updated_by FROM notes WHERE key = ?", (key,)).fetchone()
        if not row:
            return {"body": {}, "revision": 0, "updated_at": None, "updated_by": None}
        return {"body": json.loads(row[0]), "revision": row[1], "updated_at": row[2], "updated_by": row[3]}

    def save_note(self, key: str, body: dict[str, Any], expected_revision: int, user: str) -> int:
        with self._db() as db:
            row = db.execute("SELECT revision FROM notes WHERE key = ?", (key,)).fetchone()
            current = row[0] if row else 0
            if current != expected_revision:
                raise Conflict("Someone else changed these notes; reload to see their version")
            db.execute("INSERT INTO notes VALUES (?, ?, ?, ?, ?) ON CONFLICT (key) DO UPDATE SET body = excluded.body, "
                       "revision = excluded.revision, updated_at = excluded.updated_at, updated_by = excluded.updated_by",
                       (key, json.dumps(body), current + 1, now_iso(), user))
        return current + 1

    # ---------- Team settings ----------
    def config(self) -> dict[str, Any]:
        with self._db() as db:
            return {key: json.loads(value) for key, value in db.execute("SELECT key, value FROM team_config")}

    def set_config(self, key: str, value: Any, user: str) -> None:
        with self._db() as db:
            if value is None:
                db.execute("DELETE FROM team_config WHERE key = ?", (key,))
            else:
                db.execute("INSERT INTO team_config VALUES (?, ?, ?, ?) ON CONFLICT (key) DO UPDATE SET "
                           "value = excluded.value, updated_at = excluded.updated_at, updated_by = excluded.updated_by",
                           (key, json.dumps(value), now_iso(), user))

    # ---------- Scouting requests ----------
    def request_scout(self, name: str, tag: str, user: str, *, max_pending: int = 5) -> dict[str, Any]:
        """Queue a scouting lookup for the bot; a team already queued isn't queued twice."""
        key = team_key(name, tag)
        with self._db() as db:
            row = db.execute("SELECT id, status, requested_at FROM scout_requests WHERE team_key = ? AND status = "
                             "'pending'", (key,)).fetchone()
            if row:
                return {"id": row[0], "status": row[1], "requested_at": row[2], "queued": False}
            pending = db.execute("SELECT COUNT(*) FROM scout_requests WHERE status = 'pending'").fetchone()[0]
            if pending >= max_pending:
                raise Conflict("The scouting queue is full; try again after the bot's next sync")
            stamp = now_iso()
            cursor = db.execute("INSERT INTO scout_requests (team_key, name, tag, requested_by, requested_at, status) "
                                "VALUES (?, ?, ?, ?, ?, 'pending')", (key, name.strip(), tag.strip(), user, stamp))
            return {"id": cursor.lastrowid, "status": "pending", "requested_at": stamp, "queued": True}

    def scout_requests(self, limit: int = 20) -> list[dict[str, Any]]:
        with self._db() as db:
            rows = db.execute("SELECT id, team_key, name, tag, requested_at, status, finished_at, message FROM "
                              "scout_requests ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
        keys = ("id", "team_key", "name", "tag", "requested_at", "status", "finished_at", "message")
        return [dict(zip(keys, row)) for row in rows]

    def pending_scouts(self, limit: int) -> list[dict[str, Any]]:
        with self._db() as db:
            rows = db.execute("SELECT id, team_key, name, tag FROM scout_requests WHERE status = 'pending' "
                              "ORDER BY requested_at LIMIT ?", (limit,)).fetchall()
        return [{"id": row[0], "team_key": row[1], "name": row[2], "tag": row[3]} for row in rows]

    def finish_scout(self, request_id: int, status: str, message: str = "") -> None:
        with self._db() as db:
            db.execute("UPDATE scout_requests SET status = ?, finished_at = ?, message = ? WHERE id = ?",
                       (status, now_iso(), message[:300], request_id))


# ---------- agents.json, shared with the bot ----------
@contextmanager
def agents_lock(path: str | Path, timeout: float = LOCK_TIMEOUT_SECONDS) -> Iterator[None]:
    """Hold the advisory lock both processes take around a read-change-write of agents.json."""
    lock_path = Path(path).with_name(Path(path).name + ".lock")
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with lock_path.open("a+b") as handle:
        if os.name == "nt":  # pragma: no cover - the bot runs on Linux; Windows only needs to work for development
            yield
            return
        import fcntl
        deadline = time.monotonic() + timeout
        while True:
            try:
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError as exc:
                if time.monotonic() >= deadline:
                    raise JsonStoreError("Agent picks are being saved by someone else; try again") from exc
                time.sleep(0.05)
        try:
            yield
        finally:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


@contextmanager
def edit_agents(path: str | Path) -> Iterator[dict[str, Any]]:
    """agents.json to change in place; written back when the block ends without an error."""
    with agents_lock(path):
        data = read_json(path, {})
        yield data
        write_json(path, data)


def read_agents(path: str | Path) -> dict[str, Any]:
    data = read_json(path, {})
    return data if isinstance(data, dict) else {}

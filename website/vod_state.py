"""VOD reviews: YouTube videos members post for review, and the timestamped notes others leave on them.

They live in their own SQLite file, ``DATA_DIR/vod_reviews.sqlite3``, apart from the site store the bot replaces on
every sync, so a sync can never delete them. Only the website writes it. People are stored by Discord ID (never sent
to a browser) with the display name they had when they wrote, for anyone who later leaves the site.

A VOD carries a revision, so an edit based on an older copy is refused instead of overwriting newer work. Comments
are single-author, so they need none. A deleted comment that has replies keeps its place, without its text, so the
replies still make sense.
"""

from __future__ import annotations

import re
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

from website.premier_state import Conflict, now_iso

VOD_DB_NAME = "vod_reviews.sqlite3"
MAX_COMMENTS_PER_VOD = 500
MAX_VODS_PER_DAY = 20       # one member can post
MAX_COMMENTS_PER_HOUR = 60  # one member can write, over all VODs
VIDEO_ID = re.compile(r"^[A-Za-z0-9_-]{11}$")
YOUTUBE_HOSTS = {"youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com", "youtube-nocookie.com",
                 "www.youtube-nocookie.com"}
VOD_FIELDS = ("video_id", "title", "description", "agent", "map", "player_id", "played_on")

MIGRATIONS = (
    """
    CREATE TABLE IF NOT EXISTS vods (
        id INTEGER PRIMARY KEY AUTOINCREMENT, video_id TEXT NOT NULL, title TEXT NOT NULL,
        description TEXT NOT NULL, agent TEXT NOT NULL, map TEXT, player_id TEXT NOT NULL, played_on TEXT NOT NULL,
        posted_by TEXT NOT NULL, posted_by_name TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
        revision INTEGER NOT NULL);
    CREATE INDEX IF NOT EXISTS vods_player ON vods (player_id, agent, played_on);
    CREATE TABLE IF NOT EXISTS comments (
        id INTEGER PRIMARY KEY AUTOINCREMENT, vod_id INTEGER NOT NULL REFERENCES vods (id) ON DELETE CASCADE,
        parent_id INTEGER, author_id TEXT NOT NULL, author_name TEXT NOT NULL, body TEXT NOT NULL,
        at_seconds INTEGER, created_at TEXT NOT NULL, edited_at TEXT, deleted INTEGER NOT NULL DEFAULT 0);
    CREATE INDEX IF NOT EXISTS comments_vod ON comments (vod_id, id);
    """,
)

_VOD_COLUMNS = ("id", *VOD_FIELDS, "posted_by", "posted_by_name", "created_at", "updated_at", "revision")
_COMMENT_COLUMNS = ("id", "vod_id", "parent_id", "author_id", "author_name", "body", "at_seconds", "created_at",
                    "edited_at", "deleted")


def _ago(**time: int) -> str:
    """A moment in the past, written as now_iso() writes the present."""
    moment = datetime.now(timezone.utc) - timedelta(**time)
    return moment.isoformat(timespec="seconds").replace("+00:00", "Z")


def youtube_id(link: str) -> str | None:
    """The video ID in a YouTube link (watch, youtu.be, shorts, live or embed), or None if it isn't one."""
    link = link.strip()
    if VIDEO_ID.match(link):
        return link
    if not link.startswith(("https://", "http://")):
        link = "https://" + link
    try:
        parts = urlsplit(link)
    except ValueError:
        return None
    host = (parts.hostname or "").lower()
    path = [piece for piece in parts.path.split("/") if piece]
    found: str | None = None
    if host in ("youtu.be", "www.youtu.be") and path:
        found = path[0]
    elif host in YOUTUBE_HOSTS:
        if path[:1] == ["watch"]:
            found = (parse_qs(parts.query).get("v") or [""])[0]
        elif len(path) >= 2 and path[0] in ("shorts", "live", "embed", "v"):
            found = path[1]
    return found if found and VIDEO_ID.match(found) else None


class VodStore:
    def __init__(self, path: str | Path):
        self.path = Path(path)

    @contextmanager
    def _db(self) -> Iterator[sqlite3.Connection]:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(self.path, isolation_level=None, timeout=10)
        try:
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("PRAGMA busy_timeout=10000")
            db.execute("PRAGMA foreign_keys=ON")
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
            version = db.execute("PRAGMA user_version").fetchone()[0]  # another request may have just migrated
            for number, script in enumerate(MIGRATIONS[version:], start=version + 1):
                for statement in filter(str.strip, script.split(";")):
                    db.execute(statement)
                db.execute(f"PRAGMA user_version = {number}")
        except BaseException:
            db.execute("ROLLBACK")
            raise
        db.execute("COMMIT")

    # ---------- VODs ----------
    def create_vod(self, fields: dict[str, Any], user: str, user_name: str) -> int:
        stamp = now_iso()
        with self._db() as db:
            count = db.execute("SELECT COUNT(*) FROM vods WHERE posted_by = ? AND created_at > ?",
                               (user, _ago(days=1))).fetchone()[0]
            if count >= MAX_VODS_PER_DAY:
                raise Conflict(f"You've posted {MAX_VODS_PER_DAY} VODs in the last day, the most you can. Try again later.")
            cursor = db.execute(
                f"INSERT INTO vods ({', '.join(VOD_FIELDS)}, posted_by, posted_by_name, created_at, updated_at, revision) "
                f"VALUES ({', '.join('?' * len(VOD_FIELDS))}, ?, ?, ?, ?, 1)",
                (*(fields[key] for key in VOD_FIELDS), user, user_name, stamp, stamp))
            return int(cursor.lastrowid or 0)

    def vod(self, vod_id: int) -> dict[str, Any] | None:
        with self._db() as db:
            row = db.execute(f"SELECT {', '.join(_VOD_COLUMNS)} FROM vods WHERE id = ?", (vod_id,)).fetchone()
        return dict(zip(_VOD_COLUMNS, row)) if row else None

    def update_vod(self, vod_id: int, fields: dict[str, Any], expected_revision: int) -> int:
        with self._db() as db:
            row = db.execute("SELECT revision FROM vods WHERE id = ?", (vod_id,)).fetchone()
            if not row:
                raise LookupError("That VOD no longer exists.")
            if row[0] != expected_revision:
                raise Conflict("Someone else changed this VOD since you opened it; reload to see their version")
            db.execute(f"UPDATE vods SET {', '.join(f'{key} = ?' for key in VOD_FIELDS)}, updated_at = ?, revision = ? "
                       "WHERE id = ?", (*(fields[key] for key in VOD_FIELDS), now_iso(), row[0] + 1, vod_id))
        return int(row[0]) + 1

    def delete_vod(self, vod_id: int) -> None:
        with self._db() as db:
            db.execute("DELETE FROM vods WHERE id = ?", (vod_id,))

    def vods(self, *, player_id: str | None = None, limit: int = 500) -> list[dict[str, Any]]:
        """VODs, newest game first, each with its comment count and when it was last commented on."""
        where, args = ("WHERE v.player_id = ?", [player_id]) if player_id else ("", [])
        with self._db() as db:
            rows = db.execute(
                f"SELECT {', '.join(f'v.{column}' for column in _VOD_COLUMNS)}, "
                "(SELECT COUNT(*) FROM comments c WHERE c.vod_id = v.id AND c.deleted = 0), "
                "(SELECT MAX(c.created_at) FROM comments c WHERE c.vod_id = v.id AND c.deleted = 0) "
                f"FROM vods v {where} ORDER BY v.played_on DESC, v.id DESC LIMIT ?", (*args, limit)).fetchall()
        return [{**dict(zip(_VOD_COLUMNS, row)), "comments": row[-2], "last_comment_at": row[-1]} for row in rows]

    # ---------- Comments ----------
    def comments(self, vod_id: int) -> list[dict[str, Any]]:
        with self._db() as db:
            rows = db.execute(f"SELECT {', '.join(_COMMENT_COLUMNS)} FROM comments WHERE vod_id = ? ORDER BY id",
                              (vod_id,)).fetchall()
        return [dict(zip(_COMMENT_COLUMNS, row)) for row in rows]

    def comment(self, comment_id: int) -> dict[str, Any] | None:
        with self._db() as db:
            row = db.execute(f"SELECT {', '.join(_COMMENT_COLUMNS)} FROM comments WHERE id = ?", (comment_id,)).fetchone()
        return dict(zip(_COMMENT_COLUMNS, row)) if row else None

    def add_comment(self, vod_id: int, author_id: str, author_name: str, body: str, at_seconds: int | None,
                    parent_id: int | None = None) -> int:
        """Add a note to a VOD. A reply to a reply joins its thread, so threads stay one level deep."""
        with self._db() as db:
            if not db.execute("SELECT 1 FROM vods WHERE id = ?", (vod_id,)).fetchone():
                raise LookupError("That VOD no longer exists.")
            count = db.execute("SELECT COUNT(*) FROM comments WHERE vod_id = ?", (vod_id,)).fetchone()[0]
            if count >= MAX_COMMENTS_PER_VOD:
                raise Conflict(f"This VOD already has {MAX_COMMENTS_PER_VOD} comments, the most it can hold.")
            written = db.execute("SELECT COUNT(*) FROM comments WHERE author_id = ? AND created_at > ?",
                                 (author_id, _ago(hours=1))).fetchone()[0]
            if written >= MAX_COMMENTS_PER_HOUR:
                raise Conflict(f"You've left {MAX_COMMENTS_PER_HOUR} notes in the last hour, the most you can. "
                               "Try again later.")
            if parent_id is not None:
                parent = db.execute("SELECT vod_id, parent_id FROM comments WHERE id = ?", (parent_id,)).fetchone()
                if not parent or parent[0] != vod_id:
                    raise LookupError("The comment you replied to no longer exists.")
                parent_id = parent[1] or parent_id
            cursor = db.execute(
                "INSERT INTO comments (vod_id, parent_id, author_id, author_name, body, at_seconds, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)", (vod_id, parent_id, author_id, author_name, body, at_seconds, now_iso()))
            return int(cursor.lastrowid or 0)

    def edit_comment(self, comment_id: int, body: str, at_seconds: int | None) -> None:
        with self._db() as db:
            db.execute("UPDATE comments SET body = ?, at_seconds = ?, edited_at = ? WHERE id = ? AND deleted = 0",
                       (body, at_seconds, now_iso(), comment_id))

    def delete_comment(self, comment_id: int) -> None:
        """Remove a comment; one with replies keeps its place, blanked, so the thread still reads."""
        with self._db() as db:
            if db.execute("SELECT 1 FROM comments WHERE parent_id = ?", (comment_id,)).fetchone():
                db.execute("UPDATE comments SET body = '', at_seconds = NULL, deleted = 1 WHERE id = ?", (comment_id,))
            else:
                parent = db.execute("SELECT parent_id FROM comments WHERE id = ?", (comment_id,)).fetchone()
                db.execute("DELETE FROM comments WHERE id = ?", (comment_id,))
                # The last reply under a deleted comment takes the blank placeholder with it.
                if parent and parent[0] and not db.execute("SELECT 1 FROM comments WHERE parent_id = ?",
                                                           (parent[0],)).fetchone():
                    db.execute("DELETE FROM comments WHERE id = ? AND deleted = 1", (parent[0],))

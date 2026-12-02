"""Persistent async cache with stale fallback, saved to SQLite one entry at a time."""

import asyncio
import json
import logging
import sqlite3
import time
from collections.abc import Awaitable, Callable, Iterable
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

SAVE_DELAY_SECONDS = 0.3  # batch changes made close together into one write
# Large entries that never change once saved (finished matches). They stay on disk, not in memory, and are
# removed as soon as they expire: there is no point serving a stale copy of something that cannot change.
DISK_ONLY_PREFIXES = ("matchdetail:",)

Entry = dict[str, Any]  # {"t": saved at, "ttl": seconds or None, "data": the cached value}


class _KeyLock:
    def __init__(self) -> None:
        self.lock = asyncio.Lock()
        self.users = 0


class SqliteCache:
    """A ``{key: {t, ttl, data}}`` cache backed by a SQLite file.

    Most entries are served from memory. Entries whose key starts with one of ``disk_only_prefixes`` keep only
    their timestamps in memory and are read from disk when asked for. Changes are written in the background,
    one entry at a time, so a large cache costs no more to update than a small one. ``ttl`` None keeps an entry
    forever. On first start, entries from the old ``cache.json`` (``legacy_path``) are imported.
    """

    def __init__(self, path: str | Path, legacy_path: str | Path | None = None, stale_retention: float = 30 * 86400,
                 cleanup_interval: float = 6 * 3600, disk_only_prefixes: tuple[str, ...] = DISK_ONLY_PREFIXES):
        self.path = Path(path)
        self.legacy_path = Path(legacy_path) if legacy_path else None
        self.stale_retention = stale_retention
        self.cleanup_interval = cleanup_interval
        self.disk_only_prefixes = disk_only_prefixes
        # A disk-only entry that has been saved is {"t", "ttl", "data": None, "on_disk": True}.
        self.entries: dict[str, Entry] = {}
        self._locks: dict[str, _KeyLock] = {}
        self._dirty: set[str] = set()    # keys to write
        self._deleted: set[str] = set()  # keys to remove
        self._save_task: asyncio.Task | None = None
        self._last_cleanup = 0.0
        self._reader: sqlite3.Connection | None = None  # reads on the event loop; writes use self._db in a thread
        self._db = self._open()
        if self._db is not None:
            self._reader = sqlite3.connect(self.path, check_same_thread=False)
            self._load()
            self._import_legacy()
        inventory = self.stats()
        logger.info(
            "Cache inventory: %d total (%d permanent, %d expiring, %d on disk only, %d malformed); disk writes %s",
            inventory["entries"], inventory["permanent"], inventory["expiring"], inventory["on_disk"],
            inventory["malformed"], "enabled" if inventory["disk_writes_enabled"] else "disabled",
        )

    def _disk_only(self, key: str) -> bool:
        return self._db is not None and key.startswith(self.disk_only_prefixes)

    @staticmethod
    def _stub(entry: Entry) -> Entry:
        return {"t": entry["t"], "ttl": entry["ttl"], "data": None, "on_disk": True}

    # ---------- Disk ----------
    def _connect(self) -> sqlite3.Connection:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(self.path, check_same_thread=False)  # writes run in a worker thread, one at a time
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("PRAGMA synchronous=NORMAL")
        db.execute("CREATE TABLE IF NOT EXISTS entries (key TEXT PRIMARY KEY, t REAL, ttl REAL, data TEXT NOT NULL)")
        db.execute("SELECT count(*) FROM entries").fetchone()  # fails here if the file is corrupt
        return db

    def _open(self) -> sqlite3.Connection | None:
        try:
            return self._connect()
        except sqlite3.DatabaseError as exc:
            # It's only a cache: keep the damaged file for inspection and start again.
            stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
            backup = self.path.with_name(f"{self.path.name}.corrupt-{stamp}")
            logger.error("Cache database %s is unreadable (%s); moving it to %s", self.path, exc, backup.name)
            try:
                self.path.replace(backup)
                return self._connect()
            except (OSError, sqlite3.Error) as retry_exc:
                logger.error("Could not recreate cache database; disk writes disabled: %s", retry_exc)
        except OSError as exc:
            logger.error("Could not open cache database %s; disk writes disabled: %s", self.path, exc)
        return None

    def _load(self) -> None:
        assert self._db is not None
        skipped = 0
        for key, t, ttl, data in self._db.execute("SELECT key, t, ttl, data FROM entries"):
            if self._disk_only(key):
                self.entries[key] = self._stub({"t": t, "ttl": ttl})
                continue
            try:
                self.entries[key] = {"t": t, "ttl": ttl, "data": json.loads(data)}
            except json.JSONDecodeError:
                skipped += 1
        if skipped:
            logger.warning("Skipped %d unreadable cache entries", skipped)
        logger.info("Loaded %d cache entries from %s", len(self.entries), self.path)

    def _read_data(self, key: str) -> tuple[bool, Any]:
        """(found, value) for a disk-only entry."""
        if self._reader is None:
            return False, None
        try:
            row = self._reader.execute("SELECT data FROM entries WHERE key = ?", (key,)).fetchone()
            return (True, json.loads(row[0])) if row else (False, None)
        except (sqlite3.Error, json.JSONDecodeError) as exc:
            logger.warning("Could not read cache entry %s from disk: %s", key, exc)
            return False, None

    def _import_legacy(self) -> None:
        """Copy entries from the old JSON cache once, then rename it so it is kept but not read again."""
        if self.entries or self.legacy_path is None or not self.legacy_path.exists():
            return
        try:
            data = json.loads(self.legacy_path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            logger.error("Could not import old cache %s; starting with an empty cache: %s", self.legacy_path, exc)
            return
        if not isinstance(data, dict):
            logger.error("Old cache %s has an unexpected format; starting with an empty cache", self.legacy_path)
            return
        valid = {key: entry for key, entry in data.items() if self._entry_is_valid(entry)}
        try:
            self._write(self._serialise(valid), [])
            self.legacy_path.replace(self.legacy_path.with_name(self.legacy_path.name + ".migrated"))
        except (OSError, sqlite3.Error, TypeError, ValueError) as exc:
            logger.error("Could not import old cache %s: %s", self.legacy_path, exc)
            return
        self.entries.update({key: self._stub(entry) if self._disk_only(key) else entry for key, entry in valid.items()})
        logger.info("Imported %d entries from %s", len(valid), self.legacy_path)

    @staticmethod
    def _serialise(entries: dict[str, Entry]) -> list[tuple]:
        return [(key, entry["t"], entry["ttl"], json.dumps(entry["data"], separators=(",", ":")))
                for key, entry in entries.items()]

    def _write(self, rows: list[tuple], deleted: Iterable[str]) -> None:
        assert self._db is not None
        with self._db:  # one transaction
            if rows:
                self._db.executemany("INSERT OR REPLACE INTO entries (key, t, ttl, data) VALUES (?, ?, ?, ?)", rows)
            if deleted:
                self._db.executemany("DELETE FROM entries WHERE key = ?", [(key,) for key in deleted])

    def _schedule_save(self) -> None:
        if self._db is not None and (self._save_task is None or self._save_task.done()):
            self._save_task = asyncio.create_task(self._flush())

    async def _flush(self) -> None:
        await asyncio.sleep(SAVE_DELAY_SECONDS)
        loop = asyncio.get_running_loop()
        while self._dirty or self._deleted:
            dirty, deleted = self._dirty, self._deleted
            self._dirty, self._deleted = set(), set()
            written = {key: self.entries[key] for key in dirty if key in self.entries}
            try:
                # Serialise here, where nothing else changes the entries; the disk write happens in a thread.
                await loop.run_in_executor(None, self._write, self._serialise(written), deleted)
            except Exception:
                # Keep serving from memory and retry these keys with the next change.
                logger.exception("Could not save %d cache changes to %s", len(dirty) + len(deleted), self.path)
                self._dirty |= dirty - self._deleted
                self._deleted |= deleted - self._dirty
                return
            for key, entry in written.items():
                # Saved disk-only entries leave memory, unless they changed again while being written.
                if self._disk_only(key) and key not in self._dirty and self.entries.get(key) is entry:
                    self.entries[key] = self._stub(entry)

    def _set(self, key: str, entry: Entry) -> None:
        self.entries[key] = entry
        self._dirty.add(key)
        self._deleted.discard(key)
        self._schedule_save()

    def _delete(self, keys: list[str]) -> None:
        for key in keys:
            del self.entries[key]
            self._deleted.add(key)
            self._dirty.discard(key)
        if keys:
            self._schedule_save()

    async def flush_pending(self) -> None:
        task = self._save_task
        if task is not None and not task.done():
            await task

    async def close(self) -> None:
        """Write pending changes and close the database."""
        await self.flush_pending()
        if self._db is not None:
            if self._dirty or self._deleted:
                self._save_task = None
                await self._flush()  # changes made while the last write was finishing
            self._db.close()
            self._db = None
        if self._reader is not None:
            self._reader.close()
            self._reader = None

    # ---------- Entries ----------
    @staticmethod
    def _entry_is_valid(entry: Any) -> bool:
        return isinstance(entry, dict) and "t" in entry and "ttl" in entry and "data" in entry

    def _is_fresh(self, entry: Any, now: float) -> bool:
        if not self._entry_is_valid(entry):
            return False
        if entry["ttl"] is None:
            return True
        try:
            return now - float(entry["t"]) < float(entry["ttl"])
        except (TypeError, ValueError):
            return False

    def _value(self, key: str, entry: Entry) -> tuple[bool, Any]:
        """(found, data) for an entry, reading a disk-only one from the database."""
        if entry.get("on_disk"):
            return self._read_data(key)
        return True, entry["data"]

    def _prune_expired(self, now: float) -> int:
        if now - self._last_cleanup < self.cleanup_interval:
            return 0
        self._last_cleanup = now
        expired_keys = []
        for key, entry in self.entries.items():
            if not self._entry_is_valid(entry) or entry["ttl"] is None:
                continue
            retention = 0 if key.startswith(self.disk_only_prefixes) else self.stale_retention
            try:
                is_too_old = now - float(entry["t"]) > float(entry["ttl"]) + retention
            except (TypeError, ValueError):
                continue
            if is_too_old:
                expired_keys.append(key)
        self._delete(expired_keys)
        if expired_keys:
            logger.info("Pruned %d expired cache entries", len(expired_keys))
        return len(expired_keys)

    async def get(self, key: str, ttl: float | None, fetch: Callable[[], Awaitable[Any]]) -> Any:
        """The cached value for ``key`` if younger than ``ttl`` seconds; otherwise ``await fetch()`` and save it.

        Concurrent callers for one key share a single fetch. If the fetch fails, an expired value is returned
        instead when there is one.
        """
        self._prune_expired(time.time())

        keyed_lock = self._locks.get(key)
        if keyed_lock is None:
            keyed_lock = _KeyLock()
            self._locks[key] = keyed_lock
        keyed_lock.users += 1
        try:
            async with keyed_lock.lock:
                hit = self.entries.get(key)
                if hit is not None and self._is_fresh(hit, time.time()):
                    found, data = self._value(key, hit)
                    if found:
                        return data
                try:
                    data = await fetch()
                except Exception as exc:
                    if hit is not None and self._entry_is_valid(hit):
                        found, stale = self._value(key, hit)
                        if found:
                            logger.warning("Serving stale cache data after refresh failed (%s)", type(exc).__name__)
                            return stale
                    raise
                self._set(key, {"t": time.time(), "ttl": ttl, "data": data})
                return data
        finally:
            keyed_lock.users -= 1
            if keyed_lock.users == 0 and self._locks.get(key) is keyed_lock:
                del self._locks[key]

    def is_fresh(self, key: str) -> bool:
        """True when ``get`` would return this key from cache without fetching."""
        return self._is_fresh(self.entries.get(key), time.time())

    def peek(self, key: str) -> Entry | None:
        """Return a cache entry without fetching (reading it from disk if it is kept there)."""
        entry = self.entries.get(key)
        if entry is None or not entry.get("on_disk"):
            return entry
        found, data = self._read_data(key)
        return {"t": entry["t"], "ttl": entry["ttl"], "data": data} if found else None

    def clear_expiring(self) -> int:
        """For /clearcache: remove everything except permanent entries."""
        keys = [key for key, entry in self.entries.items() if self._entry_is_valid(entry) and entry["ttl"] is not None]
        self._delete(keys)
        return len(keys)

    def stats(self) -> dict[str, Any]:
        permanent = expiring = malformed = on_disk = 0
        for entry in self.entries.values():
            if not self._entry_is_valid(entry):
                malformed += 1
                continue
            if entry.get("on_disk"):
                on_disk += 1
            if entry["ttl"] is None:
                permanent += 1
            else:
                expiring += 1
        return {
            "entries": len(self.entries),
            "permanent": permanent,
            "expiring": expiring,
            "on_disk": on_disk,
            "malformed": malformed,
            "active_key_locks": len(self._locks),
            "disk_writes_enabled": self._db is not None,
        }

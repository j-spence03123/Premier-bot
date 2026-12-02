import asyncio
import json
import time

import pytest

from services.cache import SqliteCache


@pytest.mark.asyncio
async def test_fresh_cache_hit_skips_fetch(tmp_path):
    cache = SqliteCache(tmp_path / "cache.sqlite3")
    cache.entries["key"] = {"t": time.time(), "ttl": 60, "data": [1, 2]}
    called = False

    async def fetch():
        nonlocal called
        called = True
        return []

    assert await cache.get("key", 60, fetch) == [1, 2]
    assert called is False
    assert cache.stats()["entries"] == 1


@pytest.mark.asyncio
async def test_expired_cache_value_is_returned_when_refresh_fails(tmp_path):
    cache = SqliteCache(tmp_path / "cache.sqlite3")
    cache.entries["key"] = {"t": time.time() - 10, "ttl": 1, "data": "stale"}

    async def fetch():
        raise RuntimeError("temporary API outage")

    assert await cache.get("key", 1, fetch) == "stale"


@pytest.mark.asyncio
async def test_concurrent_requests_share_one_refresh(tmp_path):
    cache = SqliteCache(tmp_path / "cache.sqlite3")
    calls = 0

    async def fetch():
        nonlocal calls
        calls += 1
        await asyncio.sleep(0.01)
        return {"match": "abc"}

    first, second = await asyncio.gather(
        cache.get("match", 30, fetch), cache.get("match", 30, fetch)
    )
    await cache.flush_pending()

    assert first == second == {"match": "abc"}
    assert calls == 1
    assert cache.stats()["active_key_locks"] == 0


@pytest.mark.asyncio
async def test_clear_expiring_preserves_permanent_summaries(tmp_path):
    cache = SqliteCache(tmp_path / "cache.sqlite3")
    cache.entries = {
        "summary": {"t": 1, "ttl": None, "data": {"score": "13-8"}},
        "temporary": {"t": 1, "ttl": 60, "data": []},
    }

    assert cache.clear_expiring() == 1
    await cache.flush_pending()
    assert set(cache.entries) == {"summary"}


@pytest.mark.asyncio
async def test_pruning_keeps_permanent_values_and_recent_stale_entries(tmp_path):
    cache = SqliteCache(tmp_path / "cache.sqlite3", stale_retention=100, cleanup_interval=0)
    cache.entries = {
        "old": {"t": 1, "ttl": 10, "data": 0},
        "stale": {"t": 100, "ttl": 10, "data": 1},
        "permanent": {"t": 1, "ttl": None, "data": 2},
    }

    assert cache._prune_expired(now=200) == 1
    await cache.flush_pending()
    assert set(cache.entries) == {"stale", "permanent"}


@pytest.mark.asyncio
async def test_cached_api_reuses_fresh_responses_per_path_and_params(tmp_path):
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    from services.valorant_api import CachedApi

    henrik = SimpleNamespace(get=AsyncMock(return_value={"rank": 1}))
    api = CachedApi(henrik, SqliteCache(tmp_path / "cache.sqlite3"))

    assert not api.is_cached("/mmr", size=1)
    assert await api.cached("/mmr", 60, size=1) == {"rank": 1}
    assert await api.cached("/mmr", 60, size=1) == {"rank": 1}
    assert henrik.get.await_count == 1 and api.is_cached("/mmr", size=1)
    await api.cached("/mmr", 60, size=2)
    assert henrik.get.await_args.kwargs == {"size": 2}


@pytest.mark.asyncio
async def test_entries_survive_a_restart_and_deletes_are_saved(tmp_path):
    path = tmp_path / "cache.sqlite3"
    cache = SqliteCache(path)
    await cache.get("keep", None, lambda: asyncio.sleep(0, result={"a": 1}))
    await cache.get("drop", 60, lambda: asyncio.sleep(0, result=[1]))
    await cache.close()

    reopened = SqliteCache(path)
    assert reopened.entries["keep"]["data"] == {"a": 1} and reopened.entries["keep"]["ttl"] is None
    assert reopened.clear_expiring() == 1
    await reopened.close()

    assert set(SqliteCache(path).entries) == {"keep"}


@pytest.mark.asyncio
async def test_only_changed_entries_are_written(tmp_path, monkeypatch):
    cache = SqliteCache(tmp_path / "cache.sqlite3")
    for key in ("one", "two"):
        await cache.get(key, 60, lambda key=key: asyncio.sleep(0, result=key))
    await cache.flush_pending()
    writes = []
    original = cache._write
    monkeypatch.setattr(cache, "_write", lambda rows, deleted: (writes.append([row[0] for row in rows]),
                                                                 original(rows, deleted)))

    await cache.get("three", 60, lambda: asyncio.sleep(0, result=3))
    await cache.close()

    assert writes == [["three"]]


def test_the_old_json_cache_is_imported_once_and_kept_as_a_backup(tmp_path):
    legacy = tmp_path / "cache.json"
    legacy.write_text(json.dumps({"good": {"t": 1, "ttl": None, "data": [1]}, "bad": {"data": 2}}))

    cache = SqliteCache(tmp_path / "cache.sqlite3", legacy_path=legacy)

    assert set(cache.entries) == {"good"}
    assert not legacy.exists() and (tmp_path / "cache.json.migrated").exists()
    assert set(SqliteCache(tmp_path / "cache.sqlite3", legacy_path=legacy).entries) == {"good"}


def test_an_unreadable_old_json_cache_is_left_alone(tmp_path):
    legacy = tmp_path / "cache.json"
    legacy.write_text("{not json")
    cache = SqliteCache(tmp_path / "cache.sqlite3", legacy_path=legacy)
    assert cache.entries == {} and legacy.read_text() == "{not json"
    assert cache.stats()["disk_writes_enabled"] is True


def test_a_corrupt_database_is_moved_aside_and_replaced(tmp_path):
    path = tmp_path / "cache.sqlite3"
    path.write_bytes(b"this is not a sqlite database" * 100)
    cache = SqliteCache(path)
    assert cache.stats()["disk_writes_enabled"] is True
    assert len(list(tmp_path.glob("cache.sqlite3.corrupt-*"))) == 1


@pytest.mark.asyncio
async def test_match_details_leave_memory_once_saved_and_are_read_back_from_disk(tmp_path):
    path = tmp_path / "cache.sqlite3"
    cache = SqliteCache(path)
    detail = {"players": [{"name": "A"}] * 10}
    await cache.get("matchdetail:m1", 60, lambda: asyncio.sleep(0, result=detail))
    await cache.get("summary", 60, lambda: asyncio.sleep(0, result={"small": True}))
    await cache.flush_pending()

    assert cache.entries["matchdetail:m1"]["data"] is None and cache.entries["summary"]["data"] == {"small": True}
    assert cache.stats()["on_disk"] == 1
    assert await cache.get("matchdetail:m1", 60, lambda: pytest.fail("should not refetch")) == detail
    assert cache.peek("matchdetail:m1")["data"] == detail and cache.is_fresh("matchdetail:m1")
    await cache.close()

    reopened = SqliteCache(path)
    assert reopened.entries["matchdetail:m1"]["data"] is None
    assert reopened.peek("matchdetail:m1")["data"] == detail
    await reopened.close()


@pytest.mark.asyncio
async def test_a_missing_disk_row_is_fetched_again(tmp_path):
    cache = SqliteCache(tmp_path / "cache.sqlite3")
    cache.entries["matchdetail:gone"] = {"t": time.time(), "ttl": 60, "data": None, "on_disk": True}
    assert await cache.get("matchdetail:gone", 60, lambda: asyncio.sleep(0, result="fresh")) == "fresh"
    assert cache.peek("matchdetail:nothing") is None
    await cache.close()


@pytest.mark.asyncio
async def test_expired_match_details_are_pruned_without_a_stale_grace_period(tmp_path):
    cache = SqliteCache(tmp_path / "cache.sqlite3", stale_retention=100, cleanup_interval=0)
    cache.entries = {
        "matchdetail:old": {"t": 100, "ttl": 50, "data": None, "on_disk": True},
        "matchdetail:new": {"t": 180, "ttl": 50, "data": None, "on_disk": True},
        "stale": {"t": 100, "ttl": 50, "data": 1},
    }
    assert cache._prune_expired(now=200) == 1
    assert set(cache.entries) == {"matchdetail:new", "stale"}
    await cache.close()

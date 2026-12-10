"""HenrikDev VALORANT API client with a shared rate limit, bounded concurrency and retries."""

from __future__ import annotations

import asyncio
import contextvars
import heapq
import itertools
import json
import logging
import time
from collections.abc import Awaitable, Iterator
from contextlib import contextmanager
from typing import TYPE_CHECKING, Any
from urllib.parse import quote

import aiohttp

if TYPE_CHECKING:
    from services.cache import SqliteCache

logger = logging.getLogger(__name__)

# Seconds between real HenrikDev requests in background scans, to stay under the basic key's rate limit.
REQUEST_PACING_SECONDS = 2.3
# Requests allowed at once before the rate limit spaces them out. With one request per REQUEST_PACING_SECONDS,
# no 60-second window can see more than RATE_LIMIT_BURST + 60 / 2.3 = 30 requests, the basic key's limit.
RATE_LIMIT_BURST = 4

_background_requests: contextvars.ContextVar[bool] = contextvars.ContextVar("background_requests", default=False)


@contextmanager
def background_requests() -> Iterator[None]:
    """Mark HenrikDev requests made inside this block (and tasks it starts) as background work.

    While requests are waiting for the rate limit, commands people are waiting on go first.
    """
    token = _background_requests.set(True)
    try:
        yield
    finally:
        _background_requests.reset(token)


class RateLimiter:
    """A token bucket: ``burst`` requests at once, then one more every ``interval`` seconds.

    Waiting requests are released in priority order (interactive before background), oldest first.
    """

    def __init__(self, interval: float = REQUEST_PACING_SECONDS, burst: int = RATE_LIMIT_BURST):
        self.interval = interval
        self.burst = burst
        self._tokens = float(burst)
        self._updated: float | None = None
        self._paused_until = 0.0
        self._waiters: list[tuple[int, int, asyncio.Future]] = []
        self._order = itertools.count()
        self._dispatcher: asyncio.Task | None = None

    def _refill(self, now: float) -> None:
        if self._updated is not None:
            self._tokens = min(float(self.burst), self._tokens + (now - self._updated) / self.interval)
        self._updated = now

    def _delay(self, now: float) -> float:
        self._refill(now)
        token_delay = 0.0 if self._tokens >= 1 else (1 - self._tokens) * self.interval
        return max(self._paused_until - now, token_delay, 0.0)

    async def acquire(self, background: bool = False) -> None:
        loop = asyncio.get_running_loop()
        if not self._waiters and self._delay(loop.time()) == 0:
            self._tokens -= 1
            return
        future = loop.create_future()
        heapq.heappush(self._waiters, (1 if background else 0, next(self._order), future))
        if self._dispatcher is None or self._dispatcher.done():
            self._dispatcher = loop.create_task(self._dispatch(), name="henrik-rate-limit")
        await future

    async def _dispatch(self) -> None:
        loop = asyncio.get_running_loop()
        while self._waiters:
            delay = self._delay(loop.time())
            if delay > 0:
                await asyncio.sleep(delay)
                continue
            _, _, future = heapq.heappop(self._waiters)
            if future.done():  # its request was cancelled while waiting
                continue
            self._tokens -= 1
            future.set_result(None)

    def pause(self, seconds: float) -> None:
        """Stop releasing requests for ``seconds``, e.g. after the API answers 429 Too Many Requests."""
        now = asyncio.get_running_loop().time()
        self._refill(now)
        self._tokens = min(self._tokens, 0.0)
        self._paused_until = max(self._paused_until, now + seconds)


class ValorantAPIError(RuntimeError):
    def __init__(self, status: int, detail: Any):
        self.status = status
        self.detail = detail
        super().__init__(f"API {status}: {detail}")


# What a HenrikDev request can raise when the API or the network fails, as opposed to a bug in our code.
API_ERRORS = (ValorantAPIError, aiohttp.ClientError, asyncio.TimeoutError)


def is_not_found(exc: BaseException) -> bool:
    """True when the API answered 404, e.g. for a Riot ID or Premier team that doesn't exist."""
    return isinstance(exc, ValorantAPIError) and exc.status == 404


def account_region(account: dict[str, Any], affinity: str) -> str:
    """The region to query for a linked account: its own, or the bot's default."""
    return account.get("region") or affinity


def stored_matches_path(region: str, name: str, tag: str) -> str:
    return f"/valorant/v1/stored-matches/{region}/{quote(name)}/{quote(tag)}"


def mmr_history_path(region: str, name: str, tag: str) -> str:
    return f"/valorant/v1/mmr-history/{region}/{quote(name)}/{quote(tag)}"


def stored_mmr_history_path(region: str, name: str, tag: str) -> str:
    """Paged RR history for a PC account (v2), for backfilling more games than mmr_history_path returns."""
    return f"/valorant/v2/stored-mmr-history/{region}/pc/{quote(name)}/{quote(tag)}"


def mmr_path(region: str, name: str, tag: str) -> str:
    """Current rank (v3 MMR) for a PC account."""
    return f"/valorant/v3/mmr/{region}/pc/{quote(name)}/{quote(tag)}"


class RequestPacer:
    """Keeps real API requests at least ``interval`` seconds apart; cache hits never wait."""

    def __init__(self, interval: float = REQUEST_PACING_SECONDS):
        self.interval = interval
        self.last: float | None = None

    async def wait(self) -> None:
        if not self.interval:
            return
        loop = asyncio.get_running_loop()
        if self.last is not None:
            delay = self.interval - (loop.time() - self.last)
            if delay > 0:
                await asyncio.sleep(delay)
        self.last = loop.time()


class HenrikDevClient:
    def __init__(self, base_url: str, api_key: str, max_concurrency: int = 3, max_attempts: int = 3,
                 rate_limiter: RateLimiter | None = None):
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.max_attempts = max_attempts
        self.rate_limiter = rate_limiter or RateLimiter()
        self._semaphore = asyncio.Semaphore(max_concurrency)
        self._session: aiohttp.ClientSession | None = None

    def bind_session(self, session: aiohttp.ClientSession) -> None:
        """Use the bot-owned session so shutdown remains centralized."""
        self._session = session

    async def get(self, path: str, **params: Any) -> Any:
        if self._session is None or self._session.closed:
            raise RuntimeError("VALORANT API session is not ready")

        for attempt in range(self.max_attempts):
            retry_delay = None
            await self.rate_limiter.acquire(background=_background_requests.get())
            try:
                async with self._semaphore:
                    async with self._session.get(
                        self.base_url + path,
                        headers={"Authorization": self.api_key},
                        params=params,
                    ) as response:
                        try:
                            body = await response.json(content_type=None)
                        except (aiohttp.ContentTypeError, ValueError):
                            body = await response.text()

                        if response.status == 429:
                            try:
                                wait = max(0.0, min(float(response.headers.get("Retry-After", "1")), 30.0))
                            except ValueError:
                                wait = 1.0
                            self.rate_limiter.pause(wait)  # hold every request, not just this one
                        if response.status == 429 and attempt + 1 < self.max_attempts:
                            retry_delay = 0.0  # the rate limiter waits out Retry-After
                        elif response.status in (500, 502, 503, 504) and attempt + 1 < self.max_attempts:
                            retry_delay = min(0.5 * (2 ** attempt), 4.0)
                        elif response.status != 200:
                            if isinstance(body, dict):
                                detail = body.get("errors") or body
                            else:
                                detail = body
                            raise ValorantAPIError(response.status, detail)
                        else:
                            if not isinstance(body, dict) or "data" not in body:
                                raise ValorantAPIError(response.status, "response did not contain a data field")
                            return body["data"]
            except (aiohttp.ClientError, asyncio.TimeoutError):
                if attempt + 1 >= self.max_attempts:
                    raise
                retry_delay = min(0.5 * (2 ** attempt), 4.0)

            if retry_delay is not None:
                logger.warning("Retrying VALORANT API request after %.1fs (attempt %d/%d)",
                               retry_delay, attempt + 2, self.max_attempts)
                if retry_delay:
                    await asyncio.sleep(retry_delay)

        raise RuntimeError("VALORANT API request exhausted retries")


class CachedApi:
    """HenrikDev requests, answered from the JSON cache while the saved response is fresh."""

    def __init__(self, client: HenrikDevClient, cache: SqliteCache):
        self.client = client
        self.cache = cache

    @staticmethod
    def _key(path: str, params: dict[str, Any]) -> str:
        return path + json.dumps(params, sort_keys=True)

    async def get(self, path: str, **params: Any) -> Any:
        """Call the API without the cache."""
        return await self.client.get(path, **params)

    def cached(self, path: str, ttl: float | None, **params: Any) -> Awaitable[Any]:
        """Awaitable response, reusing a cached copy younger than ttl seconds (None keeps it forever)."""
        return self.cache.get(self._key(path, params), ttl, lambda: self.get(path, **params))

    def recent(self, path: str, max_age: float, **params: Any) -> tuple[bool, Any]:
        """(True, data) for a saved response at most ``max_age`` seconds old, without calling the API.

        Unlike cached(), the age limit is the caller's, so a response the match feed saved with a short TTL can
        still be reused, without rewriting the TTL the feed relies on.
        """
        entry = self.cache.peek(self._key(path, params))
        if not isinstance(entry, dict) or "data" not in entry:
            return False, None
        try:
            fresh = time.time() - float(entry["t"]) <= max_age
        except (KeyError, TypeError, ValueError):
            return False, None
        return (True, entry["data"]) if fresh else (False, None)

    def is_cached(self, path: str, **params: Any) -> bool:
        """True when cached() would answer without calling the API."""
        return self.cache.is_fresh(self._key(path, params))

"""HenrikDev VALORANT API client with bounded concurrency and retries."""

import asyncio
import json
import logging
from urllib.parse import quote

import aiohttp

logger = logging.getLogger(__name__)

# Seconds between real HenrikDev requests in background scans, to stay under the basic key's rate limit.
REQUEST_PACING_SECONDS = 2.3


class ValorantAPIError(RuntimeError):
    def __init__(self, status, detail):
        self.status = status
        self.detail = detail
        super().__init__(f"API {status}: {detail}")


# What a HenrikDev request can raise when the API or the network fails, as opposed to a bug in our code.
API_ERRORS = (ValorantAPIError, aiohttp.ClientError, asyncio.TimeoutError)


def is_not_found(exc):
    """True when the API answered 404, e.g. for a Riot ID or Premier team that doesn't exist."""
    return isinstance(exc, ValorantAPIError) and exc.status == 404


def account_region(account, affinity):
    """The region to query for a linked account: its own, or the bot's default."""
    return account.get("region") or affinity


def stored_matches_path(region, name, tag):
    return f"/valorant/v1/stored-matches/{region}/{quote(name)}/{quote(tag)}"


def mmr_history_path(region, name, tag):
    return f"/valorant/v1/mmr-history/{region}/{quote(name)}/{quote(tag)}"


def mmr_path(region, name, tag):
    """Current rank (v3 MMR) for a PC account."""
    return f"/valorant/v3/mmr/{region}/pc/{quote(name)}/{quote(tag)}"


class RequestPacer:
    """Keeps real API requests at least ``interval`` seconds apart; cache hits never wait."""

    def __init__(self, interval=REQUEST_PACING_SECONDS):
        self.interval = interval
        self.last = None

    async def wait(self):
        if not self.interval:
            return
        loop = asyncio.get_running_loop()
        if self.last is not None:
            delay = self.interval - (loop.time() - self.last)
            if delay > 0:
                await asyncio.sleep(delay)
        self.last = loop.time()


class HenrikDevClient:
    def __init__(self, base_url, api_key, max_concurrency=3, max_attempts=3):
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.max_attempts = max_attempts
        self._semaphore = asyncio.Semaphore(max_concurrency)
        self._session = None

    def bind_session(self, session):
        """Use the bot-owned session so shutdown remains centralized."""
        self._session = session

    async def get(self, path, **params):
        if self._session is None or self._session.closed:
            raise RuntimeError("VALORANT API session is not ready")

        for attempt in range(self.max_attempts):
            retry_delay = None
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

                        if response.status == 429 and attempt + 1 < self.max_attempts:
                            try:
                                retry_delay = max(0.0, min(float(response.headers.get("Retry-After", "1")), 30.0))
                            except ValueError:
                                retry_delay = 1.0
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
                await asyncio.sleep(retry_delay)

        raise RuntimeError("VALORANT API request exhausted retries")


class CachedApi:
    """HenrikDev requests, answered from the JSON cache while the saved response is fresh."""

    def __init__(self, client, cache):
        self.client = client
        self.cache = cache

    @staticmethod
    def _key(path, params):
        return path + json.dumps(params, sort_keys=True)

    async def get(self, path, **params):
        """Call the API without the cache."""
        return await self.client.get(path, **params)

    def cached(self, path, ttl, **params):
        """Awaitable response, reusing a cached copy younger than ttl seconds (None keeps it forever)."""
        return self.cache.get(self._key(path, params), ttl, lambda: self.get(path, **params))

    def is_cached(self, path, **params):
        """True when cached() would answer without calling the API."""
        return self.cache.is_fresh(self._key(path, params))

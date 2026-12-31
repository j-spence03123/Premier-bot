"""Rate limits for the requests a visitor can make before signing in."""

from __future__ import annotations

import ipaddress
import time
from collections import deque

from aiohttp import web

MAX_KEYS = 10_000  # visitors remembered at once; the longest quiet are forgotten first


class RateLimit:
    """At most ``limit`` uses in any ``seconds``, counted separately for each key."""

    def __init__(self, limit: int, seconds: float):
        self.limit = limit
        self.seconds = seconds
        self._uses: dict[str, deque[float]] = {}

    def allow(self, key: str = "", now: float | None = None) -> bool:
        now = time.monotonic() if now is None else now
        uses = self._uses.pop(key, None) or deque()
        while uses and uses[0] <= now - self.seconds:
            uses.popleft()
        allowed = len(uses) < self.limit
        if allowed:
            uses.append(now)
        self._uses[key] = uses  # now the newest key
        while len(self._uses) > MAX_KEYS:
            del self._uses[next(iter(self._uses))]
        return allowed


def visitor_address(request: web.Request) -> str:
    """The visitor's network address, for rate limits only: never use it to decide who someone is.

    The headers are only believed from a proxy on this machine. An IPv6 visitor usually has a whole /64 to pick
    addresses from, so that counts as one.
    """
    remote = request.remote or ""
    try:
        if ipaddress.ip_address(remote).is_loopback:
            forwarded = request.headers.get("X-Forwarded-For", "").rsplit(",", 1)[-1]
            remote = (request.headers.get("CF-Connecting-IP") or forwarded).strip() or remote
        address = ipaddress.ip_address(remote)
    except ValueError:
        return request.remote or ""
    if address.version == 6:
        return str(ipaddress.ip_network((address, 64), strict=False))
    return str(address)

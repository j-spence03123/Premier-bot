import asyncio

import pytest

from services.valorant_api import HenrikDevClient, RateLimiter, ValorantAPIError, background_requests


async def test_requests_within_the_burst_go_straight_away_then_are_spaced_out():
    limiter = RateLimiter(interval=0.05, burst=2)
    loop = asyncio.get_running_loop()
    start = loop.time()
    for _ in range(4):
        await limiter.acquire()
    # Two from the burst, then two more one interval apart.
    assert 0.09 <= loop.time() - start < 0.3


async def test_waiting_interactive_requests_go_before_background_ones():
    limiter = RateLimiter(interval=0.03, burst=1)
    await limiter.acquire()  # uses the only token, so the next ones queue
    order = []

    async def request(name, background):
        await limiter.acquire(background=background)
        order.append(name)

    background = [asyncio.create_task(request(f"poll {i}", True)) for i in range(2)]
    await asyncio.sleep(0)
    command = asyncio.create_task(request("command", False))
    await asyncio.gather(*background, command)

    assert order == ["command", "poll 0", "poll 1"]


async def test_a_cancelled_waiter_does_not_use_up_a_request():
    limiter = RateLimiter(interval=0.03, burst=1)
    await limiter.acquire()
    cancelled = asyncio.create_task(limiter.acquire())
    await asyncio.sleep(0)
    cancelled.cancel()
    loop = asyncio.get_running_loop()
    start = loop.time()
    await limiter.acquire()
    assert loop.time() - start < 0.06  # one interval, not two


async def test_pause_holds_every_request():
    limiter = RateLimiter(interval=0.01, burst=5)
    limiter.pause(0.08)
    loop = asyncio.get_running_loop()
    start = loop.time()
    await limiter.acquire()
    assert loop.time() - start >= 0.07


class FakeResponse:
    def __init__(self, status, body, headers=None):
        self.status, self._body, self.headers = status, body, headers or {}

    async def json(self, content_type=None):
        return self._body

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False


class FakeSession:
    closed = False

    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def get(self, url, headers, params):
        self.calls.append((url, params))
        return self.responses.pop(0)


def client_with(responses, limiter=None):
    client = HenrikDevClient("https://api.example/", "key", rate_limiter=limiter or RateLimiter(interval=0.001, burst=10))
    session = FakeSession(responses)
    client.bind_session(session)
    return client, session


async def test_get_returns_the_data_field():
    client, session = client_with([FakeResponse(200, {"data": {"rank": 1}})])
    assert await client.get("/mmr", size=1) == {"rank": 1}
    assert session.calls == [("https://api.example/mmr", {"size": 1})]


async def test_a_429_pauses_all_requests_for_retry_after_then_retries():
    limiter = RateLimiter(interval=0.001, burst=10)
    client, session = client_with([FakeResponse(429, {"errors": "slow down"}, {"Retry-After": "0.05"}),
                                   FakeResponse(200, {"data": "ok"})], limiter)
    loop = asyncio.get_running_loop()
    start = loop.time()
    assert await client.get("/x") == "ok"
    assert loop.time() - start >= 0.04 and len(session.calls) == 2


async def test_errors_raise_with_the_status():
    client, _ = client_with([FakeResponse(404, {"errors": [{"message": "not found"}]})])
    with pytest.raises(ValorantAPIError) as error:
        await client.get("/missing")
    assert error.value.status == 404


async def test_background_requests_are_marked_for_the_limiter():
    seen = []

    class RecordingLimiter(RateLimiter):
        async def acquire(self, background=False):
            seen.append(background)

    client, _ = client_with([FakeResponse(200, {"data": 1}), FakeResponse(200, {"data": 2})], RecordingLimiter())
    await client.get("/command")
    with background_requests():
        await asyncio.create_task(client.get("/poll"))  # tasks started inside the block inherit it
    assert seen == [False, True]

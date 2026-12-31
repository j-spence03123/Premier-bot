"""Smaller pieces behind the website: Discord OAuth calls, cache peeks, member lookups and settings."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import aiohttp
import discord
import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer

import website.auth as auth
from config import load_settings
from services import background_tasks
from services.cache import SqliteCache
from services.discord_helpers import find_guild_members
from services.valorant_api import CachedApi
from website.build import asset_catalog, current_rank, rank_points_v1, rank_points_v2


# ---------- Discord OAuth against a fake Discord ----------
@pytest.fixture
async def discord_api(monkeypatch):
    replies = {"token": (200, {"access_token": "a", "refresh_token": "r", "expires_in": 60}),
               "member": (200, {"user": {"id": "7", "username": "kit"}, "nick": None})}
    seen = []

    async def token(request):
        seen.append(dict(await request.post()))
        status, body = replies["token"]
        return web.json_response(body, status=status)

    async def member(request):
        seen.append(request.headers["Authorization"])
        status, body = replies["member"]
        return web.json_response(body, status=status)

    app = web.Application()
    app.router.add_post("/oauth2/token", token)
    app.router.add_get("/users/@me/guilds/42/member", member)
    server = TestServer(app)
    await server.start_server()
    monkeypatch.setattr(auth, "DISCORD_API", str(server.make_url("")).rstrip("/"))
    async with aiohttp.ClientSession() as http:
        yield SimpleNamespace(oauth=auth.DiscordOAuth(http, "id", "secret", "https://x/auth/callback", "42"),
                              replies=replies, seen=seen)
    await server.close()


async def test_oauth_exchanges_codes_and_reads_the_member(discord_api):
    oauth = discord_api.oauth
    assert "scope=identify+guilds.members.read" in oauth.authorize_url("s")
    assert (await oauth.exchange("code"))["access_token"] == "a"
    assert discord_api.seen[0]["grant_type"] == "authorization_code" and discord_api.seen[0]["code"] == "code"
    assert discord_api.seen[0]["client_secret"] == "secret"
    assert (await oauth.refresh("r"))["access_token"] == "a"
    assert (await oauth.member("a"))["user"]["id"] == "7"
    assert discord_api.seen[-1] == "Bearer a"


@pytest.mark.parametrize("status", [401, 403, 404])
async def test_oauth_treats_refusals_as_not_a_member(discord_api, status):
    discord_api.replies["member"] = (status, {"message": "no"})
    assert await discord_api.oauth.member("a") is None


async def test_oauth_tells_refused_codes_from_outages(discord_api):
    discord_api.replies["token"] = (400, {"error": "invalid_grant"})
    assert await discord_api.oauth.exchange("bad") is None
    discord_api.replies["token"] = (502, {})
    with pytest.raises(auth.DiscordUnavailable):
        await discord_api.oauth.exchange("code")
    discord_api.replies["member"] = (500, {})
    with pytest.raises(auth.DiscordUnavailable):
        await discord_api.oauth.member("a")


async def test_oauth_stops_asking_when_discord_says_to_wait(discord_api, monkeypatch):
    discord_api.replies["token"] = (429, {"retry_after": 30})
    for _ in range(5):
        with pytest.raises(auth.DiscordUnavailable):
            await discord_api.oauth.exchange("code")
    with pytest.raises(auth.DiscordUnavailable):
        await discord_api.oauth.member("a")
    assert len(discord_api.seen) == 1  # only the first one was sent
    discord_api.oauth._paused_until = 0
    assert (await discord_api.oauth.member("a"))["user"]["id"] == "7"


async def test_oauth_network_errors_are_outages():
    async with aiohttp.ClientSession() as http:
        oauth = auth.DiscordOAuth(http, "id", "secret", "https://x/cb", "42")
        oauth.http = Mock(post=Mock(side_effect=aiohttp.ClientConnectionError("down")),
                          get=Mock(side_effect=aiohttp.ClientConnectionError("down")))
        with pytest.raises(auth.DiscordUnavailable):
            await oauth.exchange("code")
        with pytest.raises(auth.DiscordUnavailable):
            await oauth.member("a")


# ---------- Reusing the bot's saved responses ----------
async def test_cached_api_recent_uses_the_callers_age_limit_without_fetching(tmp_path, monkeypatch):
    henrik = SimpleNamespace(get=AsyncMock(return_value={"rank": 1}))
    api = CachedApi(henrik, SqliteCache(tmp_path / "cache.sqlite3"))
    assert api.recent("/mmr", 900, size=1) == (False, None)

    clock = [1000.0]
    monkeypatch.setattr("services.valorant_api.time.time", lambda: clock[0])
    monkeypatch.setattr("services.cache.time.time", lambda: clock[0], raising=False)
    await api.cached("/mmr", 100, size=1)  # saved by the feed with a short TTL
    clock[0] += 300
    assert api.recent("/mmr", 900, size=1) == (True, {"rank": 1})  # past its TTL, but within ours
    assert api.recent("/mmr", 60, size=1) == (False, None)
    assert api.recent("/mmr", 900, size=2) == (False, None)
    assert henrik.get.await_count == 1


# ---------- Server members ----------
async def test_find_guild_members_skips_people_who_left():
    cached = SimpleNamespace(display_name="Cached")
    fetched = SimpleNamespace(display_name="Fetched")

    async def fetch_member(user_id):
        if user_id == 2:
            return fetched
        raise discord.NotFound(SimpleNamespace(status=404, reason="Not Found"), "Unknown Member")

    guild = SimpleNamespace(get_member=lambda user_id: cached if user_id == 1 else None, fetch_member=fetch_member)
    assert await find_guild_members(guild, [1, 2, 3, 1]) == {1: cached, 2: fetched}


async def test_find_guild_members_raises_when_discord_fails():
    async def fetch_member(user_id):
        raise discord.HTTPException(SimpleNamespace(status=500, reason="Error"), "down")

    guild = SimpleNamespace(get_member=lambda user_id: None, fetch_member=fetch_member)
    with pytest.raises(discord.HTTPException):
        await find_guild_members(guild, [1])


# ---------- Bot settings and the sync worker ----------
BASE = {"DISCORD_TOKEN": "t", "HENRIK_API_KEY": "k"}


def test_website_sync_settings(tmp_path):
    settings = load_settings({**BASE, "DATA_DIR": str(tmp_path)})
    assert settings.site_guild_id is None and settings.site_sync_seconds == 300 and settings.site_request_budget == 12
    assert settings.site_db_file == tmp_path / "site.sqlite3"
    settings = load_settings({**BASE, "SITE_GUILD_ID": "123", "SITE_SYNC_SECONDS": "600", "SITE_REQUEST_BUDGET": "0"})
    assert (settings.site_guild_id, settings.site_sync_seconds, settings.site_request_budget) == ("123", 600, 0)
    with pytest.raises(RuntimeError) as error:
        load_settings({**BASE, "SITE_GUILD_ID": "squad", "SITE_SYNC_SECONDS": "10", "SITE_REQUEST_BUDGET": "-1"})
    for name in ("SITE_GUILD_ID", "SITE_SYNC_SECONDS", "SITE_REQUEST_BUDGET"):
        assert name in str(error.value)


async def test_site_sync_worker_is_off_without_a_server(settings, caplog):
    client = Mock(wait_until_ready=AsyncMock(), is_closed=Mock(return_value=False))
    worker = background_tasks.SiteSyncWorker(client, SimpleNamespace(settings=settings))
    assert worker.store is None
    with caplog.at_level("INFO"):
        await worker.run()
    assert "SITE_GUILD_ID" in caplog.text
    client.wait_until_ready.assert_not_awaited()
    assert not settings.site_db_file.exists()


async def test_site_sync_worker_runs_a_sync(settings, monkeypatch, tmp_path):
    import dataclasses

    settings = dataclasses.replace(settings, site_guild_id="1", site_db_file=tmp_path / "site.sqlite3")
    runs = []

    class FakeSync:
        def __init__(self, client, app, store, guild_id, *, budget, premier_state=None):
            runs.append((guild_id, budget.left))

        async def run(self):
            return True

    monkeypatch.setattr(background_tasks, "SiteSync", FakeSync)
    worker = background_tasks.SiteSyncWorker(Mock(), SimpleNamespace(settings=settings))
    assert worker.interval == 300 and worker.store is not None
    await worker.run_once()
    assert runs == [("1", 12)]


# ---------- Parsers ----------
def test_rank_parsers_skip_unusable_entries():
    assert current_rank(None, None) is None
    assert rank_points_v1(None) == [] and rank_points_v2("nope") == []
    points = rank_points_v1([{"match_id": "M", "date_raw": 1765000000, "currenttier": 15, "ranking_in_tier": 40,
                              "elo": 1240, "mmr_change_to_last_game": 18}, "junk", {"match_id": None}])
    assert len(points) == 1 and points[0]["tier"] == 15 and points[0]["change"] == 18


def test_asset_catalog_without_data():
    catalog = asset_catalog(None, None)
    assert isinstance(catalog, dict)


def test_act_summaries_keep_games_wins_and_the_best_winning_rank():
    from website.build import act_ranks
    acts = act_ranks([
        {"season": {"id": "ABC", "short": "E9A3"}, "games": 30, "wins": 14, "wins_with_placements": 16,
         "end_tier": {"id": 17, "name": "Platinum 3"}, "end_rr": 55,
         "act_wins": [{"id": 16, "name": "Platinum 2"}, {"id": 18, "name": "Diamond 1"}, {"id": 0}, "junk"]},
        {"season": {"short": "e9a2"}, "games": 4, "wins": 1, "end_tier": None, "act_wins": None},
        {"season": {}}, "junk", {"games": 3},
    ])
    assert acts == [
        {"id": "abc", "short": "e9a3", "games": 30, "wins": 16, "end_tier": 17, "end_tier_name": "Platinum 3",
         "end_rr": 55, "win_tier": 18, "win_tier_name": "Diamond 1"},
        {"id": None, "short": "e9a2", "games": 4, "wins": 1, "end_tier": None, "end_tier_name": None,
         "end_rr": None, "win_tier": None, "win_tier_name": None},
    ]
    assert act_ranks(None) == [] and act_ranks({"nope": 1}) == []


def test_peak_rank_is_never_below_the_current_rank():
    def mmr(current, peak):
        return {"current": {"tier": {"id": current, "name": "Now"}, "rr": 40},
                "peak": {"tier": {"id": peak, "name": "Peak"}, "season": {"short": "e11a3"}}}

    from datetime import datetime, timezone
    now = datetime(2026, 12, 10, tzinfo=timezone.utc)
    lagging = current_rank(mmr(27, 24), now)
    assert (lagging["peak_tier"], lagging["peak_tier_name"], lagging["peak_season"]) == (27, "Now", None)
    higher = current_rank(mmr(20, 23), now)
    assert (higher["peak_tier"], higher["peak_season"]) == (23, "e11a3")
    unrated = current_rank(mmr(0, 24), now)
    assert unrated["peak_tier"] == 24


def test_play_tags_never_break_a_scoreboard(monkeypatch):
    from website import build

    def boom(detail, team_id):
        raise ValueError("odd match data")

    monkeypatch.setattr(build, "play_tags", boom)
    assert build._team_tags({}, "Red") == {}


def test_website_tag_colours_cover_every_bot_tag():
    from pathlib import Path

    from graphics.assets import PLAY_TAG_STYLES

    source = (Path(__file__).parent.parent / "web" / "src" / "tags.ts").read_text()
    for tag, (fill, ink, *solid) in PLAY_TAG_STYLES.items():
        line = next((row for row in source.splitlines() if row.strip().startswith(f'"{tag}":')), None)
        assert line, f"{tag} is missing from web/src/tags.ts"
        assert "#{:02x}{:02x}{:02x}".format(*fill) in line and "#{:02x}{:02x}{:02x}".format(*ink) in line
        assert ("solid: true" in line) == bool(solid)


def test_act_names_and_calendar():
    from datetime import datetime, timezone

    from website.build import act_calendar, act_name

    assert act_name("V26", "ACT VI") == "V26 · Act VI"
    assert act_name("EPISODE 9", "ACT III") == "Episode 9 · Act III"
    assert act_name(None, "ACT II") == "Act II" and act_name(None, None) == "Act"
    start, end = datetime(2026, 10, 14, tzinfo=timezone.utc), datetime(2027, 1, 6, tzinfo=timezone.utc)
    calendar = act_calendar([{"id": "b", "name": "ACT VI", "episode": "V26", "start": start, "end": end},
                             {"id": "a", "name": "ACT V", "episode": "V26", "start": start.replace(month=8), "end": start},
                             {"id": "x", "name": "no dates"}, "junk"])
    assert [act["id"] for act in calendar] == ["a", "b"]
    assert calendar[1] == {"id": "b", "name": "V26 · Act VI", "episode": "V26", "act": "Act VI",
                           "start": "2026-10-14T00:00:00Z", "end": "2027-01-06T00:00:00Z"}
    assert act_calendar(None) == []

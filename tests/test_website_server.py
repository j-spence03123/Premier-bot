"""The website server: Discord sign-in, the members-only API, static files and settings."""

import asyncio
import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch

import pytest
from aiohttp.test_utils import TestClient, TestServer

from website.auth import (
    OUTAGE_GRACE_SECONDS,
    RECHECK_SECONDS,
    DiscordUnavailable,
    SessionStore,
    confirm_membership,
    member_display_name,
)
from website.config import SETTING_NAMES, SiteSettings, _environment, demo_settings, load_site_settings
from website.demo import publish_demo
from website.limits import RateLimit, visitor_address
from website.server import SESSION_COOKIE, SIGN_INS_OVERALL, SIGN_INS_PER_VISITOR, STATE_COOKIE, create_app

MEMBER = {"user": {"id": "1001", "username": "ash", "global_name": "Ash G"}, "nick": "Ash"}
TOKEN = {"access_token": "access", "refresh_token": "refresh", "expires_in": 604800}


@pytest.fixture(scope="module")
def site_db(tmp_path_factory):
    folder = tmp_path_factory.mktemp("site")
    return asyncio.run(publish_demo(folder, now=datetime(2026, 12, 10, 12, tzinfo=timezone.utc)))


@pytest.fixture
def static_dir(tmp_path):
    folder = tmp_path / "dist"
    (folder / "assets").mkdir(parents=True)
    (folder / "index.html").write_text("<!doctype html><title>app</title>")
    (folder / "assets" / "app.js").write_text("console.log(1)")
    (tmp_path / "secret.txt").write_text("outside")
    return folder


def settings_for(tmp_path, site_db, static_dir, **changes):
    values = dict(site_db_file=site_db, session_db_file=tmp_path / "sessions.sqlite3", static_dir=static_dir,
                  guild_id="1", client_id="client", client_secret="secret", public_url="http://127.0.0.1:8090")
    values.update(changes)
    return SiteSettings(**values)


def fake_oauth(member=MEMBER, token=TOKEN):
    oauth = Mock()
    oauth.authorize_url = Mock(side_effect=lambda state: f"https://discord.com/oauth2/authorize?state={state}")
    oauth.exchange = AsyncMock(return_value=token)
    oauth.member = AsyncMock(return_value=member)
    oauth.refresh = AsyncMock(return_value=token)
    return oauth


async def client_for(settings, oauth=None):
    client = TestClient(TestServer(create_app(settings, oauth=oauth or fake_oauth())))
    await client.start_server()
    return client


async def sign_in(client):
    login = await client.get("/auth/login", allow_redirects=False)
    assert login.status == 302
    state = login.cookies[STATE_COOKIE].value
    assert login.headers["Location"].endswith(f"state={state}")
    return await client.get(f"/auth/callback?code=abc&state={state}", allow_redirects=False)


# ---------- Sign-in and the gate ----------
async def test_api_needs_a_signed_in_server_member(tmp_path, site_db, static_dir):
    client = await client_for(settings_for(tmp_path, site_db, static_dir))
    try:
        session = await (await client.get("/api/session")).json()
        assert session == {"signed_in": False, "display_name": None, "member": None, "site_name": "Premier",
                           "demo": False}
        for path in ("/api/status", "/api/overview", "/api/players", "/api/players/abc", "/api/matches/abc"):
            response = await client.get(path)
            assert response.status == 401, path
            assert (await response.json())["error"] == "signed_out"

        callback = await sign_in(client)
        assert callback.status == 302 and callback.headers["Location"] == "/"
        cookie = callback.cookies[SESSION_COOKIE]
        assert cookie["httponly"] and cookie["samesite"] == "Lax"

        session = await (await client.get("/api/session")).json()
        assert session["signed_in"] and session["display_name"] == "Ash"
        # The header links to the viewer's own profile: Discord ID 1001 is Ash in the demo data.
        ash = next(player for player in (await (await client.get("/api/players")).json())["players"]
                   if player["display_name"] == "Ash")
        assert session["member"] == ash["member"] and "1001" not in json.dumps(session)
        overview = await client.get("/api/overview")
        assert overview.status == 200
        assert overview.headers["Cache-Control"] == "no-store"
        assert "default-src 'self'" in overview.headers["Content-Security-Policy"]
        body = await overview.json()
        assert body["matches"] and body["status"]["last_success_at"]
        players = (await (await client.get("/api/players")).json())["players"]
        member = players[0]["member"]
        assert (await client.get(f"/api/players/{member}")).status == 200
        assert (await client.get(f"/api/players/{member}/nope")).status == 404
        assert (await client.get(f"/api/matches/{body['matches'][0]['id']}")).status == 200
        assert (await client.get("/api/matches/..%2F..%2Fetc")).status == 404

        logout = await client.post("/auth/logout", headers={"Origin": "https://evil.example"})
        assert logout.status == 403
        logout = await client.post("/auth/logout", headers={"Origin": "http://127.0.0.1:8090"})
        assert logout.status == 200
        assert (await client.get("/api/overview")).status == 401
    finally:
        await client.close()


async def test_cookies_are_secure_on_an_https_site(tmp_path, site_db, static_dir):
    settings = settings_for(tmp_path, site_db, static_dir, public_url="https://squad.example")
    client = await client_for(settings)
    try:
        login = await client.get("/auth/login", allow_redirects=False)
        state = login.cookies[STATE_COOKIE]
        assert state["secure"] and state["httponly"] and state["path"] == "/auth"
        callback = await client.get(f"/auth/callback?code=abc&state={state.value}", allow_redirects=False,
                                    cookies={STATE_COOKIE: state.value})
        session = callback.cookies[SESSION_COOKIE]
        assert session["secure"] and session["httponly"] and session["samesite"] == "Lax"
    finally:
        await client.close()


@pytest.mark.parametrize(("token", "member", "outcome"), [
    (None, MEMBER, "failed"),
    (TOKEN, None, "not-member"),
])
async def test_sign_in_refuses_non_members_and_bad_codes(tmp_path, site_db, static_dir, token, member, outcome):
    client = await client_for(settings_for(tmp_path, site_db, static_dir), fake_oauth(member=member, token=token))
    try:
        callback = await sign_in(client)
        assert callback.headers["Location"] == f"/?signin={outcome}"
        assert SESSION_COOKIE not in callback.cookies
        assert (await client.get("/api/players")).status == 401
    finally:
        await client.close()


async def test_sign_in_needs_the_matching_state(tmp_path, site_db, static_dir):
    oauth = fake_oauth()
    client = await client_for(settings_for(tmp_path, site_db, static_dir), oauth)
    try:
        await client.get("/auth/login", allow_redirects=False)
        callback = await client.get("/auth/callback?code=abc&state=forged", allow_redirects=False)
        assert callback.headers["Location"] == "/?signin=cancelled"
        oauth.exchange.assert_not_awaited()
    finally:
        await client.close()


async def test_sign_in_reports_a_discord_outage(tmp_path, site_db, static_dir):
    oauth = fake_oauth()
    oauth.exchange = AsyncMock(side_effect=DiscordUnavailable("timeout"))
    client = await client_for(settings_for(tmp_path, site_db, static_dir), oauth)
    try:
        assert (await sign_in(client)).headers["Location"] == "/?signin=unavailable"
    finally:
        await client.close()


@pytest.mark.parametrize(("roles", "outcome"), [([], "/?signin=pending"), (["5"], "/")])
async def test_joining_the_server_is_not_enough_before_its_screening(tmp_path, site_db, static_dir, roles, outcome):
    member = {**MEMBER, "pending": True, "roles": roles}  # a role lets someone in without the screening
    client = await client_for(settings_for(tmp_path, site_db, static_dir), fake_oauth(member=member))
    try:
        assert (await sign_in(client)).headers["Location"] == outcome
        assert (await client.get("/api/players")).status == (200 if roles else 401)
    finally:
        await client.close()


async def test_made_up_sign_ins_soon_stop_reaching_discord(tmp_path, site_db, static_dir):
    oauth = fake_oauth(token=None)
    client = await client_for(settings_for(tmp_path, site_db, static_dir), oauth)

    async def attempt(address):
        response = await client.get("/auth/callback?code=x&state=a", allow_redirects=False,
                                    headers={"Cookie": f"{STATE_COOKIE}=a", "CF-Connecting-IP": address})
        return response.headers["Location"].partition("=")[2]

    try:
        assert [await attempt("203.0.113.9") for _ in range(8)] == ["failed"] * SIGN_INS_PER_VISITOR + ["busy"] * 3
        assert await attempt("203.0.113.10") == "failed"  # someone else isn't locked out
        for number in range(100):
            await attempt(f"198.51.100.{number}")
        assert oauth.exchange.await_count == SIGN_INS_OVERALL
    finally:
        await client.close()


async def test_odd_requests_are_refused_not_server_errors(tmp_path, site_db, static_dir):
    client = await client_for(settings_for(tmp_path, site_db, static_dir))
    try:
        response = await client.get("/auth/callback?code=x&state=%C3%A9", allow_redirects=False,
                                    headers={"Cookie": f"{STATE_COOKIE}=a"})
        assert response.headers["Location"] == "/?signin=cancelled"
        for path in ("/favicon.svg%00", "/" + "a" * 3000):
            assert (await client.get(path)).status == 200, path[:20]  # the app shell, as for any unknown page
    finally:
        await client.close()


async def test_api_reports_when_the_bot_has_not_published(tmp_path, static_dir):
    client = await client_for(settings_for(tmp_path, tmp_path / "missing.sqlite3", static_dir))
    try:
        await sign_in(client)
        response = await client.get("/api/overview")
        assert response.status == 503 and (await response.json())["error"] == "no_data"
    finally:
        await client.close()


async def test_demo_mode_needs_no_sign_in(tmp_path, site_db, static_dir):
    settings = settings_for(tmp_path, site_db, static_dir, demo=True)
    client = TestClient(TestServer(create_app(settings)))
    await client.start_server()
    try:
        session = await (await client.get("/api/session")).json()
        assert session["demo"] is True and session["member"]
        assert (await client.get("/api/players")).status == 200
        assert (await client.get("/auth/login", allow_redirects=False)).headers["Location"] == "/"
    finally:
        await client.close()


async def test_a_viewer_without_linked_accounts_gets_no_profile_link(tmp_path, site_db, static_dir):
    outsider = {"user": {"id": "999", "username": "kit"}, "nick": None}
    client = await client_for(settings_for(tmp_path, site_db, static_dir), fake_oauth(member=outsider))
    try:
        await sign_in(client)
        session = await (await client.get("/api/session")).json()
        assert session["signed_in"] and session["member"] is None
    finally:
        await client.close()
    # Before the bot has published anything, there's nothing to link to either.
    client = await client_for(settings_for(tmp_path, tmp_path / "missing.sqlite3", static_dir))
    try:
        await sign_in(client)
        session = await (await client.get("/api/session")).json()
        assert session["signed_in"] and session["member"] is None
    finally:
        await client.close()


def test_the_sessions_file_is_readable_by_its_owner_only(tmp_path, caplog):
    path = tmp_path / "sessions.sqlite3"
    SessionStore(path).create("1001", "Ash", TOKEN)
    assert path.stat().st_mode & 0o777 == 0o600

    path.chmod(0o644)  # a file from before this check is tightened on the next start
    SessionStore(path)
    assert path.stat().st_mode & 0o777 == 0o600

    with patch("website.auth.os.chmod", side_effect=PermissionError("not yours")):
        SessionStore(path)  # a file the site can't change still opens, with a warning
    assert "Couldn't make" in caplog.text


# ---------- Membership re-checks ----------
async def test_membership_is_rechecked_and_leaving_the_server_ends_the_session(tmp_path):
    sessions = SessionStore(tmp_path / "sessions.sqlite3")
    now = time.time()
    cookie = sessions.create("1001", "Ash", TOKEN, now=now)
    session = sessions.get(cookie, now=now)
    oauth = fake_oauth()

    assert await confirm_membership(oauth, sessions, session, now=now + 60)
    oauth.member.assert_not_awaited()  # checked recently

    renamed = {**MEMBER, "nick": "Ashen"}
    oauth.member = AsyncMock(return_value=renamed)
    assert await confirm_membership(oauth, sessions, session, now=now + RECHECK_SECONDS + 1)
    assert sessions.get(cookie, now=now).display_name == "Ashen"

    oauth.member = AsyncMock(return_value=None)
    session = sessions.get(cookie, now=now)
    assert not await confirm_membership(oauth, sessions, session, now=now + 2 * RECHECK_SECONDS + 2)
    assert sessions.get(cookie, now=now) is None


async def test_a_member_put_back_into_screening_loses_their_session(tmp_path):
    sessions = SessionStore(tmp_path / "sessions.sqlite3")
    session = sessions.get(sessions.create("1001", "Ash", TOKEN, now=0), now=0)
    oauth = fake_oauth(member={**MEMBER, "pending": True})
    assert not await confirm_membership(oauth, sessions, session, now=RECHECK_SECONDS + 1)


async def test_a_discord_outage_keeps_recent_sessions_for_a_while(tmp_path):
    sessions = SessionStore(tmp_path / "sessions.sqlite3")
    cookie = sessions.create("1001", "Ash", TOKEN, now=0)
    session = sessions.get(cookie, now=0)
    oauth = fake_oauth()
    oauth.member = AsyncMock(side_effect=DiscordUnavailable("down"))

    assert await confirm_membership(oauth, sessions, session, now=RECHECK_SECONDS + 1)
    assert not await confirm_membership(oauth, sessions, session, now=OUTAGE_GRACE_SECONDS + 1)
    assert sessions.get(cookie, now=0) is not None  # not ended: Discord said nothing about membership


async def test_expired_tokens_are_refreshed_and_a_refused_refresh_ends_the_session(tmp_path):
    sessions = SessionStore(tmp_path / "sessions.sqlite3")
    cookie = sessions.create("1001", "Ash", {**TOKEN, "expires_in": 100}, now=0)
    session = sessions.get(cookie, now=0)
    oauth = fake_oauth(token={"access_token": "fresh", "expires_in": 604800})

    assert await confirm_membership(oauth, sessions, session, now=RECHECK_SECONDS + 1)
    oauth.member.assert_awaited_with("fresh")
    stored = sessions.get(cookie, now=0)
    assert stored.access_token == "fresh" and stored.refresh_token == "refresh"

    stored.token_expires_at = 0
    oauth.refresh = AsyncMock(return_value=None)
    assert not await confirm_membership(oauth, sessions, stored, now=3 * RECHECK_SECONDS)
    assert sessions.get(cookie, now=0) is None


def test_sessions_expire_and_store_only_a_hash_of_the_cookie(tmp_path):
    sessions = SessionStore(tmp_path / "sessions.sqlite3")
    cookie = sessions.create("1001", "Ash", TOKEN, now=0)
    assert cookie not in (tmp_path / "sessions.sqlite3").read_bytes().decode("latin-1")
    assert sessions.get(cookie, now=10 * 86400) is None
    assert sessions.get(None) is None and sessions.get("unknown") is None


def test_member_display_name_prefers_the_server_nickname():
    assert member_display_name(MEMBER) == "Ash"
    assert member_display_name({"user": {"username": "ash", "global_name": "Ash G"}}) == "Ash G"
    assert member_display_name({"user": {}}) == "Squad member"


# ---------- The frontend ----------
async def test_static_files_and_app_routes(tmp_path, site_db, static_dir):
    client = await client_for(settings_for(tmp_path, site_db, static_dir))
    try:
        asset = await client.get("/assets/app.js")
        assert asset.status == 200 and "immutable" in asset.headers["Cache-Control"]
        for path in ("/", "/players/abc/def", "/matches/123"):
            page = await client.get(path)
            assert page.status == 200 and "<title>app</title>" in await page.text()
            assert page.headers["X-Frame-Options"] == "DENY"
        escape = await client.get("/assets/..%2F..%2Fsecret.txt")
        assert "outside" not in await escape.text()
        assert (await client.get("/api/unknown")).status == 404
        assert "Strict-Transport-Security" not in (await client.get("/")).headers  # plain-http testing isn't pinned
    finally:
        await client.close()


async def test_an_https_site_tells_browsers_to_stay_on_https(tmp_path, site_db, static_dir):
    client = await client_for(settings_for(tmp_path, site_db, static_dir, public_url="https://squad.example.com"))
    try:
        for path in ("/", "/api/session", "/api/overview"):
            assert (await client.get(path)).headers["Strict-Transport-Security"] == "max-age=31536000", path
    finally:
        await client.close()


async def test_unbuilt_frontend_says_how_to_build_it(tmp_path, site_db):
    client = await client_for(settings_for(tmp_path, site_db, tmp_path / "no-dist"))
    try:
        response = await client.get("/")
        assert response.status == 503 and "npm run build" in await response.text()
    finally:
        await client.close()


# ---------- Limits ----------
def test_rate_limits_count_each_key_and_let_go_after_the_window(monkeypatch):
    limit = RateLimit(2, 60)
    assert [limit.allow("a", now=0), limit.allow("a", now=1), limit.allow("a", now=2)] == [True, True, False]
    assert limit.allow("b", now=2) and limit.allow("a", now=60)
    monkeypatch.setattr("website.limits.MAX_KEYS", 2)
    limit.allow("c", now=61)
    assert list(limit._uses) == ["a", "c"]


@pytest.mark.parametrize(("remote", "headers", "address"), [
    ("127.0.0.1", {"CF-Connecting-IP": "203.0.113.9", "X-Forwarded-For": "1.1.1.1"}, "203.0.113.9"),
    ("127.0.0.1", {"X-Forwarded-For": "6.6.6.6, 203.0.113.9"}, "203.0.113.9"),  # the first part is the visitor's word
    ("127.0.0.1", {"CF-Connecting-IP": "nonsense"}, "127.0.0.1"),
    ("127.0.0.1", {}, "127.0.0.1"),
    ("203.0.113.9", {"CF-Connecting-IP": "6.6.6.6"}, "203.0.113.9"),  # not from a proxy on this machine
    ("::1", {"CF-Connecting-IP": "2001:db8:1:2:3::4"}, "2001:db8:1:2::/64"),
    (None, {}, ""),
])
def test_visitor_addresses_come_from_the_local_proxy_only(remote, headers, address):
    assert visitor_address(Mock(remote=remote, headers=headers)) == address


# ---------- Settings ----------
def test_the_site_takes_only_its_own_settings_from_the_file(tmp_path, monkeypatch):
    bot, site = tmp_path / ".env", tmp_path / ".env.site"
    shared = "SITE_GUILD_ID=1\nDISCORD_CLIENT_ID=i\nDISCORD_CLIENT_SECRET=s\nSITE_URL=https://squad.example\n"
    bot.write_text(shared + "DISCORD_TOKEN=bot-secret\nSITE_PORT=8101\n")
    monkeypatch.setattr("website.config.find_dotenv", lambda: str(bot))
    monkeypatch.setattr("website.config.SITE_ENV_FILE", site)
    for name in (*SETTING_NAMES, "DISCORD_TOKEN"):
        monkeypatch.delenv(name, raising=False)
    assert load_site_settings().port == 8101
    assert "DISCORD_TOKEN" not in _environment() and "DISCORD_TOKEN" not in os.environ

    site.write_text(shared + "SITE_PORT=8102\n")  # its own file is used instead of the bot's
    assert load_site_settings().port == 8102
    monkeypatch.setenv("SITE_PORT", "8103")
    assert load_site_settings().port == 8103


def test_site_settings_need_the_discord_app_and_an_https_url(tmp_path):
    with pytest.raises(RuntimeError) as error:
        load_site_settings({"SITE_GUILD_ID": "abc", "SITE_URL": "http://squad.example", "SITE_PORT": "99999"})
    message = str(error.value)
    for problem in ("DISCORD_CLIENT_ID is missing", "DISCORD_CLIENT_SECRET is missing", "numeric ID",
                    "must start with https://", "not a port number"):
        assert problem in message

    settings = load_site_settings({
        "SITE_GUILD_ID": "123", "DISCORD_CLIENT_ID": "id", "DISCORD_CLIENT_SECRET": "secret",
        "SITE_URL": "https://squad.example/", "DATA_DIR": str(tmp_path), "SITE_PORT": "8100",
    })
    assert settings.redirect_uri == "https://squad.example/auth/callback"
    assert settings.secure_cookies and settings.port == 8100 and settings.host == "127.0.0.1"
    assert settings.site_db_file == tmp_path / "site.sqlite3"
    local = load_site_settings({"SITE_GUILD_ID": "1", "DISCORD_CLIENT_ID": "i", "DISCORD_CLIENT_SECRET": "s",
                                "SITE_URL": "http://localhost:8090"})
    assert not local.secure_cookies


def test_demo_settings_point_at_the_demo_folder(tmp_path):
    settings = demo_settings(tmp_path, 9000)
    assert settings.demo and settings.port == 9000 and settings.site_db_file == tmp_path / "site.sqlite3"
    assert isinstance(settings.static_dir, Path)

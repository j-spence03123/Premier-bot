"""The website's web server: Discord sign-in, a small read-only JSON API and the built frontend.

It only reads the site store the bot publishes, so a page view can never cause a HenrikDev request. Every
``/api`` route except ``/api/session`` needs a signed-in member of the website's Discord server.
"""

from __future__ import annotations

import asyncio
import logging
import secrets
import sqlite3
from collections.abc import Callable
from pathlib import Path
from typing import Any

import aiohttp
from aiohttp import web

from website import gambling_api, premier_api, vod_api
from website.auth import (
    DiscordOAuth,
    DiscordUnavailable,
    SessionStore,
    awaiting_screening,
    confirm_membership,
    member_display_name,
)
from website.config import SiteSettings
from website.limits import RateLimit, visitor_address
from website.store import StoreUnavailable, open_reader
from website.views import NotFound, SiteView

logger = logging.getLogger(__name__)

SESSION_COOKIE = "squad_session"
STATE_COOKIE = "squad_oauth_state"
# In demo mode the viewer is Ash, the first member in website/demo.py, so the header links somewhere.
DEMO_VIEWER_ID = "1001"
SETTINGS: web.AppKey[SiteSettings] = web.AppKey("settings", SiteSettings)
SESSIONS: web.AppKey[SessionStore] = web.AppKey("sessions", SessionStore)
OAUTH: web.AppKey[DiscordOAuth] = web.AppKey("oauth", DiscordOAuth)
HTTP: web.AppKey[aiohttp.ClientSession] = web.AppKey("http", aiohttp.ClientSession)
# Finishing a sign-in asks Discord to check a code, which anyone can make up. The limits are per visitor, so one can't
# lock everyone else out, and overall, so many can't get this machine's address (the bot's too) blocked by Discord.
VISITOR_SIGN_INS: web.AppKey[RateLimit] = web.AppKey("visitor_sign_ins", RateLimit)
ALL_SIGN_INS: web.AppKey[RateLimit] = web.AppKey("all_sign_ins", RateLimit)
SIGN_IN_WINDOW_SECONDS = 60
SIGN_INS_PER_VISITOR = 5
SIGN_INS_OVERALL = 40

SECURITY_HEADERS = {
    "Content-Security-Policy": (
        "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
        "img-src 'self' data: https://media.valorant-api.com https://cdn.henrikdev.xyz https://i.ytimg.com; "
        "connect-src 'self'; font-src 'self'; frame-src https://www.youtube-nocookie.com; "
        "frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
    ),
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "same-origin",
    "X-Frame-Options": "DENY",
}
# Browsers that have seen the site once only reach it over HTTPS for a year. Sent only when SITE_URL is https, so a
# localhost test over plain http never pins it.
HSTS = "max-age=31536000"


async def _security_headers(request: web.Request, response: web.StreamResponse) -> None:
    response.headers.update(SECURITY_HEADERS)
    if request.app[SETTINGS].secure_cookies:
        response.headers["Strict-Transport-Security"] = HSTS
    if request.path.startswith(("/api/", "/auth/")):
        response.headers["Cache-Control"] = "no-store"


def _json(data: Any, status: int = 200) -> web.Response:
    response = web.json_response(data, status=status)
    response.enable_compression()  # a long match history compresses well; skipped if the browser can't take it
    return response


def _error(status: int, code: str, message: str) -> web.Response:
    return _json({"error": code, "message": message}, status)


# ---------- Who is asking ----------
async def _viewer(request: web.Request) -> dict[str, str] | None:
    """The signed-in, confirmed server member making this request, or None."""
    settings = request.app[SETTINGS]
    if settings.demo:
        return {"display_name": "Demo viewer", "user_id": DEMO_VIEWER_ID}
    sessions = request.app[SESSIONS]
    cookie = request.cookies.get(SESSION_COOKIE)
    session = await asyncio.get_running_loop().run_in_executor(None, sessions.get, cookie)
    if session is None:
        return None
    if not await confirm_membership(request.app[OAUTH], sessions, session):
        return None
    return {"display_name": session.display_name, "user_id": session.user_id}


def _member_of(path: Path, discord_id: str) -> str | None:
    """The viewer's own member slug, for a link to their profile; None if they aren't on the site (yet)."""
    try:
        with open_reader(path) as reader:
            return reader.member_of(discord_id)
    except (StoreUnavailable, sqlite3.Error):
        return None


async def session_info(request: web.Request) -> web.Response:
    settings = request.app[SETTINGS]
    viewer = await _viewer(request)
    member = None
    if viewer is not None:
        member = await asyncio.get_running_loop().run_in_executor(
            None, _member_of, settings.site_db_file, viewer["user_id"])
    # The Discord ID stays here: the page only learns the member slug its own profile link needs.
    return _json({"signed_in": viewer is not None, "display_name": viewer["display_name"] if viewer else None,
                  "member": member, "site_name": settings.site_name, "demo": settings.demo})


def _page(build: Callable[[SiteView, web.Request], Any]) -> Callable[[web.Request], Any]:
    """An API route that needs a signed-in member and reads one snapshot of the site store."""

    async def handler(request: web.Request) -> web.Response:
        if await _viewer(request) is None:
            return _error(401, "signed_out", "Sign in with Discord to see the squad.")
        path = request.app[SETTINGS].site_db_file

        def work() -> Any:
            with open_reader(path) as reader:
                return build(SiteView(reader), request)

        try:
            return _json(await asyncio.get_running_loop().run_in_executor(None, work))
        except NotFound as exc:
            return _error(404, "not_found", str(exc))
        except StoreUnavailable as exc:
            logger.warning("Website data unavailable: %s", exc)
            return _error(503, "no_data", "The bot hasn't published any squad data yet.")

    return handler


def _match_id(request: web.Request) -> str:
    match_id = request.match_info["match_id"]
    if len(match_id) > 64 or not all(char.isalnum() or char == "-" for char in match_id):
        raise NotFound("No such squad match")
    return match_id.lower()


ROUTES: dict[str, Callable[[SiteView, web.Request], Any]] = {
    "/api/status": lambda view, request: view.status(),
    "/api/overview": lambda view, request: {"status": view.status(), **view.overview()},
    "/api/players": lambda view, request: {"status": view.status(), "players": view.players()},
    "/api/players/{member}": lambda view, request: view.profile(request.match_info["member"]),
    "/api/players/{member}/{account}": lambda view, request: view.profile(
        request.match_info["member"], request.match_info["account"]),
    "/api/matches/{match_id}": lambda view, request: view.match(_match_id(request)),
}


# ---------- Sign-in ----------
def _set_cookie(response: web.StreamResponse, settings: SiteSettings, name: str, value: str, max_age: int,
                path: str = "/") -> None:
    response.set_cookie(name, value, max_age=max_age, path=path, httponly=True, samesite="Lax",
                        secure=settings.secure_cookies)


async def login(request: web.Request) -> web.StreamResponse:
    settings = request.app[SETTINGS]
    if settings.demo:
        raise web.HTTPFound("/")
    state = secrets.token_urlsafe(24)
    response = web.HTTPFound(request.app[OAUTH].authorize_url(state))
    _set_cookie(response, settings, STATE_COOKIE, state, 600, path="/auth")
    raise response


def _sign_in_allowed(request: web.Request) -> bool:
    return request.app[VISITOR_SIGN_INS].allow(visitor_address(request)) and request.app[ALL_SIGN_INS].allow()


async def callback(request: web.Request) -> web.StreamResponse:
    settings, sessions, oauth = request.app[SETTINGS], request.app[SESSIONS], request.app[OAUTH]
    expected = request.cookies.get(STATE_COOKIE) or ""
    state, code = request.query.get("state", ""), request.query.get("code", "")
    outcome = "cancelled"
    matches = secrets.compare_digest(state.encode(errors="replace"), expected.encode(errors="replace"))
    if expected and code and matches and not _sign_in_allowed(request):
        outcome = "busy"
    elif expected and code and matches:
        try:
            token = await oauth.exchange(code)
            member = await oauth.member(token["access_token"]) if token else None
        except DiscordUnavailable as exc:
            logger.warning("Discord sign-in unavailable: %s", exc)
            outcome = "unavailable"
        else:
            outcome = "failed" if not token else "not-member" if member is None else "pending"
            if token and member is not None and not awaiting_screening(member):
                cookie = await asyncio.get_running_loop().run_in_executor(
                    None, sessions.create, str(member["user"].get("id") or ""), member_display_name(member), token)
                response = web.HTTPFound("/")
                _set_cookie(response, settings, SESSION_COOKIE, cookie, 7 * 86400)
                response.del_cookie(STATE_COOKIE, path="/auth")
                raise response
    response = web.HTTPFound(f"/?signin={outcome}")
    response.del_cookie(STATE_COOKIE, path="/auth")
    raise response


async def logout(request: web.Request) -> web.Response:
    settings = request.app[SETTINGS]
    origin = request.headers.get("Origin")
    if origin and origin.rstrip("/") != settings.public_url:
        return _error(403, "bad_origin", "Sign out from the site itself.")
    if not settings.demo:
        cookie = request.cookies.get(SESSION_COOKIE)
        await asyncio.get_running_loop().run_in_executor(None, request.app[SESSIONS].delete, cookie)
    response = _json({"signed_in": False})
    response.del_cookie(SESSION_COOKIE, path="/")
    return response


# ---------- The frontend ----------
def _static_file(static_dir: Path, path: str) -> Path | None:
    """A built file inside ``static_dir``, never outside it."""
    root = static_dir.resolve()
    try:
        candidate = (root / path.lstrip("/")).resolve()
        if candidate != root and root in candidate.parents and candidate.is_file():
            return candidate
    except (OSError, ValueError):  # a path no file can have, like one with a null character in it
        pass
    return None


async def frontend(request: web.Request) -> web.StreamResponse:
    """Built assets, or the app shell for any page route (the app routes in the browser)."""
    static_dir = request.app[SETTINGS].static_dir
    if request.path.startswith(("/api/", "/auth/")):
        return _error(404, "not_found", "No such route.")
    found = _static_file(static_dir, request.path)
    if found:
        response = web.FileResponse(found)
        if request.path.startswith("/assets/"):
            response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        return response
    index = static_dir / "index.html"
    if not index.is_file():
        return web.Response(status=503, text="The website frontend isn't built yet. Run `npm run build` in web/.")
    response = web.FileResponse(index)
    response.headers["Cache-Control"] = "no-cache"
    return response


# ---------- The app ----------
def create_app(settings: SiteSettings, *, oauth: DiscordOAuth | None = None,
               sessions: SessionStore | None = None) -> web.Application:
    app = web.Application(client_max_size=64 * 1024)
    app[SETTINGS] = settings
    app[SESSIONS] = sessions or SessionStore(settings.session_db_file)
    app[VISITOR_SIGN_INS] = RateLimit(SIGN_INS_PER_VISITOR, SIGN_IN_WINDOW_SECONDS)
    app[ALL_SIGN_INS] = RateLimit(SIGN_INS_OVERALL, SIGN_IN_WINDOW_SECONDS)
    app.on_response_prepare.append(_security_headers)

    if oauth is not None:
        app[OAUTH] = oauth
    elif not settings.demo:
        async def open_http(app: web.Application) -> Any:
            http = aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=10, connect=5))
            app[HTTP] = http
            app[OAUTH] = DiscordOAuth(http, settings.client_id, settings.client_secret, settings.redirect_uri,
                                      settings.guild_id)
            yield
            await http.close()

        app.cleanup_ctx.append(open_http)

    app.router.add_get("/api/session", session_info)
    for path, build in ROUTES.items():
        app.router.add_get(path, _page(build))
    premier_api.add_routes(app)
    vod_api.add_routes(app)
    gambling_api.add_routes(app)
    app.router.add_get("/auth/login", login)
    app.router.add_get("/auth/callback", callback)
    app.router.add_post("/auth/logout", logout)
    app.router.add_get("/{tail:.*}", frontend)
    return app

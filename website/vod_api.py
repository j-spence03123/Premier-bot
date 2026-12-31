"""The VOD review API: post a YouTube VOD, comment timestamped notes on it, and browse VODs by player and agent.

Every route needs a signed-in server member, as the rest of the API does, and changes pass the same checks as the
Premier section's (the site's origin, the session's CSRF token, a small JSON object): see website/premier_api.py.

Anyone signed in may post a VOD (of themselves or another member) and comment. A VOD can be edited or deleted by
whoever posted it, the player it's of, and managers (the server's administrators). A comment can be edited by its
author, and deleted by its author or a manager.
"""

from __future__ import annotations

import asyncio
import logging
import re
from collections.abc import Callable
from datetime import date, datetime, timedelta, timezone
from typing import Any

from aiohttp import web

from website.premier_api import Refused, _error, _json, _settings, _viewer, accept_change, csrf_token
from website.premier_state import Conflict
from website.store import StoreUnavailable, open_reader
from website.views import NotFound
from website.vod_state import VOD_DB_NAME, VodStore, youtube_id
from website.vod_views import VodView

logger = logging.getLogger(__name__)

TITLE_LIMIT = 100
DESCRIPTION_LIMIT = 2000
COMMENT_LIMIT = 2000
LONGEST_VOD_SECONDS = 12 * 3600
EARLIEST_GAME = date(2020, 6, 2)  # VALORANT's release
CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")


def _store(request: web.Request) -> VodStore:
    return VodStore(_settings(request).data_dir / VOD_DB_NAME)


def _csrf(request: web.Request) -> str:
    from website.server import SESSION_COOKIE
    return csrf_token(request.cookies.get(SESSION_COOKIE), _settings(request).demo)


def _number(request: web.Request, key: str) -> int:
    value = request.match_info[key]
    if not value.isascii() or not value.isdigit() or len(value) > 12:
        raise NotFound("That VOD doesn't exist, or it was deleted")
    return int(value)


def _text(body: dict[str, Any], key: str, label: str, limit: int, *, required: bool = False,
          multiline: bool = False) -> str:
    value = body.get(key, "")
    if value is None:
        value = ""
    if not isinstance(value, str):
        raise Refused(400, "invalid", f"{label} must be text.")
    value = value.replace("\r\n", "\n").strip()
    if not multiline:
        value = " ".join(value.split())
    value = CONTROL.sub("", value)
    if required and not value:
        raise Refused(400, "invalid", f"{label} can't be empty.")
    if len(value) > limit:
        raise Refused(400, "invalid", f"{label} can be at most {limit} characters.")
    return value


def _seconds(body: dict[str, Any]) -> int | None:
    value = body.get("at")
    if value is None or value == "":
        return None
    if type(value) is not int or not 0 <= value <= LONGEST_VOD_SECONDS:
        raise Refused(400, "invalid", "The timestamp must be a time in the video, like 1:23.")
    return value


# ---------- Handlers ----------
def read(build: Callable[[VodView, web.Request], Any]) -> Callable[[web.Request], Any]:
    async def handler(request: web.Request) -> web.StreamResponse:
        viewer = await _viewer(request)
        if viewer is None:
            return _error(401, "signed_out", "Sign in with Discord to see the squad.")
        settings = _settings(request)

        def work() -> Any:
            with open_reader(settings.site_db_file) as reader:
                return build(VodView(reader, _store(request), viewer_id=viewer["user_id"]), request)

        try:
            return _json(await asyncio.get_running_loop().run_in_executor(None, work))
        except NotFound as exc:
            return _error(404, "not_found", str(exc))
        except StoreUnavailable as exc:
            logger.warning("Website data unavailable: %s", exc)
            return _error(503, "no_data", "The bot hasn't published any squad data yet.")

    return handler


def write(action: Callable[[VodView, dict[str, Any], web.Request, dict[str, str]], Any]) -> Callable[[web.Request], Any]:
    async def handler(request: web.Request) -> web.StreamResponse:
        settings = _settings(request)
        try:
            viewer, body = await accept_change(request)
        except Refused as exc:
            return _error(exc.status, exc.code, str(exc), **exc.extra)

        def work() -> Any:
            with open_reader(settings.site_db_file) as reader:
                return action(VodView(reader, _store(request), viewer_id=viewer["user_id"]), body, request, viewer)

        try:
            return _json(await asyncio.get_running_loop().run_in_executor(None, work))
        except Refused as exc:
            return _error(exc.status, exc.code, str(exc), **exc.extra)
        except Conflict as exc:
            return _error(409, "conflict", str(exc))
        except (NotFound, LookupError) as exc:
            return _error(404, "not_found", str(exc))
        except StoreUnavailable:
            return _error(503, "no_data", "The bot hasn't published any squad data yet.")

    return handler


# ---------- Reads ----------
def index(view: VodView, request: web.Request) -> Any:
    player = request.query.get("player")
    return view.index(_csrf(request), player[:40] if player else None)


def vod_page(view: VodView, request: web.Request) -> Any:
    return view.vod(_number(request, "vod_id"), _csrf(request))


# ---------- Writes ----------
def _vod_fields(view: VodView, body: dict[str, Any], viewer: dict[str, str]) -> dict[str, Any]:
    link = body.get("url")
    video = youtube_id(link) if isinstance(link, str) and len(link) <= 300 else None
    if not video:
        raise Refused(400, "invalid", "Paste a YouTube link, like https://youtu.be/… or https://www.youtube.com/watch?v=…")
    agents = {str(agent["name"]).casefold(): str(agent["name"]) for agent in view.agents()}
    agent = agents.get(str(body.get("agent") or "").casefold()) if isinstance(body.get("agent"), str) else None
    if not agent:
        raise Refused(400, "invalid", "Choose the agent played in this VOD.")
    map_name = body.get("map")
    if map_name in (None, ""):
        map_name = None
    else:
        known = {name.casefold(): name for name in view.map_names()}
        map_name = known.get(map_name.casefold()) if isinstance(map_name, str) else None
        if map_name is None:
            raise Refused(400, "invalid", "Choose one of the maps, or leave the map out.")
    player = body.get("player") or view.viewer_member
    if not isinstance(player, str) or player not in view.ids:
        raise Refused(400, "invalid", "Choose whose VOD this is: a squad member on the site.")
    played_on = body.get("played_on")
    try:
        day = date.fromisoformat(played_on) if isinstance(played_on, str) and len(played_on) == 10 else None
    except ValueError:
        day = None
    latest = (datetime.now(timezone.utc) + timedelta(days=1)).date()  # tomorrow in UTC is today somewhere
    if day is None or not EARLIEST_GAME <= day <= latest:
        raise Refused(400, "invalid", "Enter the date the game was played.")
    return {"video_id": video, "title": _text(body, "title", "The title", TITLE_LIMIT, required=True),
            "description": _text(body, "description", "The notes", DESCRIPTION_LIMIT, multiline=True),
            "agent": agent, "map": map_name, "player_id": view.ids[player], "played_on": day.isoformat()}


def create_vod(view: VodView, body: dict[str, Any], request: web.Request, viewer: dict[str, str]) -> Any:
    fields = _vod_fields(view, body, viewer)
    vod_id = view.store.create_vod(fields, viewer["user_id"], viewer["display_name"])
    return {"ok": True, "id": vod_id}


def update_vod(view: VodView, body: dict[str, Any], request: web.Request, viewer: dict[str, str]) -> Any:
    vod_id = _number(request, "vod_id")
    current = view.store.vod(vod_id)
    if current is None:
        raise NotFound("That VOD doesn't exist, or it was deleted")
    if not view.can_edit_vod(current):
        raise Refused(403, "forbidden", "Only whoever posted this VOD, its player or a manager can change it.")
    if body.get("delete") is True:
        view.store.delete_vod(vod_id)
        return {"ok": True, "deleted": True}
    revision = body.get("revision")
    if type(revision) is not int:
        raise Refused(400, "invalid", "Missing the VOD's revision.")
    new = view.store.update_vod(vod_id, _vod_fields(view, body, viewer), revision)
    return {"ok": True, "id": vod_id, "revision": new}


def add_comment(view: VodView, body: dict[str, Any], request: web.Request, viewer: dict[str, str]) -> Any:
    vod_id = _number(request, "vod_id")
    text = _text(body, "body", "Your note", COMMENT_LIMIT, required=True, multiline=True)
    parent = body.get("parent")
    if parent is not None and (type(parent) is not int or not 0 < parent < 10**12):
        raise Refused(400, "invalid", "Reply to a comment on this VOD.")
    comment_id = view.store.add_comment(vod_id, viewer["user_id"], viewer["display_name"], text, _seconds(body), parent)
    return {"ok": True, "id": comment_id}


def change_comment(view: VodView, body: dict[str, Any], request: web.Request, viewer: dict[str, str]) -> Any:
    vod_id, comment_id = _number(request, "vod_id"), _number(request, "comment_id")
    comment = view.store.comment(comment_id)
    if comment is None or comment["vod_id"] != vod_id or comment["deleted"]:
        raise NotFound("That comment no longer exists")
    if body.get("delete") is True:
        if not view.can_delete_comment(comment):
            raise Refused(403, "forbidden", "Only the comment's author or a manager can delete it.")
        view.store.delete_comment(comment_id)
        return {"ok": True, "deleted": True}
    if not view.can_edit_comment(comment):
        raise Refused(403, "forbidden", "Only the comment's author can edit it.")
    view.store.edit_comment(comment_id, _text(body, "body", "Your note", COMMENT_LIMIT, required=True, multiline=True),
                            _seconds(body))
    return {"ok": True}


READS: dict[str, Callable[[VodView, web.Request], Any]] = {
    "/api/vods": index,
    "/api/vods/{vod_id}": vod_page,
}

WRITES: list[tuple[str, Callable[..., Any]]] = [
    ("/api/vods", create_vod),
    ("/api/vods/{vod_id}", update_vod),
    ("/api/vods/{vod_id}/comments", add_comment),
    ("/api/vods/{vod_id}/comments/{comment_id}", change_comment),
]


def add_routes(app: web.Application) -> None:
    for path, build in READS.items():
        app.router.add_get(path, read(build))
    for path, action in WRITES:
        app.router.add_post(path, write(action))

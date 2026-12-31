"""The Premier pages' API: reads built by website/premier_views.py, and the few writes members and managers make.

Every route needs a signed-in server member, as the rest of the API does. Writes also need:

- the same origin: a browser on another site can't post here (the ``Origin`` header, when sent, must be the site);
- the session's CSRF token in an ``X-CSRF-Token`` header. It is derived from the session cookie, which scripts can't
  read, and only handed out by ``/api/premier/context`` to the site's own pages;
- the right role: members may set their own availability, change their own agent pick and favourite strategies;
  managers (the server's administrators, as on Discord) may edit any lineup, strategies, notes and team settings
  and queue scouting lookups.

Page views read the site store and the shared state only: nothing here can make a HenrikDev request. A scouting
lookup is queued for the bot, which runs it during its next sync within its request budget.
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import logging
import re
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from aiohttp import web

from services.json_store import JsonStoreError
from services.playbook_service import PlaybookConflict, PlaybookService, validate_draft
from services.playbook_store import PlaybookDataError
from website.premier_state import STATUSES, Conflict, PremierState, edit_agents, read_agents
from website.premier_views import PremierView, calendar, lineup_revision, pick_storage_key, week_pick_key
from website.store import StoreUnavailable, open_reader
from website.views import NotFound

logger = logging.getLogger(__name__)

MAX_BODY = 32 * 1024
NAME = re.compile(r"^[^\x00-\x1f#]{1,32}$")
TAG = re.compile(r"^[^\x00-\x1f#]{1,8}$")
FINISH_CHOICES = ("Champions", "Final", "Semi-finals", "Quarter-finals", "Playoffs", "Regular season")


class Refused(Exception):
    def __init__(self, status: int, code: str, message: str, extra: dict[str, Any] | None = None):
        super().__init__(message)
        self.status, self.code, self.extra = status, code, extra or {}


def csrf_token(cookie: str | None, demo: bool = False) -> str:
    """The session's CSRF token: a hash of its cookie, so it changes with the session and can't be guessed."""
    if demo:
        return "demo"
    return hmac.new(b"premier-csrf", (cookie or "").encode(), hashlib.sha256).hexdigest()[:32]


# ---------- Plumbing ----------
def _settings(request: web.Request) -> Any:
    from website.server import SETTINGS
    return request.app[SETTINGS]


def _state(request: web.Request) -> PremierState:
    return PremierState(_settings(request).premier_state_file)


def _strategies(settings: Any, view: PremierView) -> list[dict[str, Any]]:
    try:
        items = PlaybookService(settings.playbook_file).list()
    except (PlaybookDataError, JsonStoreError, OSError) as exc:
        logger.warning("Playbooks unavailable for the website: %s", exc)
        return []
    shown = []
    for item in items:
        diagram = item.get("diagram") or {}
        shown.append({
            "id": item["id"], "name": item["name"], "map": item["map"], "side": item["side"],
            "objective": item.get("objective") or "", "steps": item.get("steps") or [], "utility": item.get("utility") or "",
            "links": [link for link in item.get("links") or [] if link.startswith("https://")],
            "assignments": [{**assignment, "agent_art": view.agent(assignment.get("agent")) if assignment.get("agent") else None}
                            for assignment in item.get("assignments") or []],
            "diagram": {"markers": diagram.get("markers") or [],
                        "image": f"/api/premier/strategy-image/{item['id']}" if diagram.get("image_asset") else None},
            "revision": item["revision"], "updated_at": item.get("updated_at"),
        })
    return shown


async def _viewer(request: web.Request) -> dict[str, str] | None:
    from website.server import _viewer as viewer
    return await viewer(request)


def _json(data: Any, status: int = 200) -> web.Response:
    response = web.json_response(data, status=status)
    response.enable_compression()
    return response


def _error(status: int, code: str, message: str, **extra: Any) -> web.Response:
    return _json({"error": code, "message": message, **extra}, status)


def _view(request: web.Request, reader: Any, viewer: dict[str, str]) -> PremierView:
    settings = _settings(request)
    view = PremierView(reader, state=_state(request), agents_file=settings.agents_file, guild_id=settings.guild_id,
                       viewer_id=viewer["user_id"])
    view.set_strategies(_strategies(settings, view))
    return view


def read(build: Callable[[PremierView, web.Request], Any]) -> Callable[[web.Request], Any]:
    async def handler(request: web.Request) -> web.StreamResponse:
        viewer = await _viewer(request)
        if viewer is None:
            return _error(401, "signed_out", "Sign in with Discord to see the squad.")
        path = _settings(request).site_db_file

        def work() -> Any:
            with open_reader(path) as reader:
                return build(_view(request, reader, viewer), request)

        try:
            result = await asyncio.get_running_loop().run_in_executor(None, work)
        except NotFound as exc:
            return _error(404, "not_found", str(exc))
        except StoreUnavailable as exc:
            logger.warning("Website data unavailable: %s", exc)
            return _error(503, "no_data", "The bot hasn't published any squad data yet.")
        return result if isinstance(result, web.StreamResponse) else _json(result)

    return handler


async def accept_change(request: web.Request) -> tuple[dict[str, str], dict[str, Any]]:
    """The signed-in viewer and the JSON object they sent, once the change passes the checks every save needs:
    a session, the site's own origin, the session's CSRF token and a small JSON object. Raises Refused otherwise."""
    settings = _settings(request)
    viewer = await _viewer(request)
    if viewer is None:
        raise Refused(401, "signed_out", "Your sign-in has ended. Sign in again to save.")
    origin = request.headers.get("Origin")
    if origin and origin.rstrip("/") != settings.public_url:
        raise Refused(403, "bad_origin", "Changes can only be made from the site itself.")
    from website.server import SESSION_COOKIE
    expected = csrf_token(request.cookies.get(SESSION_COOKIE), settings.demo)
    if not hmac.compare_digest(request.headers.get("X-CSRF-Token", "").encode(errors="replace"), expected.encode()):
        raise Refused(403, "bad_csrf", "This page is out of date. Reload it and try again.")
    if request.content_length and request.content_length > MAX_BODY:
        raise Refused(413, "too_large", "That's too much to save at once.")
    try:
        body = await request.json() if request.can_read_body else {}
        json.dumps(body, ensure_ascii=False).encode()  # half an emoji is valid JSON but can't be saved
    except (ValueError, LookupError, RecursionError) as exc:  # also an unknown charset, or nested too deeply
        raise Refused(400, "bad_json", "The request wasn't valid JSON.") from exc
    if not isinstance(body, dict):
        raise Refused(400, "bad_json", "The request must be a JSON object.")
    return viewer, body


def write(action: Callable[[PremierView, dict[str, Any], web.Request, dict[str, str]], Any]) -> Callable[[web.Request], Any]:
    async def handler(request: web.Request) -> web.StreamResponse:
        settings = _settings(request)
        try:
            viewer, body = await accept_change(request)
        except Refused as exc:
            return _error(exc.status, exc.code, str(exc), **exc.extra)

        def work() -> Any:
            with open_reader(settings.site_db_file) as reader:
                return action(_view(request, reader, viewer), body, request, viewer)

        try:
            return _json(await asyncio.get_running_loop().run_in_executor(None, work))
        except Refused as exc:
            return _error(exc.status, exc.code, str(exc), **exc.extra)
        except Conflict as exc:
            return _error(409, "conflict", str(exc))
        except PlaybookConflict as exc:
            return _error(409, "conflict", str(exc))
        except (PlaybookDataError, ValueError) as exc:
            return _error(400, "invalid", str(exc))
        except JsonStoreError as exc:
            logger.warning("Premier save failed: %s", exc)
            return _error(503, "busy", str(exc))
        except NotFound as exc:
            return _error(404, "not_found", str(exc))
        except StoreUnavailable:
            return _error(503, "no_data", "The bot hasn't published any squad data yet.")

    return handler


def _manager(view: PremierView) -> None:
    if not view.is_manager:
        raise Refused(403, "forbidden", "Only team managers (server administrators) can do that.")


def _text(body: dict[str, Any], key: str, limit: int) -> str:
    value = body.get(key, "")
    if not isinstance(value, str) or len(value) > limit:
        raise Refused(400, "invalid", f"{key.capitalize()} must be text of at most {limit} characters.")
    return value.strip()


# ---------- Reads ----------
def context(view: PremierView, request: web.Request) -> Any:
    from website.server import SESSION_COOKIE
    settings = _settings(request)
    return view.context(csrf_token(request.cookies.get(SESSION_COOKIE), settings.demo))


def ics(view: PremierView, request: web.Request) -> web.Response:
    text = calendar(view.weeks(), (view.team or {}).get("name") or "Premier", datetime.now(timezone.utc))
    return web.Response(text=text, content_type="text/calendar", charset="utf-8",
                        headers={"Content-Disposition": 'attachment; filename="premier-schedule.ics"'})


def strategy_image(view: PremierView, request: web.Request) -> web.StreamResponse:
    settings = _settings(request)
    service = PlaybookService(settings.playbook_file)
    item = service.get(request.match_info["strategy"])
    asset = ((item or {}).get("diagram") or {}).get("image_asset")
    if not asset:
        raise NotFound("No image for this strategy")
    try:
        path = Path(service.image_path(asset))
    except (PlaybookDataError, ValueError) as exc:
        raise NotFound("No image for this strategy") from exc
    if not path.is_file():
        raise NotFound("No image for this strategy")
    return web.FileResponse(path)


def stage_arg(request: web.Request) -> str | None:
    value = request.query.get("stage")
    return value if value and len(value) <= 64 else None


READS: dict[str, Callable[[PremierView, web.Request], Any]] = {
    "/api/premier/context": context,
    "/api/premier/dashboard": lambda view, request: view.dashboard(stage_arg(request)),
    "/api/premier/schedule": lambda view, request: view.schedule(),
    "/api/premier/calendar.ics": ics,
    "/api/premier/matchday": lambda view, request: view.matchday(),
    "/api/premier/maps": lambda view, request: view.maps(stage_arg(request)),
    "/api/premier/maps/{map}": lambda view, request: view.map_detail(request.match_info["map"][:40], stage_arg(request)),
    "/api/premier/roster": lambda view, request: view.roster(stage_arg(request)),
    "/api/premier/lineup": lambda view, request: view.lineup(request.query.get("week")),
    "/api/premier/players/{member}": lambda view, request: view.player(request.match_info["member"][:40],
                                                                        stage_arg(request)),
    "/api/premier/playbook": lambda view, request: view.playbook(),
    "/api/premier/strategy-image/{strategy}": strategy_image,
    "/api/premier/scout": lambda view, request: view.scout((request.query.get("team") or "")[:48] or None),
    "/api/premier/matches/{match_id}": lambda view, request: view.match(request.match_info["match_id"][:64].lower()),
    "/api/premier/history": lambda view, request: view.history(),
}


# ---------- Writes ----------
def _picks(data: dict[str, Any], week: dict[str, Any], view: PremierView) -> tuple[dict[str, str], dict[str, str]]:
    """A week's saved picks, and the ones the lineup page shows (members of the site), as the view reads them."""
    stored = {str(uid): str(agent) for uid, agent in (data.get(pick_storage_key(data, week, view.guild_id)) or {}).items()}
    return stored, {uid: agent for uid, agent in stored.items() if uid in view.slug_of}


def set_availability(view: PremierView, body: dict[str, Any], request: web.Request, viewer: dict[str, str]) -> Any:
    member = view.viewer_member
    if not member or member not in view.roster_slugs():
        raise Refused(403, "forbidden", "Only players on the Premier roster can set availability.")
    window, status = body.get("window"), body.get("status")
    known = {item["start"] for week in view.weeks() for item in week["windows"]}
    if not isinstance(window, str) or window not in known:
        raise Refused(400, "invalid", "That queue window isn't on the schedule.")
    if status is not None and status not in STATUSES:
        raise Refused(400, "invalid", "Choose available, maybe or unavailable.")
    _state(request).set_availability(str(window), viewer["user_id"], status)
    return {"ok": True, "window": window, "status": status}


def save_lineup(view: PremierView, body: dict[str, Any], request: web.Request, viewer: dict[str, str]) -> Any:
    settings = _settings(request)
    state = _state(request)
    week = next((item for item in view.weeks() if not item["playoffs"] and item["start"] == body.get("week")), None)
    if week is None:
        raise Refused(400, "invalid", "That week isn't on the schedule.")
    roster = set(view.roster_slugs())
    agents = {str(agent["name"]).casefold(): str(agent["name"]) for agent in view.agent_list()}
    starters = body.get("starters")
    if not isinstance(starters, list) or len(starters) > 5:
        raise Refused(400, "invalid", "A lineup has at most five starters.")
    picks: dict[str, str] = {}
    order: list[str] = []
    for entry in starters:
        member = entry.get("member") if isinstance(entry, dict) else None
        agent = agents.get(str((entry or {}).get("agent") or "").casefold()) if isinstance(entry, dict) else None
        if not isinstance(member, str) or member not in roster:
            raise Refused(400, "invalid", "Every starter must be on the Premier roster.")
        if not agent:
            raise Refused(400, "invalid", "Pick a valid agent for every starter.")
        discord_id = view.ids[member]
        if discord_id in picks:
            raise Refused(400, "duplicate_player", "A player can only start once.")
        if agent in picks.values():
            raise Refused(400, "duplicate_agent", f"{agent} is picked twice.")
        picks[discord_id] = agent
        order.append(discord_id)
    bench_in = body.get("bench") or []
    if not isinstance(bench_in, list):
        raise Refused(400, "invalid", "The bench must be a list of players.")
    bench = [view.ids[member] for member in bench_in
             if isinstance(member, str) and member in roster and view.ids[member] not in picks]
    sync = body.get("sync_discord", True) is not False
    key = week_pick_key(week, view.guild_id)

    def check(current: dict[str, str], layout: dict[str, Any]) -> None:
        if lineup_revision(current, layout) != body.get("revision"):
            raise Refused(409, "conflict", "Someone changed this lineup since you opened it. Your changes weren't saved.",
                          {"current": {"starters": [{"member": view.slug_of.get(uid), "agent": agent}
                                                    for uid, agent in current.items() if uid in view.slug_of]}})
        if not view.is_manager:
            me = viewer["user_id"]
            others_before = {uid: agent for uid, agent in current.items() if uid != me}
            others_after = {uid: agent for uid, agent in picks.items() if uid != me}
            if others_before != others_after or not sync:
                raise Refused(403, "forbidden", "You can only change your own agent. Ask a manager to edit the lineup.")

    if sync:
        with edit_agents(settings.agents_file) as data:
            stored, current = _picks(data, week, view)
            layout = state.layout(key)
            check(current, layout)
            # Picks by people the site doesn't know (not linked to a member) are kept as the bot saved them.
            data[key] = {**{uid: agent for uid, agent in stored.items() if uid not in view.slug_of}, **picks}
            new_layout: dict[str, Any] = {"order": order, "bench": bench, "draft": None, "sync_discord": True}
            if not view.is_manager:  # a member's own pick leaves the manager's order and bench as they were
                new_layout = {**{k: layout.get(k) for k in ("order", "bench")}, "draft": layout.get("draft"),
                              "sync_discord": layout.get("sync_discord", True)}
                if viewer["user_id"] in picks and viewer["user_id"] not in (new_layout["order"] or []):
                    new_layout["order"] = [*(new_layout["order"] or []), viewer["user_id"]]
            state.save_layout(key, new_layout, layout["revision"], viewer["user_id"])
    else:
        _stored, current = _picks(read_agents(settings.agents_file), week, view)
        layout = state.layout(key)
        check(current, layout)
        state.save_layout(key, {"order": layout.get("order") or [], "bench": bench, "sync_discord": False,
                                "draft": {"picks": [[uid, picks[uid]] for uid in order]}}, layout["revision"],
                          viewer["user_id"])
    return {"ok": True, "synced": sync}


def favourite(view: PremierView, body: dict[str, Any], request: web.Request, viewer: dict[str, str]) -> Any:
    strategy = body.get("strategy")
    if not isinstance(strategy, str) or strategy not in {item["id"] for item in view.strategies()}:
        raise Refused(404, "not_found", "That strategy no longer exists.")
    _state(request).set_favourite(viewer["user_id"], strategy, bool(body.get("on")))
    return {"ok": True}


def _draft(view: PremierView, body: dict[str, Any], current: dict[str, Any] | None = None) -> dict[str, Any]:
    draft = body.get("draft")
    if not isinstance(draft, dict):
        raise Refused(400, "invalid", "Send the strategy as an object.")
    known_maps = {str(art.get("name")).casefold(): str(art.get("name")) for art in view.maps_by_name.values()}
    known_maps.update({week["map"].casefold(): week["map"] for week in view.weeks() if not week["playoffs"]})
    map_name = known_maps.get(str(draft.get("map") or "").casefold())
    if not map_name:
        raise Refused(400, "invalid", "Choose one of the maps.")
    diagram = draft.get("diagram") if isinstance(draft.get("diagram"), dict) else None
    old = (current or {}).get("diagram") or {}
    if diagram is not None or old:
        diagram = {"markers": (diagram or {}).get("markers", old.get("markers") or []),
                   "image_url": old.get("image_url") or "", "image_asset": old.get("image_asset") or ""}
    return {"name": draft.get("name", ""), "map": map_name, "side": draft.get("side"),
            "objective": draft.get("objective", ""), "steps": draft.get("steps", []),
            "assignments": draft.get("assignments", []), "utility": draft.get("utility", ""),
            "links": draft.get("links", []), "diagram": diagram}


def create_strategy(view: PremierView, body: dict[str, Any], request: web.Request, viewer: dict[str, str]) -> Any:
    _manager(view)
    draft = _draft(view, body)
    validate_draft(draft)
    created = PlaybookService(_settings(request).playbook_file).create(draft)
    return {"ok": True, "id": created["id"]}


def update_strategy(view: PremierView, body: dict[str, Any], request: web.Request, viewer: dict[str, str]) -> Any:
    _manager(view)
    service = PlaybookService(_settings(request).playbook_file)
    strategy_id = request.match_info["strategy"]
    current = service.get(strategy_id)
    if current is None:
        raise Refused(404, "not_found", "That strategy no longer exists.")
    revision = body.get("revision")
    if not isinstance(revision, int):
        raise Refused(400, "invalid", "Missing the strategy's revision.")
    if body.get("delete"):
        service.delete(strategy_id, revision)
        return {"ok": True, "deleted": True}
    updated = service.update(strategy_id, revision, _draft(view, body, current))
    return {"ok": True, "id": updated["id"], "revision": updated["revision"]}


def request_scout(view: PremierView, body: dict[str, Any], request: web.Request, viewer: dict[str, str]) -> Any:
    _manager(view)
    name, tag = _text(body, "name", 32), _text(body, "tag", 8)
    if not NAME.match(name) or not TAG.match(tag):
        raise Refused(400, "invalid", "Enter the team's name and tag, like Atlas and ATL.")
    queued = _state(request).request_scout(name, tag, viewer["user_id"])
    return {"ok": True, **queued}


def save_match_notes(view: PremierView, body: dict[str, Any], request: web.Request, viewer: dict[str, str]) -> Any:
    _manager(view)
    match_id = request.match_info["match_id"].lower()
    if not any(doc["match_id"] == match_id for doc in view.docs):
        raise Refused(404, "not_found", "No such Premier match.")
    vod = _text(body, "vod", 300)
    if vod and not vod.startswith("https://"):
        raise Refused(400, "invalid", "VOD links must start with https://")
    revision = body.get("revision")
    if not isinstance(revision, int):
        raise Refused(400, "invalid", "Missing the notes' revision.")
    new = _state(request).save_note(f"match:{match_id}", {"text": _text(body, "text", 4000), "vod": vod}, revision,
                                    viewer["user_id"])
    return {"ok": True, "revision": new}


def save_map_notes(view: PremierView, body: dict[str, Any], request: web.Request, viewer: dict[str, str]) -> Any:
    _manager(view)
    revision = body.get("revision")
    if not isinstance(revision, int):
        raise Refused(400, "invalid", "Missing the notes' revision.")
    name = request.match_info["map"].casefold()[:40]
    new = _state(request).save_note(f"map:{name}", {"text": _text(body, "text", 2000)}, revision, viewer["user_id"])
    return {"ok": True, "revision": new}


def save_config(view: PremierView, body: dict[str, Any], request: web.Request, viewer: dict[str, str]) -> Any:
    _manager(view)
    state = _state(request)
    if "captain" in body:
        member = body["captain"]
        if member is not None and member not in view.roster_slugs():
            raise Refused(400, "invalid", "The captain must be on the Premier roster.")
        state.set_config("captain", view.ids[member] if member else None, viewer["user_id"])
    if "placement" in body:
        placement = body["placement"]
        stage_id = placement.get("stage") if isinstance(placement, dict) else None
        if not isinstance(stage_id, str) or stage_id not in {stage["id"] for stage in view.stages}:
            raise Refused(400, "invalid", "Choose a stage.")
        finish = placement.get("finish")
        if finish is not None and finish not in FINISH_CHOICES:
            raise Refused(400, "invalid", "Choose one of the listed finishes.")
        placements = dict(view.config.get("placements") or {})
        if finish:
            placements[stage_id] = finish
        else:
            placements.pop(stage_id, None)
        state.set_config("placements", placements, viewer["user_id"])
    return {"ok": True}


WRITES: list[tuple[str, str, Callable[..., Any]]] = [
    ("POST", "/api/premier/availability", set_availability),
    ("POST", "/api/premier/lineup", save_lineup),
    ("POST", "/api/premier/favourites", favourite),
    ("POST", "/api/premier/strategies", create_strategy),
    ("POST", "/api/premier/strategies/{strategy}", update_strategy),
    ("POST", "/api/premier/scout", request_scout),
    ("POST", "/api/premier/matches/{match_id}/notes", save_match_notes),
    ("POST", "/api/premier/maps/{map}/notes", save_map_notes),
    ("POST", "/api/premier/config", save_config),
]


def add_routes(app: web.Application) -> None:
    for path, build in READS.items():
        app.router.add_get(path, read(build))
    for method, path, action in WRITES:
        app.router.add_route(method, path, write(action))

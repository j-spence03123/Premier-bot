"""The gambling page's API: the page itself, placing a bet and playing blackjack.

Every route needs a signed-in server member, and changes pass the same checks as the Premier section's (the site's
origin, the session's CSRF token, a small JSON object): see website/premier_api.py. Odds, cards and credits are all
decided here on the server; the browser only says what it wants to do.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from typing import Any

from aiohttp import web

from website.gambling_state import GAMBLING_DB_NAME, GamblingStore, NotEnoughCredits
from website.gambling_views import GamblingView
from website.premier_api import Refused, _error, _json, _settings, _viewer, accept_change
from website.premier_state import Conflict
from website.store import StoreUnavailable, open_reader
from website.vod_api import _csrf

logger = logging.getLogger(__name__)

ACTIONS = ("hit", "stand", "double")


async def _respond(request: web.Request, viewer: dict[str, str], build: Callable[[GamblingView], Any]) -> web.Response:
    """Settle whatever the latest sync brought in, then answer from that."""
    settings = _settings(request)

    def work() -> Any:
        with open_reader(settings.site_db_file) as reader:
            view = GamblingView(reader, GamblingStore(settings.data_dir / GAMBLING_DB_NAME),
                                viewer_id=viewer["user_id"], viewer_name=viewer["display_name"])
            view.settle()
            return build(view)

    try:
        return _json(await asyncio.get_running_loop().run_in_executor(None, work))
    except Refused as exc:
        return _error(exc.status, exc.code, str(exc), **exc.extra)
    except NotEnoughCredits as exc:
        return _error(400, "not_enough", str(exc))
    except Conflict as exc:
        return _error(409, "conflict", str(exc))
    except LookupError as exc:
        return _error(404, "not_found", str(exc))
    except StoreUnavailable as exc:
        logger.warning("Website data unavailable: %s", exc)
        return _error(503, "no_data", "The bot hasn't published any squad data yet.")


async def page(request: web.Request) -> web.StreamResponse:
    viewer = await _viewer(request)
    if viewer is None:
        return _error(401, "signed_out", "Sign in with Discord to see the squad.")
    return await _respond(request, viewer, lambda view: view.page(_csrf(request)))


def write(action: Callable[[GamblingView, dict[str, Any], web.Request], Any]) -> Callable[[web.Request], Any]:
    async def handler(request: web.Request) -> web.StreamResponse:
        try:
            viewer, body = await accept_change(request)
        except Refused as exc:
            return _error(exc.status, exc.code, str(exc), **exc.extra)
        return await _respond(request, viewer, lambda view: action(view, body, request))

    return handler


def _stake(body: dict[str, Any]) -> int:
    stake = body.get("stake")
    if type(stake) is not int or not 1 <= stake <= 10**12:
        raise Refused(400, "invalid", "Stake a whole number of credits, at least 1.")
    return stake


def place_bet(view: GamblingView, body: dict[str, Any], request: web.Request) -> Any:
    stake = _stake(body)
    member, key = body.get("player"), body.get("market")
    if not isinstance(member, str) or member not in view.ids:
        raise Refused(400, "invalid", "Choose a squad member to bet on.")
    market = next((offer for offer in view.offers(member)[0] if offer["key"] == key), None)
    if market is None:
        raise Refused(400, "invalid", "That bet isn't on offer.")
    if market["against"] and member == view.viewer_member:
        raise Refused(403, "forbidden", "You can't bet against yourself.")
    if body.get("odds") != market["odds"] or body.get("line") != market["line"]:
        raise Refused(409, "odds_changed", "The odds have just changed. Check the new ones and bet again.")
    player_id = view.ids[member]
    bet_id = view.store.place_bet(view.viewer_id, view.name(view.viewer_id, view.viewer_name), {
        "player_id": player_id, "player_name": view.name(player_id, "Member"), "market": key, "line": market["line"],
        "odds": market["odds"]}, stake)
    return {"ok": True, "id": bet_id, "credits": view.credits()}


def deal(view: GamblingView, body: dict[str, Any], request: web.Request) -> Any:
    hand = view.store.deal(view.viewer_id, view.name(view.viewer_id, view.viewer_name), _stake(body))
    return {"hand": view.hand(hand), "credits": view.credits()}


def play(view: GamblingView, body: dict[str, Any], request: web.Request) -> Any:
    hand_id, action, cards = request.match_info["hand_id"], body.get("action"), body.get("cards")
    if not hand_id.isascii() or not hand_id.isdigit() or len(hand_id) > 12:
        raise LookupError("That hand doesn't exist.")
    if action not in ACTIONS or type(cards) is not int:
        raise Refused(400, "invalid", "Hit, stand or double.")
    hand = view.store.play(view.viewer_id, int(hand_id), action, cards)
    return {"hand": view.hand(hand), "credits": view.credits()}


def add_routes(app: web.Application) -> None:
    app.router.add_get("/api/gambling", page)
    app.router.add_post("/api/gambling/bets", write(place_bet))
    app.router.add_post("/api/gambling/blackjack", write(deal))
    app.router.add_post("/api/gambling/blackjack/{hand_id}", write(play))

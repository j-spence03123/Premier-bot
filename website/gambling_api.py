"""The gambling page's API: the page itself, placing bets and accas, cashing out and playing blackjack.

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

from website import gambling_odds
from website.gambling_state import GAMBLING_DB_NAME, GamblingStore, NotEnoughCredits
from website.gambling_views import GamblingView
from website.premier_api import Refused, _error, _json, _settings, _viewer, accept_change
from website.premier_state import Conflict
from website.store import StoreUnavailable, open_reader
from website.vod_api import _csrf

logger = logging.getLogger(__name__)

ACTIONS = ("hit", "stand", "double")
ODDS_CHANGED = "The odds have just changed. Check the new ones and bet again."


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


def _number(text: str, missing: str) -> int:
    if not text.isascii() or not text.isdigit() or len(text) > 12:
        raise LookupError(missing)
    return int(text)


def _pick(view: GamblingView, body: dict[str, Any]) -> dict[str, Any]:
    """The bet the browser asked for, at the odds it showed, as the store takes it."""
    member, key = body.get("player"), body.get("market")
    if not isinstance(member, str) or member not in view.ids:
        raise Refused(400, "invalid", "Choose a squad member to bet on.")
    market = next((offer for offer in view.offers(member)[0] if offer["key"] == key), None)
    if market is None:
        raise Refused(400, "invalid", "That bet isn't on offer.")
    if market["against"] and member == view.viewer_member:
        raise Refused(403, "forbidden", "You can't bet against yourself.")
    line = body.get("line")
    if "lines" in market:  # a kills bet can be at any line it has odds for
        market = next((item for item in market["lines"] if item["line"] == line), None)
        if market is None:
            raise Refused(400, "invalid", "There are no odds for that many kills.")
    if body.get("odds") != market["odds"] or line != market["line"]:
        raise Refused(409, "odds_changed", ODDS_CHANGED)
    player_id = view.ids[member]
    return {"player_id": player_id, "player_name": view.name(player_id, "Member"), "market": key, "line": market["line"],
            "odds": market["odds"]}


def place_bet(view: GamblingView, body: dict[str, Any], request: web.Request) -> Any:
    stake = _stake(body)
    bet_id = view.store.place_bet(view.viewer_id, view.name(view.viewer_id, view.viewer_name), _pick(view, body), stake)
    return {"ok": True, "id": bet_id, "credits": view.credits()}


def _picks(view: GamblingView, body: dict[str, Any]) -> list[dict[str, Any]]:
    """The picks of an acca, each with its status as if just placed and the odds of everything on the same player."""
    asked = body.get("picks")
    if not isinstance(asked, list) or not gambling_odds.MIN_PICKS <= len(asked) <= gambling_odds.MAX_PICKS \
            or not all(isinstance(item, dict) for item in asked):
        raise Refused(400, "invalid", f"Pick {gambling_odds.MIN_PICKS} to {gambling_odds.MAX_PICKS} bets.")
    players: dict[str, list[dict[str, Any]]] = {}
    picks = [_pick(view, item) for item in asked]
    for pick in picks:
        same = players.setdefault(pick["player_id"], [])
        if any(gambling_odds.rivals(pick["market"], other["market"]) for other in same):
            raise Refused(400, "invalid", "Two of those picks can't both land in the same game.")
        same.append(pick)
    for player_id, same in players.items():
        odds = gambling_odds.together_odds(view.recent(player_id)[0], [(pick["market"], pick["line"]) for pick in same])
        for pick in same:
            pick.update(group_odds=odds, status="open", match_id=None, accounts=view.puuids[player_id])
    return picks


def quote(view: GamblingView, body: dict[str, Any], request: web.Request) -> Any:
    """What some picks pay as an acca. Changes nothing."""
    picks = _picks(view, body)
    odds, shared = gambling_odds.acca_odds(picks), gambling_odds.same_game_odds(picks)
    tied = {pick["player_name"]: None for pick in picks if pick["group_odds"] < gambling_odds.multiplied(
        other["odds"] for other in picks if other["player_id"] == pick["player_id"])}
    return {"name": gambling_odds.acca_name(len(picks)), "odds": odds, "tied": list(tied),
            "same_game_odds": shared if shared < odds else None}


def place_acca(view: GamblingView, body: dict[str, Any], request: web.Request) -> Any:
    stake, picks = _stake(body), _picks(view, body)
    odds = gambling_odds.acca_odds(picks)
    if body.get("odds") != odds:
        raise Refused(409, "odds_changed", ODDS_CHANGED)
    acca_id = view.store.place_acca(view.viewer_id, view.name(view.viewer_id, view.viewer_name), picks, odds, stake)
    return {"ok": True, "id": acca_id, "credits": view.credits()}


def cash_out(view: GamblingView, body: dict[str, Any], request: web.Request) -> Any:
    acca_id = _number(request.match_info["acca_id"], "That bet doesn't exist.")
    acca = next((acca for acca in view.store.user_accas(view.viewer_id, 0) if acca["id"] == acca_id), None)
    if acca is None:
        raise LookupError("That bet doesn't exist, or it's already finished.")
    value, reason = view.cash_out(acca)
    if value is None:
        raise Conflict(str(reason))
    if body.get("value") != value:
        raise Refused(409, "value_changed", "The cash out has just changed. Check the new one and try again.")
    view.store.cash_out(view.viewer_id, acca_id, value, sum(pick["status"] != "open" for pick in acca["picks"]))
    return {"ok": True, "value": value}


def deal(view: GamblingView, body: dict[str, Any], request: web.Request) -> Any:
    hand = view.store.deal(view.viewer_id, view.name(view.viewer_id, view.viewer_name), _stake(body))
    return {"hand": view.hand(hand), "credits": view.credits()}


def play(view: GamblingView, body: dict[str, Any], request: web.Request) -> Any:
    hand_id = _number(request.match_info["hand_id"], "That hand doesn't exist.")
    action, cards = body.get("action"), body.get("cards")
    if action not in ACTIONS or type(cards) is not int:
        raise Refused(400, "invalid", "Hit, stand or double.")
    hand = view.store.play(view.viewer_id, hand_id, action, cards)
    return {"hand": view.hand(hand), "credits": view.credits()}


def add_routes(app: web.Application) -> None:
    app.router.add_get("/api/gambling", page)
    app.router.add_post("/api/gambling/bets", write(place_bet))
    app.router.add_post("/api/gambling/accas", write(place_acca))
    app.router.add_post("/api/gambling/accas/quote", write(quote))
    app.router.add_post("/api/gambling/accas/{acca_id}/cashout", write(cash_out))
    app.router.add_post("/api/gambling/blackjack", write(deal))
    app.router.add_post("/api/gambling/blackjack/{hand_id}", write(play))

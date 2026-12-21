"""What members can bet on, the odds of each bet and how a match settles it. Pure functions: no I/O.

The website and the bot's match feed both settle bets with :func:`grade`, so they always agree on a result.

Odds are decimal and kept as whole hundredths (185 pays 1.85 times the stake, the stake included).
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from statistics import median
from typing import Any

SAMPLE_GAMES = 20       # recent games the odds are worked out from
MIN_GAMES = 5           # fewer than this and there are no odds yet
DECAY = 0.95            # each game back counts this much less than the one after it
PRIOR_WEIGHT = 6.0      # how many games' worth of the usual rate a short record is blended with
RETURN_RATE = 0.95      # the house keeps 5% on average
MIN_ODDS, MAX_ODDS = 105, 2000


@dataclass(frozen=True)
class Facts:
    """One player's match, as far as bets go. ``tags`` is None while the match has no usable scoreboard."""
    won: bool | None
    kills: int
    deaths: int
    tags: frozenset[str] | None


@dataclass(frozen=True)
class Market:
    label: str                                        # on the website: "MVP"
    phrase: str                                       # after a player's name: "to get MVP"
    prior: float                                      # how often it usually happens
    hit: Callable[[Facts, float], bool | None]        # None: this match can't settle it, so the stake goes back
    needs_tags: bool = False
    against: bool = False                             # a bet against the player, which they can't place themselves


def _tag(*names: str) -> Callable[[Facts, float], bool | None]:
    return lambda facts, line: None if facts.tags is None else any(name in facts.tags for name in names)


MARKETS: dict[str, Market] = {
    "win": Market("Win", "to win", 0.5, lambda facts, line: facts.won),
    "loss": Market("Lose", "to lose", 0.5, lambda facts, line: None if facts.won is None else not facts.won, against=True),
    "mvp": Market("Team MVP", "to get MVP", 0.2, _tag("MVP"), needs_tags=True),
    "lvp": Market("Team LVP", "to get LVP", 0.2, _tag("LVP"), needs_tags=True, against=True),
    "ace": Market("Get an ace", "to get an ace", 0.04, _tag("ACE"), needs_tags=True),
    "quad": Market("Get a 4K", "to get a 4K", 0.15, _tag("4K"), needs_tags=True),
    "clutch": Market("Win a clutch", "to win a clutch", 0.25, _tag("CLUTCH"), needs_tags=True),
    "victim": Market("VICTIM or GIGA VICTIM", "to be a VICTIM", 0.1, _tag("VICTIM", "GIGA VICTIM"), needs_tags=True,
                     against=True),
    "positive": Market("More kills than deaths", "to go positive", 0.45, lambda facts, line: facts.kills > facts.deaths),
    "kills_over": Market("Over {line} kills", "to get over {line} kills", 0.5, lambda facts, line: facts.kills > line),
    "kills_under": Market("Under {line} kills", "to get under {line} kills", 0.5, lambda facts, line: facts.kills < line,
                          against=True),
}
LINE_MARKETS = ("kills_over", "kills_under")


def label(market: str, line: float | None) -> str:
    return MARKETS[market].label.format(line=line)


def phrase(market: str, line: float | None) -> str:
    return MARKETS[market].phrase.format(line=line)


def match_tags(document: dict[str, Any] | None, puuid: str) -> frozenset[str] | None:
    """A player's play tags without their counts ("4K x2" is "4K"), from a stored scoreboard. None when there is no
    scoreboard with them on it, or its tags couldn't be worked out: then nobody on the team is MVP."""
    for team in (document or {}).get("teams") or []:
        tags = {player.get("puuid"): frozenset(str(tag).split(" x", 1)[0] for tag in player.get("tags") or [])
                for player in team.get("players") or []}
        if puuid in tags:
            return tags[puuid] if any("MVP" in found for found in tags.values()) else None
    return None


def match_facts(row: dict[str, Any], document: dict[str, Any] | None, puuid: str) -> Facts:
    return Facts(won=row.get("won"), kills=row.get("k") or 0, deaths=row.get("d") or 0,
                 tags=match_tags(document, puuid))


def grade(market: str, line: float | None, facts: Facts) -> str:
    """"won", "lost" or "void" (a draw, or no way to tell: the stake is returned)."""
    hit = MARKETS[market].hit(facts, line or 0)
    return "void" if hit is None else "won" if hit else "lost"


def chance(hits: Sequence[bool], prior: float) -> float:
    """How likely the next game is a hit, from ``hits`` (newest first): recent games count for more, and a short
    record is pulled towards the usual rate."""
    weights = [DECAY ** index for index in range(len(hits))]
    scored = sum(weight for weight, hit in zip(weights, hits) if hit)
    return (scored + PRIOR_WEIGHT * prior) / (sum(weights) + PRIOR_WEIGHT)


def price(probability: float) -> int:
    return max(MIN_ODDS, min(MAX_ODDS, int(100 * RETURN_RATE / probability)))


def kills_line(games: Sequence[Facts]) -> float:
    """The half-kill line their recent games fall evenly around, so a kills bet always wins or loses."""
    return int(median(game.kills for game in games)) + 0.5


def offers(games: Sequence[Facts]) -> list[dict[str, Any]]:
    """Every market with odds for a player's next game, from their recent games (newest first)."""
    games = games[:SAMPLE_GAMES]
    if len(games) < MIN_GAMES:
        return []
    middle = kills_line(games)
    found = []
    for key, market in MARKETS.items():
        line = middle if key in LINE_MARKETS else None
        hits = [hit for hit in (market.hit(game, line or 0) for game in games) if hit is not None]
        if len(hits) < MIN_GAMES:
            continue
        found.append({"key": key, "label": label(key, line), "line": line, "odds": price(chance(hits, market.prior)),
                      "hits": sum(hits), "sample": len(hits), "against": market.against})
    return found

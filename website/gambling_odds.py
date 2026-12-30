"""What members can bet on, the odds of each bet and how a match settles it. Pure functions: no I/O.

The website and the bot's match feed both settle bets with :func:`grade`, so they always agree on a result.

Odds are decimal and kept as whole hundredths (185 pays 1.85 times the stake, the stake included).

An acca is one bet on several picks, which all have to land. Picks on different players multiply, as in any acca. Picks on
the same player's game are tied together (someone who goes positive usually gets kills), so they're priced on how often
they've landed together. :func:`acca_odds` then works out what an acca pays from how its picks turned out.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from fractions import Fraction
from math import prod, sqrt
from statistics import NormalDist, median
from typing import Any

SAMPLE_GAMES = 20       # recent games the odds are worked out from
MIN_GAMES = 5           # fewer than this and there are no odds yet
DECAY = 0.95            # each game back counts this much less than the one after it
PRIOR_WEIGHT = 6.0      # how many games' worth of the usual rate a short record is blended with
RETURN_RATE = 0.95      # the house keeps 5% on average
MIN_ODDS, MAX_ODDS = 105, 2000
MIN_PICKS, MAX_PICKS = 2, 8   # in an acca
MAX_ACCA_ODDS = 50000
USUAL_KILLS, USUAL_SPREAD = 15.0, 0.38  # a typical game, and how far kills stray from a player's average, as a share of it
SAME_GAME_RATE = Fraction(7, 10)  # what's left of the odds for each further player in one game, as they go together
CASH_OUT_RATE = Fraction(9, 10)  # a cash out pays this much of what the acca is worth at the moment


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
MAX_KILLS_LINE = 60
RESULT_MARKETS = ("win", "loss")
# Only one of each can land in the same game, so they can't be in the same acca.
RIVALS = (frozenset(RESULT_MARKETS), frozenset(LINE_MARKETS), frozenset(("mvp", "lvp")))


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


def under_chance(games: Sequence[Facts], line: float) -> float:
    """How likely fewer kills than ``line`` are, going by the average and spread of their recent games' kills."""
    weights = [DECAY ** index for index in range(len(games))]
    average = (sum(weight * game.kills for weight, game in zip(weights, games)) + 2 * USUAL_KILLS) / (sum(weights) + 2)
    spread = (sum(weight * (game.kills - average) ** 2 for weight, game in zip(weights, games))
              + PRIOR_WEIGHT * (USUAL_SPREAD * average) ** 2) / (sum(weights) + PRIOR_WEIGHT)
    return NormalDist(average, sqrt(spread)).cdf(line)


def market_chance(games: Sequence[Facts], key: str, line: float | None) -> float:
    """How likely a bet is to land in their next game.

    A bettor picks their own kill line, so one that's priced too long would be found. It takes the likelier of how often
    they've landed it and what their usual spread of kills says: a few games without 25 kills don't make 25 unheard of.
    """
    hits = [hit for hit in (MARKETS[key].hit(game, line or 0) for game in games) if hit is not None]
    if key not in LINE_MARKETS:
        return chance(hits, MARKETS[key].prior)
    under = under_chance(games, line or 0)
    usual = under if key == "kills_under" else 1 - under
    return max(usual, chance(hits, usual), 0.0001)  # never nothing: it's divided by


def kills_lines(games: Sequence[Facts], key: str) -> list[dict[str, Any]]:
    """Every line a kills bet can be placed at, lowest first: the ones whose odds are within the limits by themselves."""
    found = []
    for kills in range(MAX_KILLS_LINE + 1):
        line = kills + 0.5
        likely = market_chance(games, key, line)
        if MIN_ODDS <= 100 * RETURN_RATE / likely <= MAX_ODDS:
            found.append({"line": line, "odds": price(likely), "hits": sum(bool(MARKETS[key].hit(game, line)) for game in games)})
    return found


def offers(games: Sequence[Facts]) -> list[dict[str, Any]]:
    """Every market with odds for a player's next game, from their recent games (newest first). A kills bet has all its
    ``lines``, and is shown at the one nearest their usual."""
    games = games[:SAMPLE_GAMES]
    if len(games) < MIN_GAMES:
        return []
    middle = kills_line(games)
    found = []
    for key, market in MARKETS.items():
        if key in LINE_MARKETS:
            if lines := kills_lines(games, key):
                usual = min(lines, key=lambda item: abs(item["line"] - middle))
                found.append({"key": key, "label": label(key, usual["line"]), **usual, "sample": len(games),
                              "against": market.against, "lines": lines})
            continue
        hits = [hit for hit in (market.hit(game, 0) for game in games) if hit is not None]
        if len(hits) < MIN_GAMES:
            continue
        found.append({"key": key, "label": label(key, None), "line": None, "odds": price(chance(hits, market.prior)),
                      "hits": sum(hits), "sample": len(hits), "against": market.against})
    return found


# ---------- Accas ----------
def rivals(first: str, second: str) -> bool:
    """Whether two bets on the same player can't both land."""
    return first == second or frozenset((first, second)) in RIVALS


def multiplied(odds: Iterable[int]) -> int:
    return int(100 * prod(Fraction(each, 100) for each in odds))


def together_odds(games: Sequence[Facts], picks: Sequence[tuple[str, float | None]]) -> int:
    """The odds of all these picks (market, line) landing in one player's next game, from their recent games.

    Never longer than multiplying the picks' own odds, and never shorter than the longest of them.
    """
    games = games[:SAMPLE_GAMES]
    hits = [[MARKETS[key].hit(game, line or 0) for game in games] for key, line in picks]
    chances = [market_chance(games, key, line) for key, line in picks]
    singles = [price(each) for each in chances]
    if len(picks) == 1:
        return singles[0]
    # Somewhere between having nothing to do with each other and one always bringing the rest. At least halfway, as a few
    # games without them landing together says little about how often they will.
    apart, closest = prod(chances), min(chances)
    middle = (apart + closest) / 2
    both = max(middle, chance([all(row) for row in zip(*hits) if None not in row], middle))
    tied = apart / min(closest, both)
    return max(*singles, int(multiplied(singles) * Fraction(tied)))


def shared_odds(players: Sequence[tuple[Fraction, Fraction]]) -> Fraction:
    """The odds of several players' picks landing in one game, from each one's (odds, the part of them that's for the
    game's result).

    The result is the same for all of them, so it counts once, at the longest of their odds. How they play goes with it
    too, so it pays less for each player after the first who adds anything, but never less than the longest of them alone.
    """
    besides = [odds / result for odds, result in players]
    longest = max(zip((result for _, result in players), besides))
    adding = 1 + sum(each > 1 for each in besides) - (longest[1] > 1)
    return max(max(odds for odds, _ in players), longest[0] * prod(besides) * SAME_GAME_RATE ** (adding - 1))


def acca_odds(picks: Sequence[dict[str, Any]]) -> int:
    """What an acca pays with its picks as they stand; the ones still open count as landing, in games of their own.

    Each pick has its own ``odds`` and ``group_odds``, the odds of everything picked on the same player. A void pick
    is taken out and the rest stand. Players who turn out to be in the same game are priced by ``shared_odds``.
    """
    players: dict[str, list[dict[str, Any]]] = {}
    for pick in picks:
        players.setdefault(pick["player_id"], []).append(pick)
    games: dict[tuple[str, str], list[tuple[Fraction, Fraction]]] = {}
    for player, group in players.items():
        standing = [pick for pick in group if pick["status"] != "void"]
        if not standing:
            continue
        void = prod(Fraction(pick["odds"], 100) for pick in group if pick["status"] == "void")
        odds = max(Fraction(max(pick["odds"] for pick in standing), 100), Fraction(group[0]["group_odds"], 100) / void)
        result = prod(Fraction(pick["odds"], 100) for pick in standing if pick["market"] in RESULT_MARKETS)
        match_id = next((pick["match_id"] for pick in standing if pick["status"] == "won" and pick["match_id"]), None)
        games.setdefault(("match", match_id) if match_id else ("player", player), []).append((odds, Fraction(result)))
    return min(MAX_ACCA_ODDS, int(100 * prod(shared_odds(game) for game in games.values())))


def same_game_odds(picks: Sequence[dict[str, Any]]) -> int:
    """What the acca pays if everyone in it turns out to be in the same game."""
    return acca_odds([{**pick, "status": "won", "match_id": "shared"} for pick in picks])


def cash_out_value(stake: int, picks: Sequence[dict[str, Any]], open_odds: Sequence[int]) -> int:
    """What an acca is worth now: its full return, shortened by today's odds of the picks still to come."""
    left = prod(Fraction(odds, 100) for odds in open_odds)
    return int(Fraction(stake * acca_odds(picks), 100) / left * CASH_OUT_RATE)


def acca_name(picks: int) -> str:
    return {1: "single", 2: "double", 3: "treble"}.get(picks, f"{picks}-fold")

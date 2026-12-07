"""A 0-1000 performance score for each player in a match, where 500 is an average game.

Five parts, each worked out per round and measured against a fixed benchmark rather than the rest of the lobby,
so a close game stays close and a stomp spreads out. The parts, weights, benchmarks and curve were fitted against
tracker.gg's Tracker Score on 200 players across twenty real matches, and checked by scoring each match with a fit
made from the other nineteen (about 29 points off Tracker on average, with 88% of players in the same colour tier).
Multikills, clutches, opening duels, assists and deaths were tried too and added nothing on top of these:

- KAST (29%): rounds with a kill, an assist, a survival or a death traded within 3 seconds, against a typical 69%
- ADR (21%): damage dealt per round, against a typical 140
- damage delta (20%): damage dealt minus damage taken per round, against an even 0
- round wins (17%): the share of rounds the player's team won
- kills (13%): kills per round, against a typical 0.74

A short game says less than a long one, so the result is pulled towards average by the number of rounds played:
a 13-1 stomp spreads out less than a 13-11 grind with the same per-round numbers.

On top of that formula sits a small learned correction (kernel ridge regression): for a stat line like ones in
the Tracker sample it nudges the score the way Tracker scored those players, and far from them it fades to
nothing, so unusual games still get the formula's score. It was the closest of 22 methods tried, cutting the
error on unseen matches from about 29 points to about 22, with 91% of players in Tracker's colour tier. Its
points and weights, fitted on 210 players across 21 matches, are in performance_score_correction.json.
"""

import json
from math import exp, tanh
from pathlib import Path

from utils.recent_scoreboard import _period_of, _round_number, has_half_data

# part: (weight, benchmark, spread). Each part adds weight * (value - benchmark) / spread to the combined value.
PARTS = {
    "kast": (0.414, 0.691, 0.123),
    "adr": (0.292, 140.0, 44.4),
    "damage": (0.281, 0.0, 50.6),
    "round_wins": (0.240, 0.5, 0.156),
    "kills": (0.178, 0.742, 0.273),
}
BIAS = 0.100  # Tracker's average game lands a little above 500
# The combined value is scaled by rounds / (rounds + SHORT_GAME_ROUNDS), so fewer rounds sit closer to 500.
SHORT_GAME_ROUNDS = 16
# 500 + 500 * tanh(combined): close to linear in the middle and easing off before 0 and 1000 so nobody pins at
# the ends. Below average the combined value is scaled down first, so poor games fall a little more gently.
AVERAGE, BELOW_AVERAGE = 500, 0.906
TRADE_WINDOW_MS = 3000  # matches tracker.gg's KAST exactly on real matches
# Tiers for the emblem colour, matching where Tracker Score changes colour.
ELITE, GREAT, GOOD, POOR = 830, 650, 470, 300
CORRECTION_FILE = Path(__file__).with_name("performance_score_correction.json")


def _load_correction(path=CORRECTION_FILE):
    """``(gamma, [(point, weight)])`` for the learned correction, or ``None`` when the file is missing."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return float(data["gamma"]), [(tuple(point), float(weight))
                                      for point, weight in zip(data["points"], data["weights"], strict=True)]
    except (OSError, ValueError, KeyError, TypeError):
        return None


CORRECTION = _load_correction()


def _puuid(value):
    return value.get("puuid") if isinstance(value, dict) else None


def score_tier(score):
    """"elite", "great", "good", "poor" or "bad", for colouring a score."""
    for tier, floor in (("elite", ELITE), ("great", GREAT), ("good", GOOD), ("poor", POOR)):
        if score >= floor:
            return tier
    return "bad"


def _selected_rounds(detail, period):
    rounds = detail.get("rounds") or []
    numbered = [(_round_number(r, i), r) for i, r in enumerate(rounds)]
    if period == "full":
        return numbered
    return [(number, r) for number, r in numbered if _period_of(number) == period]


def _damage(detail, rounds, teams, period):
    """Damage dealt to and taken from enemies per player, from round stats or, for the full match, totals."""
    dealt = dict.fromkeys(teams, 0)
    taken = dict.fromkeys(teams, 0)
    if has_half_data(detail):
        for _, round_data in rounds:
            for entry in round_data.get("stats") or []:
                source = _puuid(entry.get("player"))
                for event in entry.get("damage_events") or []:
                    target = _puuid(event.get("player"))
                    amount = event.get("damage") or 0
                    if source in teams and target in teams and teams[source] != teams[target]:
                        dealt[source] += amount
                        taken[target] += amount
        return dealt, taken
    if period != "full":
        return None
    for player in detail.get("players") or []:
        damage = (player.get("stats") or {}).get("damage") or {}
        if player.get("puuid") in teams:
            dealt[player["puuid"]] = damage.get("dealt") or 0
            taken[player["puuid"]] = damage.get("received") or 0
    return dealt, taken


def _round_parts(events, teams):
    """Kills, deaths and KAST for one round's kill events."""
    timed = all(isinstance(e.get("time_in_round_in_ms"), (int, float)) for e in events)
    events = sorted(events, key=lambda e: e.get("time_in_round_in_ms") or 0)
    kills = dict.fromkeys(teams, 0)
    involved, died, traded = set(), set(), set()
    for index, event in enumerate(events):
        killer, victim = _puuid(event.get("killer")), _puuid(event.get("victim"))
        if victim not in teams:
            continue
        died.add(victim)
        if killer in teams and teams[killer] != teams[victim]:
            kills[killer] += 1
            involved.add(killer)
            if timed and any(_puuid(e.get("victim")) == killer and teams.get(_puuid(e.get("killer"))) == teams[victim]
                             and e["time_in_round_in_ms"] - event["time_in_round_in_ms"] <= TRADE_WINDOW_MS
                             for e in events[index + 1:]):
                traded.add(victim)
        for assistant in event.get("assistants") or []:
            if _puuid(assistant) in teams:
                involved.add(_puuid(assistant))
    return {"kills": kills, "died": died, "kast": {p for p in teams if p in involved or p not in died or p in traded}}


def performance_scores(detail, period="full"):
    """``{puuid: score}`` for every player, or ``{}`` when the match data can't support a score."""
    return {player: round(AVERAGE + AVERAGE * tanh(value + correction(position)))
            for player, (position, value) in formula_values(detail, period).items()}


def correction(position, fit=None):
    """The learned nudge for a player at ``position`` (each part as (value - benchmark) / spread)."""
    fit = CORRECTION if fit is None else fit
    if not fit:
        return 0.0
    gamma, points = fit
    return sum(weight * exp(-gamma * sum((a - b) ** 2 for a, b in zip(position, point, strict=True)))
               for point, weight in points)


def formula_values(detail, period="full"):
    """``{puuid: (position, value)}``: each player's parts measured against their benchmarks, and the formula's
    value before the curve, so 500 + 500 * tanh(value) is the score without the learned correction."""
    teams = {p["puuid"]: str(p.get("team_id") or "").casefold() for p in detail.get("players") or []
             if p.get("puuid") and p.get("team_id")}
    rounds = _selected_rounds(detail, period)
    kill_events = detail.get("kills")
    if len(teams) < 2 or not rounds or not isinstance(kill_events, list):
        return {}
    damage = _damage(detail, rounds, teams, period)
    if damage is None:
        return {}
    dealt, taken = damage
    by_round = {}
    for event in kill_events:
        by_round.setdefault(event.get("round"), []).append(event)

    kast = dict.fromkeys(teams, 0)
    kills = dict.fromkeys(teams, 0)
    rounds_won = {}
    for number, round_data in rounds:
        winner = str(round_data.get("winning_team") or "").casefold()
        if winner:
            rounds_won[winner] = rounds_won.get(winner, 0) + 1
        parts = _round_parts(by_round.get(number, []), teams)
        for player in parts["kast"]:
            kast[player] += 1
        for player, round_kills in parts["kills"].items():
            kills[player] += round_kills

    count = len(rounds)
    out = {}
    for player in teams:
        values = {
            "adr": dealt[player] / count,
            "kast": kast[player] / count,
            "damage": (dealt[player] - taken[player]) / count,
            "round_wins": rounds_won.get(teams[player], 0) / count,
            "kills": kills[player] / count,
        }
        position = tuple((values[part] - benchmark) / spread for part, (_, benchmark, spread) in PARTS.items())
        combined = BIAS + sum(weight * z for (weight, _, _), z in zip(PARTS.values(), position, strict=True))
        combined *= count / (count + SHORT_GAME_ROUNDS)
        if combined < 0:
            combined *= BELOW_AVERAGE
        out[player] = (position, combined)
    return out


# Riot's own Performance Score (0-500, shown in game since patch 13.06), and the grade bands it marks.
# A perfect 500 is shown in gold in game, so it gets a grade of its own here.
RIOT_MERIT, RIOT_DISTINCTION, RIOT_PERFECT = 330, 420, 500


def riot_performance(player):
    """``(score, grade)`` from Riot's Performance Score in the match data, or ``None`` when it's missing.

    The grade is "pass", "merit", "distinction" or "perfect" (a 500); when the data has no grade it comes from
    Riot's bands.
    """
    perf = player.get("performance") if isinstance(player, dict) else None
    score = perf.get("score") if isinstance(perf, dict) else None
    if isinstance(score, bool) or not isinstance(score, (int, float)):
        return None
    grade = str(((perf.get("ratings") or {}).get("grade")) or "").casefold()
    if grade not in ("pass", "merit", "distinction"):
        grade = "distinction" if score >= RIOT_DISTINCTION else "merit" if score >= RIOT_MERIT else "pass"
    if round(score) >= RIOT_PERFECT:
        grade = "perfect"
    return round(score), grade

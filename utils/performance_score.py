"""A 0-1000 performance score for each player in a match, where 500 is the lobby average.

Three parts, each worked out per round and compared with the rest of the lobby. The weights, spread and trade
window were fitted against tracker.gg's Tracker Score on three real matches. Round wins, multikills, clutches and
opening duels were tried too, and Tracker's numbers didn't move with them beyond what these three capture:

- KAST (40%): rounds with a kill, an assist, a survival or a death traded within 3 seconds
- damage (40%): damage dealt minus damage taken
- kills and deaths (20%): kills minus deaths
"""

from math import tanh
from statistics import fmean, pstdev

from utils.recent_scoreboard import _period_of, _round_number, has_half_data

WEIGHTS = {"kast": 0.40, "damage": 0.40, "kills": 0.20}
# 500 + 500 * tanh(steepness * combined): close to linear in the middle, easing off before 0 and 1000 so nobody
# pins at the ends. Below average the curve is gentler, as Tracker's is: one standard deviation better than the
# lobby on everything is about 880, one worse about 170.
AVERAGE, STEEPNESS, STEEPNESS_BELOW = 500, 1.0, 0.8
TRADE_WINDOW_MS = 3000  # matches tracker.gg's KAST exactly on real matches
# Tiers for the emblem colour, matching where Tracker Score changes colour.
ELITE, GREAT, GOOD, POOR = 850, 650, 470, 290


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

    totals = {p: dict.fromkeys(("kills", "deaths", "kast"), 0) for p in teams}
    for number, _ in rounds:
        parts = _round_parts(by_round.get(number, []), teams)
        for player, row in totals.items():
            row["kills"] += parts["kills"][player]
            row["deaths"] += player in parts["died"]
            row["kast"] += player in parts["kast"]

    count = len(rounds)
    raw = {player: {
        "kast": row["kast"] / count,
        "damage": (dealt[player] - taken[player]) / count,
        "kills": (row["kills"] - row["deaths"]) / count,
    } for player, row in totals.items()}
    combined = dict.fromkeys(raw, 0.0)
    for part, weight in WEIGHTS.items():
        values = [row[part] for row in raw.values()]
        mean, spread = fmean(values), pstdev(values)
        if not spread:
            continue
        for player, row in raw.items():
            combined[player] += weight * (row[part] - mean) / spread
    return {player: round(AVERAGE + AVERAGE * tanh((STEEPNESS if value >= 0 else STEEPNESS_BELOW) * value))
            for player, value in combined.items()}

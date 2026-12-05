"""A 0-1000 performance score for each player in a match, where 500 is the lobby average.

Six parts, each worked out per round and compared with the rest of the lobby. The weights, spread and trade
window were fitted against tracker.gg's Tracker Score on a real match, which leans heavily on KAST:

- KAST (40%): rounds with a kill, an assist, a survival or a death traded within 3 seconds
- damage (30%): damage dealt minus damage taken
- kills and deaths (15%): kills minus deaths
- round wins (5%): the share of rounds the player's team won
- big rounds (5%): kills past the second in a round (3K = 1, 4K = 2, ace = 3) plus clutches won
- opening duels (5%): first bloods minus first deaths
"""

from math import tanh
from statistics import fmean, pstdev

from utils.recent_scoreboard import _period_of, _round_number, has_half_data

WEIGHTS = {"kast": 0.40, "damage": 0.30, "kills": 0.15, "round_wins": 0.05, "big_rounds": 0.05, "opening": 0.05}
# 500 + 500 * tanh(STEEPNESS * combined): close to linear in the middle, easing off before 0 and 1000, so one
# standard deviation better than the lobby on everything is about 830 and nobody pins at the ends.
AVERAGE, STEEPNESS = 500, 0.8
TRADE_WINDOW_MS = 3000  # matches tracker.gg's KAST exactly on a real match
# Tiers for the emblem colour, matching where Tracker Score changes colour.
ELITE, GREAT, GOOD = 850, 650, 470


def _puuid(value):
    return value.get("puuid") if isinstance(value, dict) else None


def score_tier(score):
    """"elite", "great", "good" or "poor", for colouring a score."""
    return "elite" if score >= ELITE else "great" if score >= GREAT else "good" if score >= GOOD else "poor"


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


def _round_parts(events, teams, winner):
    """Kills, deaths, KAST, first blood, first death and clutch for one round's kill events."""
    timed = all(isinstance(e.get("time_in_round_in_ms"), (int, float)) for e in events)
    events = sorted(events, key=lambda e: e.get("time_in_round_in_ms") or 0)
    kills = dict.fromkeys(teams, 0)
    involved, died, traded = set(), set(), set()
    alive = {}
    for player, team in teams.items():
        alive.setdefault(team, set()).add(player)
    full_rosters = len(alive) == 2 and all(len(members) == 5 for members in alive.values())
    clutcher = {}
    for index, event in enumerate(events):
        killer, victim = _puuid(event.get("killer")), _puuid(event.get("victim"))
        if victim not in teams:
            continue
        died.add(victim)
        if killer in teams and teams[killer] != teams[victim]:
            kills[killer] += 1
            involved.add(killer)
            later = events[index + 1:]
            if timed and any(_puuid(e.get("victim")) == killer and teams.get(_puuid(e.get("killer"))) == teams[victim]
                             and e["time_in_round_in_ms"] - event["time_in_round_in_ms"] <= TRADE_WINDOW_MS
                             for e in later):
                traded.add(victim)
        for assistant in event.get("assistants") or []:
            if _puuid(assistant) in teams:
                involved.add(_puuid(assistant))
        if full_rosters and timed:
            alive[teams[victim]].discard(victim)
            for team, members in alive.items():
                enemies = sum(len(other) for side, other in alive.items() if side != team)
                if team not in clutcher and len(members) == 1 and enemies:
                    clutcher[team] = next(iter(members))
    first = events[0] if events and timed else None
    clutch = clutcher.get(winner) if winner else None  # last one standing, and the team won
    return {
        "kills": kills, "died": died,
        "kast": {p for p in teams if p in involved or p not in died or p in traded},
        "first_blood": _puuid(first.get("killer")) if first else None,
        "first_death": _puuid(first.get("victim")) if first else None,
        "clutch": clutch,
    }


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

    totals = {p: dict.fromkeys(("kills", "deaths", "kast", "fb", "fd", "big"), 0) for p in teams}
    rounds_won = {}
    for number, round_data in rounds:
        winner = str(round_data.get("winning_team") or "").casefold() or None
        if winner:
            rounds_won[winner] = rounds_won.get(winner, 0) + 1
        parts = _round_parts(by_round.get(number, []), teams, winner)
        for player, row in totals.items():
            row["kills"] += parts["kills"][player]
            row["deaths"] += player in parts["died"]
            row["kast"] += player in parts["kast"]
            row["big"] += max(0, parts["kills"][player] - 2)
        for key, field in (("fb", "first_blood"), ("fd", "first_death"), ("big", "clutch")):
            if parts[field] in totals:
                totals[parts[field]][key] += 1

    count = len(rounds)
    raw = {player: {
        "damage": (dealt[player] - taken[player]) / count,
        "kast": row["kast"] / count,
        "kills": (row["kills"] - row["deaths"]) / count,
        "opening": (row["fb"] - row["fd"]) / count,
        "big_rounds": row["big"] / count,
        "round_wins": rounds_won.get(teams[player], 0) / count,
    } for player, row in totals.items()}
    combined = dict.fromkeys(raw, 0.0)
    for part, weight in WEIGHTS.items():
        values = [row[part] for row in raw.values()]
        mean, spread = fmean(values), pstdev(values)
        if not spread:
            continue
        for player, row in raw.items():
            combined[player] += weight * (row[part] - mean) / spread
    return {player: round(AVERAGE + AVERAGE * tanh(STEEPNESS * value)) for player, value in combined.items()}

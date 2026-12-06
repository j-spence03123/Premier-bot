"""A 0-1000 performance score for each player in a match, where 500 is an average game.

Four parts, each worked out per round and measured against a fixed benchmark rather than the rest of the lobby,
so a close game stays close and a stomp spreads out. The parts, weights, benchmarks and curve were fitted against
tracker.gg's Tracker Score on 80 players across eight real matches, and checked by scoring each match with a fit
made from the other seven (about 33 points off Tracker on average). Kills minus deaths, multikills, clutches,
opening duels and assists were tried too and added nothing on top of these:

- ADR (33%): damage dealt per round, against a typical 141
- KAST (30%): rounds with a kill, an assist, a survival or a death traded within 3 seconds, against a typical 71%
- damage delta (24%): damage dealt minus damage taken per round, against an even 0
- round wins (13%): the share of rounds the player's team won
"""

from math import tanh

from utils.recent_scoreboard import _period_of, _round_number, has_half_data

# part: (weight, benchmark, spread). Each part adds weight * (value - benchmark) / spread to the combined value.
PARTS = {
    "adr": (0.272, 140.9, 43.8),
    "kast": (0.252, 0.710, 0.127),
    "damage": (0.201, 0.0, 53.8),
    "round_wins": (0.112, 0.5, 0.131),
}
BIAS = 0.098  # Tracker's average game lands a little above 500
# 500 + 500 * tanh(combined): close to linear in the middle and easing off before 0 and 1000 so nobody pins at
# the ends. Below average the combined value is scaled down first, so poor games fall a little more gently.
AVERAGE, BELOW_AVERAGE = 500, 0.85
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

    kast = dict.fromkeys(teams, 0)
    rounds_won = {}
    for number, round_data in rounds:
        winner = str(round_data.get("winning_team") or "").casefold()
        if winner:
            rounds_won[winner] = rounds_won.get(winner, 0) + 1
        for player in _round_parts(by_round.get(number, []), teams)["kast"]:
            kast[player] += 1

    count = len(rounds)
    scores = {}
    for player in teams:
        values = {
            "adr": dealt[player] / count,
            "kast": kast[player] / count,
            "damage": (dealt[player] - taken[player]) / count,
            "round_wins": rounds_won.get(teams[player], 0) / count,
        }
        combined = BIAS + sum(weight * (values[part] - benchmark) / spread
                              for part, (weight, benchmark, spread) in PARTS.items())
        if combined < 0:
            combined *= BELOW_AVERAGE
        scores[player] = round(AVERAGE + AVERAGE * tanh(combined))
    return scores

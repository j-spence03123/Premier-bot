import random

from PIL import Image

from graphics.recent_scoreboard import render_recent_scoreboard
from utils.performance_score import performance_scores, score_tier

RED = [f"r{i}" for i in range(5)]
BLUE = [f"b{i}" for i in range(5)]


def _kill(number, ms, killer, victim, assistants=()):
    return {"round": number, "time_in_round_in_ms": ms, "killer": {"puuid": killer}, "victim": {"puuid": victim},
            "assistants": [{"puuid": a} for a in assistants]}


def simulated_match(seed=7, rounds=24, skill=None):
    """A 5v5 match where each round is a series of duels decided by each player's skill."""
    rng = random.Random(seed)
    skill = skill or {"r0": 2.0, "r1": 1.3, "r2": 1.0, "r3": 0.8, "r4": 0.6,
                      "b0": 1.6, "b1": 1.1, "b2": 1.0, "b3": 0.9, "b4": 0.7}
    team = {p: "Red" for p in RED} | {p: "Blue" for p in BLUE}
    kills, round_rows, stats = [], [], {p: {"kills": 0, "deaths": 0, "assists": 0, "score": 0} for p in team}
    for number in range(rounds):
        alive = {"Red": list(RED), "Blue": list(BLUE)}
        damage = {p: {} for p in team}
        ms = 0
        while alive["Red"] and alive["Blue"]:
            ms += rng.randint(500, 9000)
            a, b = rng.choice(alive["Red"]), rng.choice(alive["Blue"])
            winner, loser = (a, b) if rng.random() < skill[a] / (skill[a] + skill[b]) else (b, a)
            helpers = [p for p in alive[team[winner]] if p != winner and rng.random() < 0.2]
            kills.append(_kill(number, ms, winner, loser, helpers))
            damage[winner][loser] = damage[winner].get(loser, 0) + 150
            for helper in helpers:
                damage[helper][loser] = damage[helper].get(loser, 0) + 60
            if rng.random() < 0.5:
                damage[loser][winner] = damage[loser].get(winner, 0) + rng.choice((40, 80, 120))
            alive[team[loser]].remove(loser)
            stats[winner]["kills"] += 1
            stats[loser]["deaths"] += 1
        round_rows.append({"id": number, "winning_team": "Red" if alive["Red"] else "Blue", "stats": [
            {"player": {"puuid": p}, "stats": {"score": 0},
             "damage_events": [{"player": {"puuid": t}, "damage": d} for t, d in damage[p].items()]}
            for p in team]})
    won = sum(r["winning_team"] == "Red" for r in round_rows)
    players = [{"puuid": p, "name": p.upper(), "tag": "T", "team_id": team[p],
                "stats": {**stats[p], "score": 200 * rounds, "damage": {"dealt": 0}}} for p in team]
    return {"metadata": {"map": {"name": "Lotus"}}, "players": players, "kills": kills, "rounds": round_rows,
            "teams": [{"team_id": "Red", "won": won > rounds - won, "rounds": {"won": won, "lost": rounds - won}},
                      {"team_id": "Blue", "won": won < rounds - won, "rounds": {"won": rounds - won, "lost": won}}]}


def test_scores_centre_on_500_and_reward_the_better_players():
    scores = performance_scores(simulated_match())
    assert set(scores) == set(RED + BLUE)
    assert 470 <= sum(scores.values()) / len(scores) <= 530
    top_two = sorted(scores, key=scores.get, reverse=True)[:2]
    assert set(top_two) == {"r0", "r1"} and min(scores["r0"], scores["r1"]) >= 650  # the two strongest players
    assert scores["r2"] > scores["r4"] and min(scores.values()) < 425
    assert all(0 <= score <= 1000 for score in scores.values())
    winners = sum(scores[p] for p in RED) / 5  # Red won 18-6, and winning lifts the whole team
    assert winners - sum(scores[p] for p in BLUE) / 5 > 150


def test_each_half_is_scored_on_its_own_rounds():
    detail = simulated_match()
    first, second = performance_scores(detail, "first"), performance_scores(detail, "second")
    assert first and second and first != second
    assert performance_scores(detail, "overtime") == {}


def test_kast_counts_kills_assists_survivals_and_trades():
    from utils.performance_score import _round_parts

    teams = {p: "red" for p in RED} | {p: "blue" for p in BLUE}
    events = [_kill(0, 1000, "b0", "r0"), _kill(0, 3000, "r1", "b0", ["r2"]),  # r0 traded 2s later
              _kill(0, 20000, "b1", "r3"), _kill(0, 23500, "r4", "b1")]  # r3 avenged 3.5s later: too slow
    parts = _round_parts(events, teams, "red")
    assert {"r0", "r1", "r2", "r4"} <= parts["kast"] and "r3" not in parts["kast"]
    assert parts["first_blood"] == "b0" and parts["first_death"] == "r0" and parts["clutch"] is None


def test_a_clutch_counts_only_when_the_last_player_standing_wins_the_round():
    from utils.performance_score import _round_parts

    teams = {p: "red" for p in RED} | {p: "blue" for p in BLUE}
    events = [_kill(0, 1000 * (i + 1), "b0", victim) for i, victim in enumerate(RED[:4])]
    events += [_kill(0, 10000 + 1000 * i, "r4", victim) for i, victim in enumerate(BLUE)]
    assert _round_parts(events, teams, "red")["clutch"] == "r4"
    assert _round_parts(events[:4], teams, "blue")["clutch"] is None


def test_no_score_without_the_data_for_it():
    detail = simulated_match()
    assert performance_scores({**detail, "kills": None}) == {}
    assert performance_scores({**detail, "rounds": []}) == {}
    detail["rounds"][0]["stats"] = []  # no round-by-round damage: the full match uses totals, halves get nothing
    assert performance_scores(detail, "first") == {}
    assert performance_scores(detail, "full")


def test_score_tiers():
    assert [score_tier(s) for s in (993, 850, 849, 650, 649, 470, 469, 0)] == [
        "elite", "elite", "great", "great", "good", "good", "poor", "poor"]


def test_the_scoreboard_shows_the_score_column():
    detail = simulated_match()
    buffer = render_recent_scoreboard(detail, detail["players"][0], "full", None, {}, {})
    with Image.open(buffer) as image:
        assert image.width == 1400

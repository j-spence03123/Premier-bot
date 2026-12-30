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
    parts = _round_parts(events, teams)
    assert {"r0", "r1", "r2", "r4"} <= parts["kast"] and "r3" not in parts["kast"]
    assert parts["died"] == {"r0", "b0", "r3", "b1"} and parts["kills"]["r1"] == 1


def test_no_score_without_the_data_for_it():
    detail = simulated_match()
    assert performance_scores({**detail, "kills": None}) == {}
    assert performance_scores({**detail, "rounds": []}) == {}
    detail["rounds"][0]["stats"] = []  # no round-by-round damage: the full match uses totals, halves get nothing
    assert performance_scores(detail, "first") == {}
    assert performance_scores(detail, "full")


def test_score_tiers():
    assert [score_tier(s) for s in (993, 830, 829, 650, 649, 470, 469, 300, 299, 0)] == [
        "elite", "elite", "great", "great", "good", "good", "poor", "poor", "bad", "bad"]


def test_the_scoreboard_shows_the_score_column():
    detail = simulated_match()
    buffer = render_recent_scoreboard(detail, detail["players"][0], "full", None, {}, {})
    with Image.open(buffer) as image:
        assert image.width == 1400


def test_bad_games_fall_more_gently_than_good_games_rise(monkeypatch):
    from utils import performance_score

    detail = simulated_match()
    scores = performance_scores(detail)
    monkeypatch.setattr(performance_score, "BELOW_AVERAGE", 1.0)
    steep = performance_scores(detail)
    for player, score in scores.items():
        if score < 500:
            assert score > steep[player]  # softened
        else:
            assert score == steep[player]  # the top end is unchanged


def test_a_close_game_stays_close():
    """Scores use fixed benchmarks, not the lobby's spread, so evenly matched players all land near average."""
    even = {p: 1.0 for p in RED + BLUE}
    close = performance_scores(simulated_match(skill=even))
    lopsided = performance_scores(simulated_match())
    assert max(close.values()) - min(close.values()) < max(lopsided.values()) - min(lopsided.values())


def test_a_better_game_scores_higher_on_every_part():
    detail = simulated_match()
    base = performance_scores(detail)["r2"]
    for event in detail["rounds"][0]["stats"]:
        if event["player"]["puuid"] == "r2":
            event["damage_events"].append({"player": {"puuid": "b0"}, "damage": 500})  # more damage dealt
    assert performance_scores(detail)["r2"] > base


def test_short_games_are_pulled_towards_average(monkeypatch):
    from utils import performance_score

    detail = simulated_match(rounds=14)
    pulled = performance_scores(detail)
    monkeypatch.setattr(performance_score, "SHORT_GAME_ROUNDS", 0)
    unpulled = performance_scores(detail)
    assert all(abs(pulled[p] - 500) <= abs(unpulled[p] - 500) for p in pulled)
    assert sum(abs(pulled[p] - 500) for p in pulled) < sum(abs(unpulled[p] - 500) for p in pulled)


def test_riot_performance_reads_score_and_grade():
    from utils.performance_score import riot_performance

    player = {"performance": {"score": 344.8, "ratings": {"grade": "merit"}}}
    assert riot_performance(player) == (345, "merit")
    assert riot_performance({"performance": {"score": 425.0}}) == (425, "distinction")  # grade from Riot's bands
    assert riot_performance({"performance": {"score": 120}}) == (120, "pass")
    assert riot_performance({"performance": {"score": 499.7, "ratings": {"grade": "distinction"}}}) == (500, "perfect")
    assert riot_performance({"performance": {"score": None}}) is None
    assert riot_performance({}) is None


def test_scoreboard_shows_riot_performance_for_the_full_match_only(monkeypatch):
    from graphics import recent_scoreboard

    detail = simulated_match()
    for index, player in enumerate(detail["players"]):
        player["performance"] = {"score": 100 + 40 * index, "ratings": {"grade": "pass"}}
    seen = {}

    def capture(image, y, teams, sides):
        seen["ps"] = [row.get("ps") for *_, rows in teams for row in rows]
        return y

    monkeypatch.setattr(recent_scoreboard, "draw_team_tables", capture)
    render_recent_scoreboard(detail, detail["players"][0], "full", None, {}, {})
    assert all(seen["ps"]) and (100, "pass") in seen["ps"]
    render_recent_scoreboard(detail, detail["players"][0], "first", None, {}, {})
    assert not any(seen["ps"])


def test_learned_correction_loads_and_fades_far_from_the_tracker_sample():
    from utils import performance_score as ps

    assert ps.CORRECTION is not None
    gamma, points = ps.CORRECTION
    assert gamma > 0 and len(points) == 210 and all(len(point) == len(ps.PARTS) for point, _ in points)
    assert abs(ps.correction((0.0,) * len(ps.PARTS))) < 0.5
    assert abs(ps.correction((10.0,) * len(ps.PARTS))) < 1e-9
    assert ps.correction((0.0,) * len(ps.PARTS), fit=()) == 0.0


def test_missing_correction_file_falls_back_to_the_formula(tmp_path):
    from utils import performance_score as ps

    assert ps._load_correction(tmp_path / "missing.json") is None
    (tmp_path / "broken.json").write_text("{\"gamma\": 1}", encoding="utf-8")
    assert ps._load_correction(tmp_path / "broken.json") is None

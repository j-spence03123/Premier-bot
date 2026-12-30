from PIL import Image

from graphics import recent_scoreboard
from graphics.recent_scoreboard import render_recent_scoreboard
from utils.recent_scoreboard import build_scoreboard, has_half_data, has_overtime, period_sides


def match():
    players = [{"puuid": "one", "name": "One", "tag": "T", "team_id": "Red",
                "stats": {"kills": 2, "deaths": 1, "assists": 1, "score": 300,
                          "headshots": 2, "bodyshots": 2, "legshots": 0, "damage": {"dealt": 200}}},
               {"puuid": "two", "name": "Two", "tag": "T", "team_id": "Blue", "stats": {}}]
    def round_entry(number):
        return {"id": number, "stats": [
            {"player": {"puuid": "one"}, "stats": {"score": 100, "kills": 1, "headshots": 1},
             "damage_events": [{"damage": 100}]},
            {"player": {"puuid": "two"}, "stats": {}, "damage_events": []}]}
    kills = [{"round": n, "time_in_round_in_ms": 1000, "killer": {"puuid": "one"},
              "victim": {"puuid": "two"}, "assistants": []} for n in (0, 12, 24)]
    return {"metadata": {"map": {"name": "Abyss"}}, "players": players,
            "teams": [{"team_id": "Red", "won": True, "rounds": {"won": 13, "lost": 12}},
                      {"team_id": "Blue", "rounds": {"won": 12, "lost": 13}}],
            "rounds": [round_entry(n) for n in range(25)], "kills": kills}


def test_half_scores_and_overtime_are_separated():
    detail = match()
    assert has_half_data(detail)
    first = build_scoreboard(detail, "first")
    second = build_scoreboard(detail, "second")
    assert first[0]["k"] == 1 and second[0]["k"] == 1
    assert first[0]["acs"] == 100 and second[0]["adr"] == 100
    assert first[0]["fb"] == second[0]["fb"] == 1
    assert first[1]["d"] == second[1]["d"] == 1
    overtime = build_scoreboard(detail, "overtime")
    assert overtime[0]["k"] == 1 and overtime[0]["acs"] == 100 and overtime[1]["d"] == 1
    assert build_scoreboard(detail, "full")[0]["k"] == 2


def test_overtime_is_detected_only_past_round_24():
    detail = match()
    assert has_overtime(detail)
    detail["rounds"] = detail["rounds"][:24]
    assert not has_overtime(detail)
    assert build_scoreboard(detail, "overtime")[0]["k"] == 0


def test_overtime_scoreboard_renders():
    detail = match()
    buffer = render_recent_scoreboard(detail, detail["players"][0], "overtime", None, {}, {})
    with Image.open(buffer) as image:
        assert image.width == 1400


def test_sides_swap_between_the_halves():
    detail = match()
    red_first, blue_first = {"Red": "attack", "Blue": "defence"}, {"Red": "defence", "Blue": "attack"}
    assert period_sides(detail, "first") == red_first and period_sides(detail, "second") == blue_first  # no plants
    detail["rounds"][3]["plant"] = {"player": {"team": "Blue"}}
    detail["rounds"][15]["plant"] = {"player": {"team": "Red"}}
    detail["rounds"].reverse()  # the round numbers count, not the order they come in
    assert period_sides(detail, "first") == blue_first and period_sides(detail, "second") == red_first


def test_there_is_no_single_side_for_a_full_match_overtime_or_an_unplayed_half():
    detail = match()
    detail["rounds"].append({**detail["rounds"][0], "id": 25})
    assert period_sides(detail, "full") == period_sides(detail, "overtime") == {}
    detail["rounds"] = detail["rounds"][:10]
    assert period_sides(detail, "second") == {} and period_sides({}, "full") == {}


def test_the_scoreboard_tags_each_teams_side_for_the_chosen_half(monkeypatch):
    detail, drawn = match(), []
    detail["rounds"].append({**detail["rounds"][0], "id": 25})
    draw_pill = recent_scoreboard.draw_pill
    monkeypatch.setattr(recent_scoreboard, "draw_pill",
                        lambda image, x, y, text, *args, **kwargs: (drawn.append(text), draw_pill(image, x, y, text, *args, **kwargs)))

    def tags(player, period):
        drawn.clear()
        render_recent_scoreboard(detail, detail["players"][player], period, None, {}, {})
        return list(drawn)

    # The target's team comes first.
    assert tags(0, "first") == ["ATTACK", "DEFENCE"] and tags(0, "second") == ["DEFENCE", "ATTACK"]
    assert tags(1, "first") == ["DEFENCE", "ATTACK"]
    assert tags(0, "full") == tags(0, "overtime") == []


def test_half_availability_and_scoreboard_render():
    detail = match()
    buffer = render_recent_scoreboard(detail, detail["players"][0], "full", None, {}, {})
    with Image.open(buffer) as image:
        assert image.width == 1400 and image.height > 500
    detail["rounds"][0]["stats"] = []
    assert not has_half_data(detail)


def test_half_excludes_friendly_kills_and_damage():
    detail = match()
    detail["rounds"][0]["stats"][0]["damage_events"].append({"player": {"puuid": "one"}, "damage": 999})
    detail["kills"].append({"round": 0, "killer": {"puuid": "one"}, "victim": {"puuid": "one"}})
    row = build_scoreboard(detail, "first")[0]
    assert row["k"] == 1
    assert row["damage"] == 1200


async def test_overtime_button_only_shows_for_overtime_matches():
    from commands.recent import RecentScoreboardView

    detail = match()
    labels = [item.label for item in RecentScoreboardView(detail, detail["players"][0], None, {}, {}).children]
    assert labels == ["Full match", "First half", "Second half", "Overtime"]
    detail["rounds"] = detail["rounds"][:24]
    labels = [item.label for item in RecentScoreboardView(detail, detail["players"][0], None, {}, {}).children]
    assert labels == ["Full match", "First half", "Second half"]

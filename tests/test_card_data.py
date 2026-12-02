"""Data the redesigned cards draw from: RR per game, Premier points, season results, picks, ranks and art."""

from io import BytesIO
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

from PIL import Image

from commands.player_handlers import add_rr_changes
from commands.premier_handlers import current_week_picks, queue_chips, with_points
from graphics.assets import draw_dashed_box, draw_glow, draw_map_hero, fit_text, match_font
from graphics.help_card import render_help_card
from graphics.match_card import draw_play_result
from graphics.schedule import _days_note, render_schedule_card, week_states
from services.agents import AgentService, week_pick_key
from services.assets import AssetService
from services.playbook_cards import PlaybookCards
from services.premier import PremierService
from services.weekly_recap import rank_badges


class FakeCache:
    async def get(self, key, ttl, fetch):
        return await fetch()


def _png_size(buffer):
    with Image.open(BytesIO(buffer.getvalue())) as image:
        return image.size


def _art(tmp_path, name="map.jpg"):
    path = tmp_path / name
    Image.new("RGB", (320, 180), (90, 120, 160)).save(path)
    return path


def test_rr_changes_join_mmr_history_to_matches_by_id():
    rows = [{"id": "m1"}, {"id": "m2"}, {"id": None}]
    history = [{"match_id": "m1", "mmr_change_to_last_game": 21}, {"match_id": "m2", "mmr_change_to_last_game": "x"},
               "junk", {"match_id": "m3", "mmr_change_to_last_game": -9}]
    add_rr_changes(rows, history)
    assert rows[0]["rr"] == 21 and "rr" not in rows[1] and "rr" not in rows[2]
    assert add_rr_changes([{"id": "m1"}], None) == [{"id": "m1"}]


def test_points_come_from_the_history_entry_when_it_has_them():
    assert with_points({"points_before": 100, "points_after": 200}, {"won": True})["points"] == 100
    assert with_points({"points_before": 200, "points_after": 225}, {"won": False})["points"] == 25
    assert "points" not in with_points({}, {"won": True})


def test_queue_chips_read_the_server_schedule():
    assert queue_chips({"days": [2, 6], "time": "19:00", "timezone": "Europe/London"}) == (
        ["WED 19:00", "SUN 19:00"], "UK time")
    assert queue_chips({"days": [0], "time": "20:30", "timezone": "America/New_York"})[1] == "America/New_York time"
    assert queue_chips(None) is None and queue_chips({"days": [9], "time": "1", "timezone": "x"}) is None


def test_current_week_picks_use_this_weeks_saved_picks():
    week = {"map": "Lotus", "label": "Week 3", "start": "2026-12-02", "end": "2026-12-07"}
    season = {"weeks": [{"map": "Bind", "start": "2026-11-18", "end": "2026-11-23"}, week,
                        {"map": "Playoffs", "start": "2026-12-27", "end": "2026-12-27"}]}
    data = {week_pick_key(week, 7): {"1": "Jett", "2": "Omen"}}
    ctx = SimpleNamespace(agents=SimpleNamespace(load_agents=lambda: data))
    assert current_week_picks(ctx, season, "2026-12-03", 7) == ["Jett", "Omen"]
    assert current_week_picks(ctx, season, "2026-12-30", 7) is None  # only playoffs left
    broken = SimpleNamespace(agents=SimpleNamespace(load_agents=Mock(side_effect=OSError("disk"))))
    assert current_week_picks(broken, season, "2026-12-03", 7) is None


async def test_season_results_group_matches_by_week(tmp_path):
    history = [
        {"id": "a", "started_at": "2026-11-19T19:00:00Z", "points_before": 0, "points_after": 100},
        {"id": "b", "started_at": "2026-11-20T19:00:00Z", "points_before": 100, "points_after": 125},
        {"id": "c", "started_at": "2026-11-26T19:00:00Z"},
        {"id": "d", "started_at": "2026-10-01T19:00:00Z"},  # before the season
        {"id": "e", "started_at": "2026-11-27T19:00:00Z"},
    ]
    summaries = {"a": {"won": True}, "b": {"won": False}, "c": {"won": True}, "e": {"error": "gone"}}
    service = PremierService(match_history=SimpleNamespace(history=AsyncMock(return_value=history)),
                             assets=SimpleNamespace(), cache=FakeCache(), cached_api=AsyncMock(), affinity="eu",
                             team_name="Squad", season_file=tmp_path / "season.json")
    service.load_summaries = AsyncMock(side_effect=lambda matches: [(m, summaries[m["id"]]) for m in matches])
    season = {"weeks": [{"map": "Bind", "start": "2026-11-18", "end": "2026-11-23"},
                        {"map": "Haven", "start": "2026-11-25", "end": "2026-11-30"}]}
    results = await service.season_results(season)
    assert results == {"2026-11-18": {"wins": 1, "losses": 1, "points": 125},
                       "2026-11-25": {"wins": 1, "losses": 0, "points": None}}
    assert await service.season_results({"weeks": []}) == {}


async def test_schedule_card_file_survives_missing_results_and_icons(tmp_path):
    season = {"weeks": [{"map": "Bind", "label": "Week 1", "start": "2026-11-18", "end": "2026-11-23"}]}
    assets = SimpleNamespace(icon_maps=AsyncMock(side_effect=RuntimeError("down")),
                             map_catalog=AsyncMock(return_value=[]))
    service = PremierService(match_history=SimpleNamespace(history=AsyncMock(side_effect=RuntimeError("api"))),
                             assets=assets, cache=FakeCache(), cached_api=AsyncMock(), affinity="eu",
                             team_name="Squad", season_file=tmp_path / "season.json")
    card = await service.schedule_card_file(season, "2026-11-20", picks=["Jett"], queue=(["WED 19:00"], "UK time"))
    assert card.filename == "premier-schedule.png"


def test_week_states_mark_this_week_and_playoffs():
    weeks = [{"map": "Bind", "start": "2026-11-18", "end": "2026-11-23"},
             {"map": "Lotus", "start": "2026-12-02", "end": "2026-12-07"},
             {"map": "Abyss", "start": "2026-12-09", "end": "2026-12-14"},
             {"map": "Playoffs", "label": "Playoffs", "start": "2026-12-27", "end": "2026-12-27"}]
    assert week_states(weeks, "2026-12-03") == ["done", "current", "upcoming", "playoffs"]
    assert _days_note(weeks[1], "2026-12-03", True) == "Ends Monday · 4 days left"
    assert _days_note(weeks[2], "2026-12-03", False) == "Starts Wednesday · in 6 days"
    assert _days_note(weeks[1], "2026-12-07", True) == "Ends today"
    assert _days_note({}, "2026-12-03", True) == ""


def test_schedule_card_draws_results_picks_and_queue_times(tmp_path):
    art = {"bind": str(_art(tmp_path)), "lotus": str(_art(tmp_path, "lotus.jpg"))}
    season = {"stage": "Stage 3", "note": "Bring snacks.",
              "weeks": [{"map": "Bind", "label": "Week 1", "start": "2026-11-18", "end": "2026-11-23"},
                        {"map": "Lotus", "label": "Week 2", "start": "2026-12-02", "end": "2026-12-07"},
                        {"map": "Playoffs", "label": "Playoffs", "start": "2026-12-27", "end": "2026-12-27"}]}
    plain = render_schedule_card(season, art, "2026-11-28")
    icon = Image.new("RGBA", (72, 72), (200, 40, 40, 255))
    full = render_schedule_card(season, art, "2026-11-28", week_results={"2026-11-18": {"wins": 2, "losses": 1,
                                                                                         "points": 225}},
                                picks=["Jett"], pick_icons={"jett": icon}, queue=(["WED 19:00"], "UK time"))
    assert _png_size(full)[1] == _png_size(plain)[1] + 50
    assert full.getvalue() != plain.getvalue()


async def test_lineup_card_file_loads_roles_icons_and_map_art(tmp_path):
    catalog = {"agent_names": {"jett-id": "Jett"}, "agents": {"jett-id": "jett.png"}, "agent_roles": {"jett-id": "Duelist"}}
    assets = SimpleNamespace(icon_maps=AsyncMock(return_value=catalog),
                             icon_img=AsyncMock(return_value=Image.new("RGBA", (120, 120))),
                             map_art=AsyncMock(side_effect=RuntimeError("no art")))
    service = AgentService(load_agents=dict, save_agents=lambda value: None, load_season=lambda: None, assets=assets)
    card = await service.lineup_card_file("Lotus", "Week 3", [{"player": "Ana", "agent": "Jett", "riot": ""}])
    assert card.filename == "lineup.png"
    assert assets.icon_img.await_args.args == ("jett.png", 120)


async def test_playbook_role_icons_match_agents_at_the_start_of_numbered_lines():
    catalog = {"agent_names": {"j": "Jett", "o": "Omen"}, "agents": {"j": "jett.png", "o": "omen.png"}}
    icon = Image.new("RGBA", (80, 80))
    assets = SimpleNamespace(icon_maps=AsyncMock(return_value=catalog), icon_img=AsyncMock(return_value=icon))
    cards = PlaybookCards(playbook_service=SimpleNamespace(), assets=assets, competitive_maps=[])
    assert await cards.role_icons("Roles\n1. Jett — entry\n2) smoke the site") == {"Jett": icon}
    assert await cards.role_icons("No numbered lines here") == {}
    assets.icon_maps.side_effect = RuntimeError("down")
    assert await cards.role_icons("1. Omen — smokes") == {}


async def test_tier_art_loads_the_badge_for_a_tier(tmp_path):
    assets = AssetService(FakeCache(), tmp_path)
    assets.icon_maps = AsyncMock(return_value={"tiers": {"18": "diamond.png"}})
    assets.icon_img = AsyncMock(return_value="badge")
    assert await assets.tier_art(18) == "badge"
    assert assets.icon_img.await_args.args == ("diamond.png", 64)
    assets.icon_maps.side_effect = RuntimeError("down")
    assert await assets.tier_art(18) is None


async def test_rank_badges_skip_unranked_players_and_failures():
    tier_art = AsyncMock(side_effect=lambda tier: None if tier == 12 else f"badge-{tier}")
    players = [{"tier": 18}, {"tier": 18}, {"tier": 12}, {"tier": 0}, {"tier": None}]
    assert await rank_badges(players, tier_art) == {"18": "badge-18"}
    assert tier_art.await_count == 2
    assert await rank_badges(players, None) == {}
    assert await rank_badges(players, Mock(return_value="not awaitable")) == {}


def test_help_card_balances_columns_and_badges_admin_sections():
    sections = [("Premier", [(f"/cmd{i} <map>", "Does a thing") for i in range(8)]),
                ("Players", [(f"/p{i} [riot_id]", "Does another thing") for i in range(7)]),
                ("Server managers", [(f"/admin{i}", "Admin thing (administrators only)") for i in range(12)]),
                ("Troubleshooting", [("/debug <riot_id>", "Dump raw API data")])]
    balanced = render_help_card(sections)
    mixed = render_help_card([("Mixed", [("/a", "One (administrators only)"), ("/b", "Two")])])
    assert _png_size(balanced)[1] < 1300
    assert _png_size(mixed)[0] == 1200


def test_shared_helpers_handle_art_glow_and_long_text(tmp_path):
    image = Image.new("RGB", (400, 200))
    assert draw_map_hero(image, _art(tmp_path), (0, 0, 400, 120))
    assert not draw_map_hero(image, tmp_path / "missing.jpg", (0, 0, 400, 120))
    broken = tmp_path / "broken.jpg"
    broken.write_bytes(b"not an image")
    assert not draw_map_hero(image, broken, (0, 0, 400, 120))
    draw_glow(image, (200, 100), (300, 200), (102, 207, 147))
    draw_glow(image, (-500, -500), (100, 100), (102, 207, 147))  # entirely off the image
    from PIL import ImageDraw
    draw = ImageDraw.Draw(image)
    draw_dashed_box(draw, (10, 10, 120, 90), (200, 200, 200))
    assert fit_text(draw, "x" * 200, match_font(16), 80).endswith("…")
    assert fit_text(draw, "short", match_font(16), 80) == "short"


def test_match_card_draws_the_round_bar_map_art_and_footer(tmp_path):
    players = [{"puuid": f"p{i}", "name": f"Player {i}", "tag": "EU", "team_id": "Red" if i < 5 else "Blue",
                "agent": {"name": "Jett"},
                "stats": {"kills": 10 + i, "deaths": 8, "assists": 4, "score": 2100 + 100 * i, "headshots": 10,
                          "bodyshots": 20, "legshots": 10, "damage": {"dealt": 1800}}} for i in range(10)]
    rounds = [{"id": index, "winning_team": "Red" if index % 3 else "Blue"} for index in range(21)]
    rounds[19]["winning_team"] = "Blue"
    detail = {"metadata": {"map": {"name": "Ascent"}, "game_length_in_ms": 1_200_000,
                           "started_at": "2026-11-01T12:00:00Z"},
              "teams": [{"team_id": "Red", "won": True, "rounds": {"won": 13, "lost": 8}},
                        {"team_id": "Blue", "won": False, "rounds": {"won": 8, "lost": 13}}],
              "players": players, "kills": [], "rounds": rounds}
    red = players[:5]
    recap = {"headline": "A win", "recap": "Player 1 played well."}
    with_bar = draw_play_result(detail, red, red, red[0], _art(tmp_path), recap, footer="Second group game")
    without = draw_play_result({**detail, "rounds": []}, red, red, red[0], None, recap)
    assert _png_size(with_bar)[1] > _png_size(without)[1]
    drawn = {**detail, "teams": [{"team_id": "Red", "won": False, "rounds": {"won": 12, "lost": 12}}]}
    assert _png_size(draw_play_result(drawn, red, red, red[0], None, recap))[0] == 1200



def test_match_card_uses_tiles_until_the_whole_squad_is_registered():
    players = [{"puuid": f"p{i}", "name": f"Player {i}", "tag": "EU", "team_id": "Red" if i < 5 else "Blue",
                "stats": {"kills": 10, "deaths": 8, "assists": 4, "score": 2100 + i, "headshots": 10,
                          "bodyshots": 20, "legshots": 10, "damage": {"dealt": 1800}}} for i in range(10)]
    detail = {"metadata": {"map": {"name": "Ascent"}}, "players": players, "kills": [], "rounds": [],
              "teams": [{"team_id": "Red", "won": True, "rounds": {"won": 13, "lost": 8}}]}
    red = players[:5]
    recap = {"headline": "A win", "recap": "Short."}
    heights = {count: _png_size(draw_play_result(detail, red[:count], red, red[0], None, recap, red[:count]))[1]
               for count in (1, 2, 3, 4, 5)}
    # Tiles come two to a row, so one and two players are the same height, as are three and four.
    assert heights[1] == heights[2] and heights[3] == heights[4] > heights[2]
    # Five players switch to one compact row each, with a heading row above them: taller than two rows of tiles.
    assert heights[5] > heights[4]

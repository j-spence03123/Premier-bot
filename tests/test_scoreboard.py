from types import SimpleNamespace
from unittest.mock import AsyncMock

import discord
from PIL import Image
from test_statistics import _match_detail

from commands.scoreboard_view import ScoreboardView
from graphics.recent_scoreboard import ROW, TEAM_HEADER
from graphics.scoreboard import draw_scoreboard
from utils.statistics import summarise_match


def test_scoreboard_renders_both_teams_with_or_without_icons():
    summary = summarise_match(_match_detail(), {"red-3"})
    plain = Image.open(draw_scoreboard(summary, {}))
    tables = sum(TEAM_HEADER + len(rows) * ROW + 22 for rows in (summary["rows"], summary["enemy_rows"]))
    strip = 78 if summary["round_results"] else 0
    assert plain.width == 1400 and plain.height == 214 + strip + 26 + tables + 8
    assert all("fd" in row for row in summary["rows"] + summary["enemy_rows"])

    icon = Image.new("RGBA", (44, 44), (255, 0, 0, 255))
    with_icons = Image.open(draw_scoreboard(summary, {("a", "agent-sova"): icon, ("t", 10): icon.resize((32, 32))}))
    assert with_icons.size == plain.size and with_icons.tobytes() != plain.tobytes()
    with_points = Image.open(draw_scoreboard({**summary, "points": 100}, {}))
    assert with_points.size == plain.size and with_points.tobytes() != plain.tobytes()


def test_scoreboard_adds_the_round_strip_when_rounds_are_known():
    summary = summarise_match(_match_detail(), {"red-3"})
    rounds = [True] * summary["rw"] + [False] * summary["rl"]
    without = Image.open(draw_scoreboard({**summary, "round_results": None}, {}))
    with_strip = Image.open(draw_scoreboard({**summary, "round_results": rounds}, {}))
    assert with_strip.height == without.height + 78


async def test_choosing_a_match_redraws_the_scoreboard_in_place():
    matches = [({}, {"won": True, "score": "13-5", "map": "Bind", "started": "2026-11-28T19:00:00Z"}),
               ({}, {"won": False, "score": "9-13", "map": "Haven", "started": None})]
    render = AsyncMock(side_effect=lambda summary, name: discord.File(__import__("io").BytesIO(b"png"), filename=name))
    view = ScoreboardView(matches, discord.Embed(title="Results"), render)
    assert [option.label for option in view.select.options] == ["WIN 13-5 on Bind", "LOSS 9-13 on Haven"]
    assert view.select.options[0].default

    interaction = SimpleNamespace(data={"values": ["1"]}, response=SimpleNamespace(defer=AsyncMock()),
                                  edit_original_response=AsyncMock())
    await view.on_select(interaction)
    assert render.await_args.args[0] is matches[1][1]
    assert [option.default for option in view.select.options] == [False, True]
    kwargs = interaction.edit_original_response.await_args.kwargs
    assert kwargs["embed"].image.url == "attachment://match1.png"

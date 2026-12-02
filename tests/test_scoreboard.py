from types import SimpleNamespace
from unittest.mock import AsyncMock

import discord
from PIL import Image
from test_statistics import _match_detail

from commands.scoreboard_view import ScoreboardView
from graphics.scoreboard import draw_scoreboard
from utils.statistics import summarise_match


def test_scoreboard_renders_both_teams_with_or_without_icons():
    summary = summarise_match(_match_detail(), {"red-3"})
    plain = Image.open(draw_scoreboard(summary, {}))
    rows = len(summary["rows"]) + len(summary["enemy_rows"])
    assert plain.width == 1000 and plain.height == 96 + 2 * 34 + rows * 44 + 2 * 12 + 8

    icon = Image.new("RGBA", (36, 36), (255, 0, 0, 255))
    with_icons = Image.open(draw_scoreboard(summary, {("a", "agent-sova"): icon, ("t", 10): icon.resize((30, 30))}))
    assert with_icons.size == plain.size and with_icons.tobytes() != plain.tobytes()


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

from types import SimpleNamespace
from unittest.mock import AsyncMock

from services.discord_helpers import build_lineup_reminder


async def test_lineup_reminder_lists_picks_and_fills_open_slots():
    week = {"map": "Haven", "label": "Week 3", "start": "2026-12-01", "end": "2026-12-07"}
    card = AsyncMock(return_value="card")
    agents = SimpleNamespace(current_week=lambda: week, load_agents=lambda: {"Haven": {"2": "Omen", "1": "Sova"}},
                             lineup_card_file=card)

    embed, picked, lineup_file = await build_lineup_reminder(
        "Queue soon", "Intro", None, agents=agents, display_name=AsyncMock(side_effect=lambda guild, uid: f"P{uid}"))

    assert picked == [1, 2] and lineup_file == "card"
    assert embed.fields[0].value == "<@1> — **Sova**\n<@2> — **Omen**"
    assert embed.footer.text == "2/5 agent picks · 3 missing"
    map_name, label, slots = card.await_args.args
    assert (map_name, label) == ("Haven", "Week 3 · Dec 1–7")
    assert [s["player"] for s in slots] == ["P1", "P2", "Open slot", "Open slot", "Open slot"]


async def test_lineup_reminder_without_a_season_has_no_card():
    agents = SimpleNamespace(current_week=lambda: None)
    embed, picked, lineup_file = await build_lineup_reminder("Queue soon", "Intro", agents=agents, display_name=AsyncMock())
    assert (picked, lineup_file) == ([], None)
    assert "No current map" in embed.fields[0].value

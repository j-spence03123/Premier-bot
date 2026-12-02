from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import discord
import pytest

from commands import agent_handlers
from services.bot_state import BotState


def make_interaction(admin=False):
    response = SimpleNamespace(send_message=AsyncMock(), defer=AsyncMock(), is_done=Mock(return_value=False))
    return SimpleNamespace(user=SimpleNamespace(id=7, mention="<@7>"), guild=object(), guild_id=1,
                           permissions=SimpleNamespace(administrator=admin), response=response,
                           followup=SimpleNamespace(send=AsyncMock()))


def message(interaction):
    call = interaction.response.send_message.await_args or interaction.followup.send.await_args
    return call.args[0] if call.args else call.kwargs.get("embed").description


@pytest.fixture
def ctx(tmp_path):
    return SimpleNamespace(
        agents=SimpleNamespace(names=AsyncMock(return_value=["Jett", "Omen"]),
                               resolve_map=lambda text: "Bind" if text.lower() in ("", "bind") else None,
                               assign=Mock(return_value=(None, 1)),
                               lineup_card_file=AsyncMock(return_value=discord.File(__import__("io").BytesIO(b"png"),
                                                                                   filename="lineup.png"))),
        state=BotState(SimpleNamespace(agents_file=tmp_path / "agents.json")),
        premier=SimpleNamespace(load_season=lambda: None),
        display_name=AsyncMock(side_effect=lambda guild, uid: f"Player{uid}"),
    )


async def test_picking_an_agent_matches_names_case_insensitively(ctx):
    interaction = make_interaction()
    await agent_handlers.agent_cmd(ctx, interaction, " jett ", "bind")
    ctx.agents.assign.assert_called_once_with("Bind", 7, "Jett", guild_id=1)
    assert message(interaction).startswith("<@7> will play **Jett** on **Bind**")


@pytest.mark.parametrize("agent, map_name, expected", [
    ("Nobody", "bind", "I don't know an agent called Nobody"),
    ("Jett", "Atlantis", "I couldn't work out the map"),
])
async def test_unknown_agents_and_maps_are_explained(ctx, agent, map_name, expected):
    interaction = make_interaction()
    await agent_handlers.agent_cmd(ctx, interaction, agent, map_name)
    assert message(interaction).startswith(expected)
    ctx.agents.assign.assert_not_called()


async def test_a_taken_agent_is_reported(ctx):
    ctx.agents.assign.return_value = ("Jett is already taken on Bind by <@8>. Pick another agent.", 1)
    interaction = make_interaction()
    await agent_handlers.agent_cmd(ctx, interaction, "Jett")
    assert message(interaction).startswith("Jett is already taken")


async def test_assignagent_is_for_administrators(ctx):
    interaction = make_interaction(admin=False)
    await agent_handlers.assignagent(ctx, interaction, SimpleNamespace(id=9, mention="<@9>"), "Omen")
    assert message(interaction) == "Only server administrators can use this command."
    admin = make_interaction(admin=True)
    await agent_handlers.assignagent(ctx, admin, SimpleNamespace(id=9, mention="<@9>"), "Omen")
    ctx.agents.assign.assert_called_once_with("Bind", 9, "Omen", guild_id=1)


async def test_lineup_shows_picks_and_open_slots(ctx):
    ctx.state.save_agents({"Bind": {"7": "Jett", "8": "Omen"}})
    interaction = make_interaction()
    await agent_handlers.lineup(ctx, interaction, "Bind")
    embed = interaction.followup.send.await_args.kwargs["embed"]
    assert "<@7> · **Jett**" in embed.description and "3 pick(s) still open" in embed.description
    slots = ctx.agents.lineup_card_file.await_args.args[2]
    assert [slot["player"] for slot in slots[:2]] == ["Player7", "Player8"] and len(slots) == 5


async def test_clearagent_removes_only_your_pick(ctx):
    ctx.state.save_agents({"Bind": {"7": "Jett", "8": "Omen"}})
    interaction = make_interaction()
    await agent_handlers.clearagent(ctx, interaction, "Bind")
    assert ctx.state.load_agents() == {"Bind": {"8": "Omen"}}
    await agent_handlers.clearagent(ctx, interaction, "Bind")
    assert message(interaction) == "You hadn't picked an agent for Bind."

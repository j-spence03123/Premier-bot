from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from discord import app_commands

from commands.matchfeed_commands import matchfeed_cmd, matchfeed_tone_cmd
from services.bot_state import BotState


@pytest.fixture
def ctx(tmp_path):
    return SimpleNamespace(state=BotState(SimpleNamespace(matchfeeds_file=tmp_path / "feeds.json")))


def admin_interaction(admin=True):
    return SimpleNamespace(guild=object(), guild_id=1, permissions=SimpleNamespace(administrator=admin),
                           response=SimpleNamespace(send_message=AsyncMock()))


def channel(channel_id):
    return SimpleNamespace(id=channel_id, mention=f"<#{channel_id}>")


async def test_a_new_feed_channel_starts_fresh_but_keeps_the_tone_and_lore(ctx):
    ctx.state.save_matchfeeds({"1": {"channel_id": 5, "seen": ["m1"], "tone": "harsh", "squad_lore": {"a": {}},
                                     "started_at": "old"}})
    await matchfeed_cmd(ctx, admin_interaction(), channel(6))
    feed = ctx.state.load_matchfeeds()["1"]
    assert feed["channel_id"] == 6 and feed["seen"] == [] and feed["started_at"] != "old"
    assert feed["tone"] == "harsh" and feed["squad_lore"] == {"a": {}}


async def test_setting_the_same_channel_keeps_what_has_been_posted(ctx):
    ctx.state.save_matchfeeds({"1": {"channel_id": 5, "seen": ["m1"], "started_at": "old"}})
    await matchfeed_cmd(ctx, admin_interaction(), channel(5))
    assert ctx.state.load_matchfeeds()["1"] == {"channel_id": 5, "seen": ["m1"], "started_at": "old"}


async def test_no_channel_turns_the_feed_off(ctx):
    ctx.state.save_matchfeeds({"1": {"channel_id": 5}, "2": {"channel_id": 9}})
    interaction = admin_interaction()
    await matchfeed_cmd(ctx, interaction, None)
    assert ctx.state.load_matchfeeds() == {"2": {"channel_id": 9}}
    assert interaction.response.send_message.await_args.args[0] == "Automatic match reports disabled for this server."


async def test_only_administrators_change_the_feed(ctx):
    interaction = admin_interaction(admin=False)
    await matchfeed_cmd(ctx, interaction, channel(5))
    await matchfeed_tone_cmd(ctx, interaction, app_commands.Choice(name="Harsh", value="harsh"))
    assert ctx.state.load_matchfeeds() == {}
    assert interaction.response.send_message.await_count == 2


async def test_tone_needs_a_feed_and_a_known_tone(ctx):
    interaction = admin_interaction()
    await matchfeed_tone_cmd(ctx, interaction, app_commands.Choice(name="Harsh", value="harsh"))
    assert interaction.response.send_message.await_args.args[0] == "Set up a match feed with /matchfeed first."

    ctx.state.save_matchfeeds({"1": {"channel_id": 5}})
    await matchfeed_tone_cmd(ctx, interaction, app_commands.Choice(name="Odd", value="nonsense"))
    assert interaction.response.send_message.await_args.args[0] == "Unknown recap tone."
    await matchfeed_tone_cmd(ctx, interaction, app_commands.Choice(name="Harsh", value="harsh"))
    assert ctx.state.load_matchfeeds()["1"]["tone"] == "harsh"

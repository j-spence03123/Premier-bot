from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from discord import app_commands

from commands.matchfeed_commands import matchfeed_cmd, matchfeed_tone_cmd, recap_cmd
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



ALICE = {"name": "Alice", "tag": "EU", "puuid": "a", "team_id": "Red"}
BOB = {"name": "Bob", "tag": "EU", "puuid": "b", "team_id": "Blue"}
LAST_POST = {"match_id": "m1", "region": "eu", "team_id": "Red", "players": [{"key": "alice#eu", "is_smurf": True}],
             "discord_names": {"alice#eu": "Al"}, "footer": "First solo game of this session",
             "content": "<@1> lost 11-13 on Bind!", "recap_context": [{"player": "Alice"}],
             "squad_context": {"games_together": 12}, "channel_id": 5, "message_id": 42}


def recap_ctx(ctx, detail=None, error=None):
    ctx.cache = SimpleNamespace(get=AsyncMock(side_effect=error, return_value=detail or {"players": [ALICE, BOB]}))
    ctx.history = SimpleNamespace(match_detail=AsyncMock())
    ctx.images = SimpleNamespace(play_match_image=AsyncMock(return_value="new card"))
    return ctx


def recap_interaction():
    return SimpleNamespace(guild=object(), guild_id=1,
                           response=SimpleNamespace(send_message=AsyncMock(), defer=AsyncMock()),
                           followup=SimpleNamespace(send=AsyncMock()))


async def test_recap_rebuilds_the_last_card_with_a_fresh_recap(ctx):
    ctx = recap_ctx(ctx)
    ctx.state.save_matchfeeds({"1": {"channel_id": 5, "tone": "kind", "last_post": LAST_POST}})
    interaction = recap_interaction()
    await recap_cmd(ctx, interaction)

    args, kwargs = ctx.images.play_match_image.await_args
    alice = {**ALICE, "is_smurf": True}
    assert args == ({"players": [ALICE, BOB]}, [alice], [ALICE], alice)
    assert kwargs == {"summary_players": [alice], "tone": "kind", "footer": "First solo game of this session",
                      "recap_context": [{"player": "Alice"}], "discord_names": {"alice#eu": "Al"},
                      "squad_context": {"games_together": 12}}
    sent = interaction.followup.send.await_args.kwargs
    assert sent["file"] == "new card" and sent["allowed_mentions"].users is False
    assert sent["content"] == "<@1> lost 11-13 on Bind!\n-# [Original post](https://discord.com/channels/1/5/42)"


async def test_recap_needs_a_feed_and_a_game_it_can_rebuild(ctx):
    ctx = recap_ctx(ctx)
    interaction = recap_interaction()
    await recap_cmd(ctx, interaction)
    assert "no match feed" in interaction.response.send_message.await_args.args[0]
    ctx.state.save_matchfeeds({"1": {"channel_id": 5, "last_post": {"channel_id": 5, "message_id": 42}}})
    await recap_cmd(ctx, interaction)  # saved before /recap could rebuild cards
    assert "no match feed game to recap yet" in interaction.response.send_message.await_args.args[0]
    ctx.images.play_match_image.assert_not_awaited()


async def test_recap_reports_a_match_it_cannot_load(ctx):
    ctx.state.save_matchfeeds({"1": {"channel_id": 5, "last_post": LAST_POST}})
    for options, reply in (({"error": RuntimeError("down")}, "Couldn't load that match right now."),
                           ({"detail": {"players": [BOB]}}, "Couldn't find the squad in that match any more.")):
        setup = recap_ctx(ctx, **options)
        interaction = recap_interaction()
        await recap_cmd(setup, interaction)
        assert interaction.followup.send.await_args.args[0].startswith(reply)
        setup.images.play_match_image.assert_not_awaited()

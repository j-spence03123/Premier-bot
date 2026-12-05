from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import discord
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


BOT_ID = 100


def message(message_id, *, author=BOT_ID, filename="match.png", content="<@1> lost 11-13 on Bind!"):
    attachment = SimpleNamespace(filename=filename, to_file=AsyncMock(return_value=f"file-{message_id}"))
    return SimpleNamespace(id=message_id, author=SimpleNamespace(id=author), attachments=[attachment],
                           content=content, jump_url=f"https://discord.com/channels/1/5/{message_id}")


def feed_channel(history=(), stored=None):
    async def history_iter(limit):
        for item in history:
            yield item

    missing = discord.NotFound(Mock(status=404), "gone")
    return SimpleNamespace(history=history_iter,
                           fetch_message=AsyncMock(return_value=stored) if stored else AsyncMock(side_effect=missing))


def recap_interaction(channel):
    client = SimpleNamespace(user=SimpleNamespace(id=BOT_ID), get_channel=Mock(return_value=channel))
    return SimpleNamespace(guild=object(), guild_id=1, client=client,
                           response=SimpleNamespace(send_message=AsyncMock(), defer=AsyncMock()),
                           followup=SimpleNamespace(send=AsyncMock()))


async def test_recap_reposts_the_remembered_card_without_pinging(ctx):
    ctx.state.save_matchfeeds({"1": {"channel_id": 5, "last_post": {"channel_id": 5, "message_id": 42}}})
    interaction = recap_interaction(feed_channel(stored=message(42)))
    await recap_cmd(ctx, interaction)
    sent = interaction.followup.send.await_args.kwargs
    assert sent["file"] == "file-42"
    assert sent["content"] == "<@1> lost 11-13 on Bind!\n-# [Original post](https://discord.com/channels/1/5/42)"
    assert sent["allowed_mentions"].users is False


async def test_recap_finds_the_bots_last_card_when_none_was_remembered_or_it_was_deleted(ctx):
    history = [message(9, author=7), message(8, filename="rank-change.png"), message(7), message(6)]
    for feed in ({"channel_id": 5}, {"channel_id": 5, "last_post": {"channel_id": 5, "message_id": 42}}):
        ctx.state.save_matchfeeds({"1": feed})
        interaction = recap_interaction(feed_channel(history))
        await recap_cmd(ctx, interaction)
        assert interaction.followup.send.await_args.kwargs["file"] == "file-7"


async def test_recap_needs_a_feed_and_a_card(ctx):
    interaction = recap_interaction(feed_channel())
    await recap_cmd(ctx, interaction)
    assert "no match feed" in interaction.response.send_message.await_args.args[0]
    ctx.state.save_matchfeeds({"1": {"channel_id": 5}})
    await recap_cmd(ctx, interaction)
    assert interaction.followup.send.await_args.args[0] == "No match card found in the match feed yet."

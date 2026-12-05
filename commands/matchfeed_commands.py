"""Automatic matchfeed command implementations."""

from datetime import datetime, timezone

import discord
from discord import app_commands

from services.discord_helpers import get_or_fetch_channel
from utils.recap_tones import TONE_LABELS, normalize_tone

CARD_FILENAME = "match.png"
HISTORY_SEARCH_LIMIT = 200  # messages searched for a card posted before /recap remembered them
NO_MENTIONS = discord.AllowedMentions.none()


async def matchfeed_cmd(ctx, interaction: discord.Interaction, channel: discord.TextChannel = None):
    if not interaction.guild or not interaction.permissions.administrator:
        return await interaction.response.send_message("Only server administrators can configure the match feed.", ephemeral=True)
    feeds = ctx.state.load_matchfeeds()
    guild_key = str(interaction.guild_id)
    existing = feeds.get(guild_key) or {}
    if channel is None:
        feeds.pop(guild_key, None)
        ctx.state.save_matchfeeds(feeds)
        return await interaction.response.send_message("Automatic match reports disabled for this server.", ephemeral=True)
    if int(existing.get("channel_id", 0)) != channel.id:
        feeds[guild_key] = {
            "channel_id": channel.id,
            "started_at": datetime.now(timezone.utc).isoformat(),
            "seen": [],
            "tone": normalize_tone(existing.get("tone")),
            "match_counts": existing.get("match_counts", {}),
            "squad_lore": existing.get("squad_lore", {}),
        }
    else:
        existing["channel_id"] = channel.id
        existing.setdefault("started_at", datetime.now(timezone.utc).isoformat())
        existing.setdefault("seen", [])
        feeds[guild_key] = existing
    ctx.state.save_matchfeeds(feeds)
    await interaction.response.send_message(
        f"Automatic match reports will post in {channel.mention} for each new competitive match involving a registered account. Same-team players are combined into one post, and rank changes are announced there too.",
        ephemeral=True,
    )


async def matchfeed_tone_cmd(ctx, interaction: discord.Interaction, tone: app_commands.Choice[str]):
    if not interaction.guild or not interaction.permissions.administrator:
        return await interaction.response.send_message("Only server administrators can configure the match feed.", ephemeral=True)
    feeds = ctx.state.load_matchfeeds()
    feed = feeds.get(str(interaction.guild_id))
    if not feed:
        return await interaction.response.send_message("Set up a match feed with /matchfeed first.", ephemeral=True)
    if tone.value not in TONE_LABELS:
        return await interaction.response.send_message("Unknown recap tone.", ephemeral=True)
    feed["tone"] = tone.value
    ctx.state.save_matchfeeds(feeds)
    await interaction.response.send_message(f"Matchfeed recap tone set to **{TONE_LABELS[tone.value]}**.", ephemeral=True)


def _card(message) -> discord.Attachment | None:
    return next((a for a in message.attachments if a.filename == CARD_FILENAME), None)


async def latest_feed_card(client, feed):
    """The feed's most recent match card message, or None.

    Uses the message the feed remembered posting, and otherwise searches the feed channel for the bot's
    last card (cards posted before the feed remembered them, or a remembered one that was deleted).
    """
    last = feed.get("last_post") or {}
    if last.get("channel_id") and last.get("message_id"):
        try:
            channel = await get_or_fetch_channel(client, int(last["channel_id"]))
            message = await channel.fetch_message(int(last["message_id"]))
            if _card(message):
                return message
        except discord.HTTPException:
            pass
    try:
        channel = await get_or_fetch_channel(client, int(feed["channel_id"]))
        async for message in channel.history(limit=HISTORY_SEARCH_LIMIT):
            if message.author.id == client.user.id and _card(message):
                return message
    except discord.HTTPException:
        return None
    return None


async def recap_cmd(ctx, interaction: discord.Interaction):
    if not interaction.guild:
        return await interaction.response.send_message("Use /recap in a server.", ephemeral=True)
    feed = ctx.state.load_matchfeeds().get(str(interaction.guild_id))
    if not feed:
        return await interaction.response.send_message(
            "This server has no match feed yet. An administrator can set one up with /matchfeed.", ephemeral=True)
    await interaction.response.defer()
    message = await latest_feed_card(interaction.client, feed)
    if message is None:
        return await interaction.followup.send("No match card found in the match feed yet.")
    card = await _card(message).to_file()
    content = f"{message.content}\n-# [Original post]({message.jump_url})".strip()
    await interaction.followup.send(content=content, file=card, allowed_mentions=NO_MENTIONS)

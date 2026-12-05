"""Automatic matchfeed command implementations."""

import logging
from datetime import datetime, timezone

import discord
from discord import app_commands

from services.errors import is_unexpected
from services.match_history import cached_match_detail
from utils.recap_tones import TONE_LABELS, normalize_tone
from utils.riot_id import riot_key

logger = logging.getLogger(__name__)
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



async def recap_cmd(ctx, interaction: discord.Interaction):
    """Rebuild the feed's most recent match card with a freshly written recap."""
    if not interaction.guild:
        return await interaction.response.send_message("Use /recap in a server.", ephemeral=True)
    feed = ctx.state.load_matchfeeds().get(str(interaction.guild_id))
    if not feed:
        return await interaction.response.send_message(
            "This server has no match feed yet. An administrator can set one up with /matchfeed.", ephemeral=True)
    last = feed.get("last_post") or {}
    if not last.get("match_id"):
        return await interaction.response.send_message(
            "There's no match feed game to recap yet. /recap works from the next game the feed posts.",
            ephemeral=True)
    await interaction.response.defer()
    try:
        detail = await cached_match_detail(ctx.cache.get, ctx.history.match_detail, last["match_id"],
                                           last.get("region"))
    except Exception as exc:
        logger.warning("Could not load match %s for /recap: %s", last["match_id"], exc, exc_info=is_unexpected(exc))
        return await interaction.followup.send("Couldn't load that match right now. Try again in a minute.")
    by_key = {riot_key(p): p for p in (detail or {}).get("players") or []}
    players = [{**by_key[row["key"]], "is_smurf": row.get("is_smurf", False)}
               for row in last.get("players") or [] if row.get("key") in by_key]
    if not players:
        return await interaction.followup.send("Couldn't find the squad in that match any more.")
    team_id = str(last.get("team_id"))
    card = await ctx.images.play_match_image(
        detail, players, [p for p in detail["players"] if str(p.get("team_id")) == team_id], players[0],
        summary_players=players, tone=normalize_tone(feed.get("tone")), footer=last.get("footer"),
        recap_context=last.get("recap_context"), discord_names=last.get("discord_names") or {},
        squad_context=last.get("squad_context"))
    content = last.get("content") or ""
    if last.get("channel_id") and last.get("message_id"):
        link = f"https://discord.com/channels/{interaction.guild_id}/{last['channel_id']}/{last['message_id']}"
        content = f"{content}\n-# [Original post]({link})".strip()
    await interaction.followup.send(content=content or None, file=card, allowed_mentions=NO_MENTIONS)

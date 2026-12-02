"""Automatic matchfeed command implementations."""

from datetime import datetime, timezone

import discord
from discord import app_commands

from utils.recap_tones import TONE_LABELS, normalize_tone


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

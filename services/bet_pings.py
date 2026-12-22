"""Tells players in the match feed channel when someone bets on their next game on the website."""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any

import discord

from services.discord_helpers import get_or_fetch_channel
from services.feed_bets import safe_name
from website.gambling_odds import phrase
from website.gambling_state import GamblingStore

if TYPE_CHECKING:
    from app import App

logger = logging.getLogger(__name__)

PING_WINDOW = timedelta(hours=1)  # an older bet is no longer news, say after the bot was down
MAX_BETS = 10                     # per message; the rest go out in the next one


def ping_message(bets: list[dict[str, Any]]) -> str:
    return "\n".join(["🎲 **New bets**"] + [
        f"**{safe_name(bet['bettor'])}** bet {bet['stake']} on <@{bet['player_id']}> "
        f"{phrase(bet['market'], bet['line'])} at {bet['odds'] / 100:.2f}" for bet in bets])


async def ping_new_bets(client: discord.Client, app: App) -> None:
    """Post the bets placed since the last look, pinging only the players they're on. A bet is marked once its post
    is out, so one Discord couldn't take is tried again."""
    settings = app.settings
    path = Path(settings.gambling_file)
    if not settings.site_guild_id or not path.exists():
        return
    feed = app.state.load_matchfeeds().get(str(settings.site_guild_id))
    if not feed:
        return
    store, loop = GamblingStore(path), asyncio.get_running_loop()
    since = (datetime.now(timezone.utc) - PING_WINDOW).strftime("%Y-%m-%dT%H:%M:%S")
    bets = await loop.run_in_executor(None, store.unannounced_bets, since, MAX_BETS)
    if not bets:
        return
    players = [discord.Object(id=int(user)) for user in dict.fromkeys(bet["player_id"] for bet in bets)]
    try:
        channel = await get_or_fetch_channel(client, int(feed["channel_id"]))
        await channel.send(ping_message(bets), allowed_mentions=discord.AllowedMentions(
            users=players, roles=False, everyone=False))
    except (discord.Forbidden, discord.NotFound) as exc:  # trying again won't help
        logger.warning("Can't post new bets in the match feed channel: %s", exc)
    except discord.HTTPException as exc:
        logger.warning("Could not post new bets, will try again: %s", exc)
        return
    await loop.run_in_executor(None, store.mark_announced, [bet["id"] for bet in bets])

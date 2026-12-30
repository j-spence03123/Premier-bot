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
from website.gambling_odds import acca_name, phrase
from website.gambling_state import GamblingStore

if TYPE_CHECKING:
    from app import App

logger = logging.getLogger(__name__)

PING_WINDOW = timedelta(hours=1)  # an older bet is no longer news, say after the bot was down
MAX_BETS = 10                     # per message; the rest go out in the next one
MAX_CHARS = 1900                  # Discord takes 2000


def bet_line(bet: dict[str, Any]) -> str:
    return (f"**{safe_name(bet['bettor'])}** bet {bet['stake']} on <@{bet['player_id']}> "
            f"{phrase(bet['market'], bet['line'])} at {bet['odds'] / 100:.2f}")


def acca_line(acca: dict[str, Any]) -> str:
    """Everything picked on a player goes together, and whoever placed the acca isn't pinged for backing themselves."""
    players: dict[str, list[dict[str, Any]]] = {}
    for pick in acca["picks"]:
        players.setdefault(pick["player_id"], []).append(pick)
    picks = [(f"**{safe_name(same[0]['player_name'])}**" if user == acca["discord_id"] else f"<@{user}>") + " "
             + " and ".join(phrase(pick["market"], pick["line"]) for pick in same) for user, same in players.items()]
    name = acca_name(len(acca["picks"]))
    return (f"🎟️ **{safe_name(acca['bettor'])}** bet {acca['stake']} on {'an' if name[0] == '8' else 'a'} {name} "
            f"at {acca['odds'] / 100:.2f}: {', '.join(picks)}")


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
    accas = await loop.run_in_executor(None, store.unannounced_accas, since, MAX_BETS)
    if not bets and not accas:
        return
    lines = ["🎲 **New bets**"]
    posted: tuple[list[int], list[int]] = [], []
    users: dict[str, None] = {}
    for kind, item, line in [(0, bet, bet_line(bet)) for bet in bets] + [(1, acca, acca_line(acca)) for acca in accas]:
        room = MAX_CHARS - sum(map(len, lines)) - len(lines)
        if len(lines) > 1 and (len(lines) > MAX_BETS or len(line) > room):
            break
        if len(line) > room:  # the first line always goes out, or it would hold up every one after it
            line = line[:room - 1].rsplit(" ", 1)[0] + "…"
        lines.append(line)
        posted[kind].append(item["id"])
        users.update(dict.fromkeys(pick["player_id"] for pick in item.get("picks", [item])
                                   if pick["player_id"] != item["discord_id"]))
    try:
        channel = await get_or_fetch_channel(client, int(feed["channel_id"]))
        await channel.send("\n".join(lines), allowed_mentions=discord.AllowedMentions(
            users=[discord.Object(id=int(user)) for user in users], roles=False, everyone=False))
    except (discord.Forbidden, discord.NotFound) as exc:  # trying again won't help
        logger.warning("Can't post new bets in the match feed channel: %s", exc)
    except discord.HTTPException as exc:
        logger.warning("Could not post new bets, will try again: %s", exc)
        return
    await loop.run_in_executor(None, store.mark_announced, *posted)

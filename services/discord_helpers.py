"""Discord member names, channel lookups and the queue reminder embed."""
import asyncio
from collections.abc import Awaitable, Callable, Iterable
from typing import Any

import discord

from services.agents import pick_storage_key
from utils.formatting import fmt_range


async def get_or_fetch_channel(client: discord.Client, channel_id: int) -> Any:
    """A channel from the client's cache, or fetched from Discord (which raises discord.HTTPException on failure)."""
    return client.get_channel(channel_id) or await client.fetch_channel(channel_id)


async def find_guild_members(guild: discord.Guild, user_ids: Iterable[int], *,
                             concurrency: int = 5) -> dict[int, discord.Member]:
    """The members of ``guild`` among ``user_ids``, by ID. Users who aren't in the server are left out.

    Used by /registeredusers and the website sync so both list the same people. Raises discord.HTTPException
    when Discord can't be asked, so a caller never mistakes an outage for everyone having left.
    """
    slots = asyncio.Semaphore(concurrency)

    async def find(user_id: int) -> discord.Member | None:
        cached = guild.get_member(user_id)
        if cached is not None:
            return cached
        async with slots:
            try:
                return await guild.fetch_member(user_id)
            except discord.NotFound:
                return None

    ids = list(dict.fromkeys(user_ids))
    found = await asyncio.gather(*(find(user_id) for user_id in ids))
    return {user_id: member for user_id, member in zip(ids, found) if member is not None}


async def discord_display_name(guild: discord.Guild | None, user_id: int, *, client: discord.Client) -> str:
    member: discord.Member | discord.User | None = guild.get_member(user_id) if guild else None
    member = member or client.get_user(user_id)
    if member:
        return member.display_name
    if guild:
        try:
            return (await guild.fetch_member(user_id)).display_name
        except discord.DiscordException:
            pass
    return 'Former server member'

async def build_lineup_reminder(title: str, intro: str, guild: discord.Guild | None = None, *, agents: Any,
                                display_name: Callable[..., Awaitable[str]]) -> tuple[Any, list[int], Any]:
    """(embed, picked user IDs, lineup card file) for this week's map, or no card when there is no season."""
    embed = discord.Embed(title=title, description=intro, colour=16729685)
    week = agents.current_week()
    if not week:
        embed.add_field(name='Lineup', value='No current map is available in season.json.', inline=False)
        return (embed, [], None)
    map_name = week['map']
    data = agents.load_agents()
    picks = data.get(pick_storage_key(data, map_name, week, guild.id if guild else None), {})
    picked_user_ids = []
    slots = []
    for user_id, agent in sorted(picks.items(), key=lambda item: str(item[0])):
        try:
            uid = int(user_id)
        except (TypeError, ValueError):
            continue
        picked_user_ids.append(uid)
        player_name = await display_name(guild, uid)
        slots.append({'player': player_name, 'agent': agent, 'riot': ''})
    picked_count = len(slots)
    while len(slots) < 5:
        slots.append({'player': 'Open slot', 'agent': None, 'riot': 'Waiting for an agent pick'})
    missing = max(0, 5 - picked_count)
    embed.set_footer(text=f'{picked_count}/5 agent picks · {missing} missing')
    week_label = f"{week['label']} · {fmt_range(week['start'], week['end'])}"
    lineup_file = await agents.lineup_card_file(map_name, week_label, slots)
    embed.set_image(url='attachment://lineup.png')
    return (embed, picked_user_ids, lineup_file)

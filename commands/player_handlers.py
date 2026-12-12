"""Account registration, /rank and /player. Each handler takes the CommandContext first."""
from __future__ import annotations

import asyncio
import logging
from collections import Counter
from datetime import datetime, timezone

import discord

from commands.errors import log_command_error
from config import REGIONS
from graphics.player_history import render_player_history
from graphics.rank_profile import draw_rank_profile
from services.account_registry import MAX_SMURFS, iter_linked_accounts, matching_account, select_linked_account
from services.discord_helpers import find_guild_members
from services.errors import is_unexpected
from services.valorant_api import is_not_found, mmr_history_path, mmr_path, stored_matches_path
from utils.riot_id import riot_key, split_riot_id
from utils.stored_matches import parse_stored

logger = logging.getLogger(__name__)

NO_PLAYER = "Give a name and tag (or Name#TAG), mention a member who has registered, or use /register to link your own account."

async def register(ctx, interaction, riot_id, region=''):
    await register_account(ctx, interaction, interaction.user, riot_id, region)

async def register_user(ctx, interaction, member, riot_id, region=''):
    if not interaction.guild or not interaction.permissions.administrator:
        return await interaction.response.send_message('Only server administrators can use this command.', ephemeral=True)
    await register_account(ctx, interaction, member, riot_id, region)

def _registration_error(accounts, user_id, requested, smurf, is_self=True):
    main = accounts.get(user_id)
    if smurf and not main:
        return ('Link your main VALORANT account with /register first.' if is_self else
                'This member needs a main VALORANT account linked with /register or /registeruser first.')
    for owner, account, is_smurf in iter_linked_accounts(accounts):
        if not matching_account(requested, account):
            continue
        if owner != user_id:
            return 'That VALORANT account is already registered to another user.'
        if smurf or is_smurf:
            return ('You already have that VALORANT account registered.' if is_self else
                    'This member already has that VALORANT account registered.')
    if smurf and len(main.get("smurfs", [])) >= MAX_SMURFS:
        subject = 'You can' if is_self else 'This member can'
        return f'{subject} link up to {MAX_SMURFS} smurfs. The account owner can remove one with /unregister.'
    return None


async def register_account(ctx, interaction, target, riot_id, region, *, smurf=False):
    await interaction.response.defer(ephemeral=True)
    parts = split_riot_id(riot_id)
    if not parts:
        return await interaction.followup.send('Enter your Riot ID as Name#TAG, including the #.')
    name, tag = parts
    user_id = str(target.id)
    is_self = target.id == interaction.user.id
    accounts = ctx.state.load_accounts()
    main = accounts.get(user_id) or {}
    default_region = (main.get("region") or ctx.settings.affinity) if smurf else ctx.settings.affinity
    reg = region.lower() if region.lower() in REGIONS else default_region
    requested = {'name': name, 'tag': tag, 'region': reg}
    if error := _registration_error(accounts, user_id, requested, smurf, is_self):
        return await interaction.followup.send(error)
    data = None
    try:
        data = await ctx.api.cached(mmr_path(reg, name, tag), 300)
    except Exception as e:
        if is_not_found(e):
            return await interaction.followup.send(f"Couldn't find {name}#{tag} in {reg}. Check the spelling and region.")
        log_command_error(f"Riot ID check for {name}#{tag}", e)
        if smurf:
            return await interaction.followup.send("Couldn't verify that Riot ID right now. Try again in a moment.")
    resolved = (data.get('account') or {}) if isinstance(data, dict) else {}
    if not isinstance(resolved, dict):
        resolved = {}
    requested['name'] = resolved.get('name') or name
    requested['tag'] = resolved.get('tag') or tag
    if resolved.get('puuid'):
        requested['puuid'] = resolved['puuid']
    accounts = ctx.state.load_accounts()
    if error := _registration_error(accounts, user_id, requested, smurf, is_self):
        return await interaction.followup.send(error)
    previous = accounts.get(user_id)
    if smurf:
        requested["registered_at"] = datetime.now(timezone.utc).isoformat()
        smurfs = [*previous.get("smurfs", []), requested]
        accounts[user_id] = {**previous, "smurfs": smurfs}
        ctx.state.save_accounts(accounts)
        message = f"Registered **{requested['name']}#{requested['tag']}** ({reg}) as smurf {len(smurfs)} of {MAX_SMURFS}"
        message += "." if is_self else f" for <@{target.id}>."
        return await interaction.followup.send(message, allowed_mentions=discord.AllowedMentions.none())
    previous_time = previous.get('registered_at') if isinstance(previous, dict) and matching_account(previous, requested) else None
    requested['registered_at'] = previous_time or datetime.now(timezone.utc).isoformat()
    if previous and previous.get("smurfs"):
        requested["smurfs"] = previous["smurfs"]
    accounts[user_id] = requested
    ctx.state.save_accounts(accounts)
    tier = ((data or {}).get('current') or {}).get('tier') or {} if isinstance(data, dict) else {}
    msg = f'Registered **{name}#{tag}** ({reg})'
    msg += '.' if is_self else f' for {target.display_name}.'
    if tier.get('name'):
        msg += f" Current rank: {tier['name']}."
    msg += '\nNow /rank and /player work without typing your name.' if is_self else '\nThey can now use /rank and /player without typing their name.'
    await interaction.followup.send(msg)

def _unlink(accounts, user_id, riot_id):
    """Remove one smurf (by Riot ID) or the whole registration. Returns what was removed, or None if nothing matched:
    "smurf", "all" (main and smurfs) or "main" (a main without smurfs)."""
    main = accounts.get(user_id)
    if main is None:
        return None
    if riot_id.strip():
        target = riot_id.strip().casefold()
        smurfs = main.get("smurfs", [])
        remaining = [account for account in smurfs if riot_key(account) != target]
        if len(remaining) == len(smurfs):
            return None
        accounts[user_id] = {**main, "smurfs": remaining}
        return "smurf"
    accounts.pop(user_id)
    return "all" if main.get("smurfs") else "main"


async def unregister(ctx, interaction, riot_id=""):
    accounts = ctx.state.load_accounts()
    user_id = str(interaction.user.id)
    if user_id not in accounts:
        return await interaction.response.send_message("You don't have an account registered.", ephemeral=True)
    removed = _unlink(accounts, user_id, riot_id)
    if removed is None:
        return await interaction.response.send_message(
            "That Riot ID isn't one of your registered smurfs. Use /accounts to check.", ephemeral=True,
        )
    ctx.state.save_accounts(accounts)
    message = {"smurf": "Your smurf was unlinked.", "all": "Your main account and registered smurfs were unlinked.",
               "main": "Your account was unlinked."}[removed]
    await interaction.response.send_message(message, ephemeral=True)


async def deregister(ctx, interaction, member, riot_id=""):
    """Administrators: unlink another user's accounts, or one of their smurfs."""
    if not interaction.guild or not interaction.permissions.administrator:
        return await interaction.response.send_message('Only server administrators can use this command.', ephemeral=True)
    accounts = ctx.state.load_accounts()
    user_id = str(member.id)
    mention = f"<@{member.id}>"
    if user_id not in accounts:
        return await interaction.response.send_message(f"{mention} doesn't have an account registered.", ephemeral=True,
                                                       allowed_mentions=discord.AllowedMentions.none())
    smurf = riot_id.strip()
    removed = _unlink(accounts, user_id, riot_id)
    if removed is None:
        return await interaction.response.send_message(
            f"{smurf} isn't one of {mention}'s registered smurfs. Use /registeredusers to check.", ephemeral=True,
            allowed_mentions=discord.AllowedMentions.none(),
        )
    ctx.state.save_accounts(accounts)
    message = {"smurf": f"Unlinked the smurf {smurf} from {mention}.",
               "all": f"Unlinked {mention}'s main account and registered smurfs.",
               "main": f"Unlinked {mention}'s account."}[removed]
    logger.info("%s deregistered %s (%s)", interaction.user.id, member.id, smurf or "all accounts")
    await interaction.response.send_message(message, ephemeral=True, allowed_mentions=discord.AllowedMentions.none())

async def accounts_cmd(ctx, interaction):
    accounts = ctx.state.load_accounts()
    if not accounts:
        return await interaction.response.send_message('Nobody has registered yet. Use /register.')
    lines = []
    slots = Counter()
    for uid, account, smurf in iter_linked_accounts(accounts):
        label = "Main"
        if smurf:
            slots[uid] += 1
            label = f"Smurf {slots[uid]}"
        lines.append(f"<@{uid}> → {account['name']}#{account['tag']} ({account.get('region', '')}) · {label}")
    await interaction.response.send_message('\n'.join(lines)[:1900], allowed_mentions=discord.AllowedMentions.none())


async def registered_users(ctx, interaction, member=None):
    guild = interaction.guild
    if not guild:
        return await interaction.response.send_message("Use /registeredusers in a server.", ephemeral=True)
    await interaction.response.defer(ephemeral=True)
    accounts_by_user = {}
    for uid, account, smurf in iter_linked_accounts(ctx.state.load_accounts()):
        if uid.isdecimal() and (member is None or uid == str(member.id)):
            accounts_by_user.setdefault(int(uid), []).append((account, smurf))

    try:
        members = [member] if member else list((await find_guild_members(guild, accounts_by_user)).values())
    except discord.HTTPException:
        return await interaction.followup.send("Couldn't check the server member list. Try again in a moment.", ephemeral=True)
    registered = sorted((person for person in members if person and person.id in accounts_by_user),
                        key=lambda person: person.display_name.casefold())
    if not registered:
        message = ("That member has no linked VALORANT accounts." if member else
                   "No members of this server have linked VALORANT accounts yet.")
        return await interaction.followup.send(message, ephemeral=True)

    page = "**Registered VALORANT accounts**"
    for person in registered:
        lines = [f"<@{person.id}>"]
        slot = 0
        for account, smurf in accounts_by_user[person.id]:
            if smurf:
                slot += 1
            label = f"Smurf {slot}" if smurf else "Main"
            riot_id = discord.utils.escape_markdown(f"{account['name']}#{account['tag']}"[:100])
            region = account.get("region")
            lines.append(f"• **{label}** · {riot_id}" + (f" ({region})" if region else ""))
        block = "\n".join(lines)
        if len(page) + len(block) + 2 > 1900:
            await interaction.followup.send(page, ephemeral=True, allowed_mentions=discord.AllowedMentions.none())
            page = block
        else:
            page += "\n\n" + block
    await interaction.followup.send(page, ephemeral=True, allowed_mentions=discord.AllowedMentions.none())


def _profile_account(ctx, caller, member, name, tag, region, account_slot):
    if account_slot == "Main" or name or tag:
        return ctx.accounts.resolve_player(caller, member, name, tag, region)
    account = select_linked_account(ctx.state.load_accounts().get(str((member or caller).id)), account_slot)
    if account:
        return account["name"], account["tag"], region or account.get("region") or ""
    return None


async def rank_cmd(ctx, interaction, name='', tag='', region='', member=None, *, account_slot="Main"):
    await interaction.response.defer()
    if member and (not ctx.state.load_accounts().get(str(member.id))):
        return await interaction.followup.send(f'{member.display_name} has not linked a Valorant account yet. They can use /register first.')
    who = _profile_account(ctx, interaction.user, member, name, tag, region, account_slot)
    if not who:
        return await interaction.followup.send(NO_PLAYER if account_slot == "Main" else f"No account is linked in {account_slot}.")
    name, tag, region = who
    reg = region.lower() if region.lower() in REGIONS else ctx.settings.affinity
    try:
        d = await ctx.api.cached(mmr_path(reg, name, tag), 300)
    except Exception as e:
        log_command_error("/rank", e)
        return await interaction.followup.send(f"Couldn't fetch rank: {str(e)[:300]}")
    cur, peak = (d.get('current') or {}, d.get('peak') or {})
    try:
        icons = (await ctx.assets.icon_maps()).get('tiers', {})
    except Exception as exc:
        logger.warning("Rank icon catalog unavailable: %s", exc, exc_info=is_unexpected(exc))
        icons = {}
    current_id = (cur.get('tier') or {}).get('id')
    peak_id = (peak.get('tier') or {}).get('id')
    current_icon, peak_icon = await asyncio.gather(
        ctx.assets.icon_img(icons.get(str(current_id)), 132), ctx.assets.icon_img(icons.get(str(peak_id)), 132))
    loop = asyncio.get_running_loop()
    image = await loop.run_in_executor(None, draw_rank_profile, f'{name}#{tag}', cur, peak, current_icon, peak_icon, d)
    await interaction.followup.send(file=discord.File(image, filename='rank.png'))

def add_rr_changes(rows, history):
    """Set ``rr`` on each row whose match appears in the MMR history (the RR gained or lost in that game)."""
    changes = {}
    for entry in history if isinstance(history, list) else []:
        if isinstance(entry, dict) and entry.get("match_id") and type(entry.get("mmr_change_to_last_game")) is int:
            changes[str(entry["match_id"])] = entry["mmr_change_to_last_game"]
    for row in rows:
        if row.get("id") and str(row["id"]) in changes:
            row["rr"] = changes[str(row["id"])]
    return rows


async def player_cmd(ctx, interaction, name='', tag='', mode=None, region='', member=None, *, account_slot="Main"):
    await interaction.response.defer()
    if member and (not ctx.state.load_accounts().get(str(member.id))):
        return await interaction.followup.send(f'{member.display_name} has not linked a Valorant account yet. They can use /register first.')
    who = _profile_account(ctx, interaction.user, member, name, tag, region, account_slot)
    if not who:
        return await interaction.followup.send(NO_PLAYER if account_slot == "Main" else f"No account is linked in {account_slot}.")
    name, tag, region = who
    reg = region.lower() if region.lower() in REGIONS else ctx.settings.affinity
    mode_value = mode.value if mode else 'competitive'
    try:
        data = await ctx.api.cached(stored_matches_path(reg, name, tag), 300, mode=mode_value, size=10)
    except Exception as e:
        log_command_error("/player", e)
        return await interaction.followup.send(f"Couldn't fetch matches: {str(e)[:300]}")
    rows = sorted(({**parse_stored(m), 'id': (m.get('meta') or {}).get('id')} for m in data or []),
                  key=lambda r: r['started'] or '', reverse=True)
    if not rows:
        return await interaction.followup.send(f'No {mode_value} matches found for {name}#{tag}.')
    try:
        mmr = await ctx.api.cached(mmr_path(reg, name, tag), 300)
    except Exception as exc:
        logger.warning("Player rank unavailable: %s", exc, exc_info=is_unexpected(exc))
        mmr = None
    if mode_value == 'competitive':
        try:
            history = await ctx.api.cached(mmr_history_path(reg, name, tag), 300)
        except Exception as exc:
            logger.warning("Player RR history unavailable: %s", exc, exc_info=is_unexpected(exc))
            history = None
        add_rr_changes(rows, history)
    try:
        catalog = await ctx.assets.icon_maps()
    except Exception as exc:
        logger.warning("Player history agent catalog unavailable: %s", exc, exc_info=is_unexpected(exc))
        catalog = {}
    by_name = {agent_name.casefold(): agent_id for agent_id, agent_name in catalog.get('agent_names', {}).items()}
    icon_urls = {}
    for row in rows:
        key = (row.get('agent_id') or row.get('agent') or '').casefold()
        agent_id = row.get('agent_id') or by_name.get((row.get('agent') or '').casefold())
        url = catalog.get('agents', {}).get(agent_id)
        if not url and agent_id:
            url = f'https://media.valorant-api.com/agents/{agent_id}/displayicon.png'
        if key and url:
            icon_urls[key] = url
    # Rank at the time of each match, keyed "tier:<id>" next to the agent icons.
    for row in rows:
        tier_url = catalog.get('tiers', {}).get(str(row.get('tier')))
        if row.get('tier') and tier_url:
            icon_urls[f"tier:{row['tier']}"] = tier_url
    loaded = await asyncio.gather(*(ctx.assets.icon_img(url, 68) for url in icon_urls.values()))
    icons = dict(zip(icon_urls, loaded))
    tier_id = (((mmr or {}).get('current') or {}).get('tier') or {}).get('id')
    rank_icon = await ctx.assets.icon_img(catalog.get('tiers', {}).get(str(tier_id)), 96)
    loop = asyncio.get_running_loop()
    image = await loop.run_in_executor(None, render_player_history, name, tag, mode_value, rows, icons, mmr, rank_icon)
    await interaction.followup.send(file=discord.File(image, filename='player-history.png'))

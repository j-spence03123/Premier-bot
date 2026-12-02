"""Premier schedule, results and scouting. Each handler takes the CommandContext first."""
from __future__ import annotations

import asyncio
import json
import logging
import time
from datetime import datetime, timedelta, timezone
from urllib.parse import quote
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import discord

from commands.errors import log_command_error
from commands.scoreboard_view import ScoreboardView
from services.agents import pick_storage_key
from services.errors import is_unexpected
from services.valorant_api import is_not_found
from utils.formatting import discord_timestamp, parse_time
from utils.premier_seasons import extract_premier_seasons

logger = logging.getLogger(__name__)

async def schedule(ctx, interaction):
    await interaction.response.defer()
    season = ctx.premier.load_season()
    if not season:
        return await interaction.followup.send('No season schedule is configured.')
    today = datetime.now(timezone.utc).date().isoformat()
    guild_id = interaction.guild_id if interaction.guild else None
    card = await ctx.premier.schedule_card_file(season, today, picks=current_week_picks(ctx, season, today, guild_id),
                                                queue=queue_chips(ctx.state.load_queue_schedules().get(str(guild_id))))
    await interaction.followup.send(file=card)


def current_week_picks(ctx, season, today, guild_id):
    """Agent names picked for the first week that isn't over, or None when there is no such week."""
    week = next((week for week in season.get('weeks', []) if week.get('end', '') >= today
                 and 'playoff' not in str(week.get('map', '')).casefold()), None)
    if not week:
        return None
    try:
        data = ctx.agents.load_agents()
    except Exception as exc:
        logger.warning("Agent picks unavailable for the schedule: %s", exc, exc_info=is_unexpected(exc))
        return None
    return list(data.get(pick_storage_key(data, week['map'], week, guild_id), {}).values())


def queue_chips(config):
    """(["WED 19:00", ...], "UK time") from a server's queue schedule, or None when it has none."""
    try:
        days = [('MON', 'TUE', 'WED', 'THU', 'FRI', 'SAT', 'SUN')[day] for day in config['days']]
        zone = config['timezone']
        clock = config['time']
    except (KeyError, IndexError, TypeError):
        return None
    label = 'UK time' if zone in ('Europe/London', 'GB') else f'{zone} time'
    return [f'{day} {clock}' for day in days], label

async def setschedule(ctx, interaction, days='', local_time='', timezone_name='', channel=None):
    if not interaction.guild:
        return await interaction.response.send_message('Use this command in a server.', ephemeral=True)
    if not interaction.permissions.administrator:
        return await interaction.response.send_message('Only server administrators can set the schedule.', ephemeral=True)
    supplied = (days.strip(), local_time.strip(), timezone_name.strip())
    if any(supplied) and (not all(supplied)):
        return await interaction.response.send_message('For reminders, provide days, local_time, and timezone_name together.', ephemeral=True)
    if not all(supplied):
        return await interaction.response.send_message('Provide days, local_time, and timezone_name together to configure queue reminders.', ephemeral=True)
    if all(supplied):
        weekdays = ('Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday')
        day_lookup = {name.casefold(): i for i, name in enumerate(weekdays)}
        day_lookup.update({name[:3].casefold(): i for i, name in enumerate(weekdays)})
        try:
            zone = ZoneInfo(timezone_name.strip())
        except (ZoneInfoNotFoundError, ValueError):
            return await interaction.response.send_message("I don't recognize that IANA time zone.", ephemeral=True)
        try:
            parsed_time = datetime.strptime(local_time.strip(), '%H:%M').time()
        except ValueError:
            return await interaction.response.send_message('Use 24-hour HH:MM for local_time, such as 20:00.', ephemeral=True)
        day_values = []
        for raw_day in days.split(','):
            day = day_lookup.get(raw_day.strip().casefold())
            if day is None:
                return await interaction.response.send_message('Use weekday names separated by commas.', ephemeral=True)
            if day not in day_values:
                day_values.append(day)
        if not day_values:
            return await interaction.response.send_message('Add at least one queue day.', ephemeral=True)
        target = channel or (interaction.channel if isinstance(interaction.channel, discord.TextChannel) else None)
        if target is None:
            return await interaction.response.send_message('Choose a text channel for reminders.', ephemeral=True)
        configs = ctx.state.load_queue_schedules()
        configs[str(interaction.guild_id)] = {'days': sorted(day_values), 'time': parsed_time.strftime('%H:%M'), 'timezone': zone.key, 'channel_id': target.id, 'last_reminder_date': None}
        ctx.state.save_queue_schedules(configs)
    day_names = ', '.join(weekdays[d] for d in sorted(set(day_values)))
    await interaction.response.send_message(f"Reminders set for {day_names} at {parsed_time.strftime('%H:%M')} {zone.key} in {target.mention}, 30 minutes before queue.", ephemeral=True)

async def testreminder(ctx, interaction, channel=None):
    if not interaction.guild:
        return await interaction.response.send_message('Use this command in a server.', ephemeral=True)
    if not interaction.permissions.administrator:
        return await interaction.response.send_message('Only server administrators can test reminders.', ephemeral=True)
    config = ctx.state.load_queue_schedules().get(str(interaction.guild_id))
    target = channel
    if target is None and config:
        target = interaction.guild.get_channel(int(config.get('channel_id', 0)))
    if target is None:
        return await interaction.response.send_message('No reminder channel is configured. Set one with /setschedule, or choose a channel for this test.', ephemeral=True)
    label = 'Test queue reminder'
    if config:
        try:
            zone = ZoneInfo(config['timezone'])
            hour, minute = map(int, config['time'].split(':'))
            days = ', '.join(('Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun')[d] for d in config['days'])
            label = f'Test reminder · {days} at {hour:02d}:{minute:02d} {zone.key}'
        except (KeyError, ValueError, ZoneInfoNotFoundError):
            pass
    await interaction.response.defer(ephemeral=True)
    embed, picked_user_ids, lineup_file = await ctx.build_lineup_reminder(label, 'This is a test reminder.', interaction.guild)
    mentions = ' '.join(f'<@{uid}>' for uid in picked_user_ids)
    content = 'Test queue reminder. Players with agent picks:' + (f' {mentions}' if mentions else ' Nobody has picked an agent yet.')
    send_args = {'content': content, 'embed': embed, 'allowed_mentions': discord.AllowedMentions(users=[discord.Object(id=uid) for uid in picked_user_ids])}
    if lineup_file:
        send_args['file'] = lineup_file
    await target.send(**send_args)
    await interaction.followup.send(f'Test reminder posted in {target.mention}.', ephemeral=True)

def with_points(match, summary):
    """The summary with the Premier points the match was worth, when the history entry has them."""
    if "points_after" not in match:
        return summary
    return {**summary, "points": (match.get("points_after") or 0) - (match.get("points_before") or 0)}


async def results(ctx, interaction, days=7):
    await interaction.response.defer()
    try:
        cutoff = datetime.now(timezone.utc) - timedelta(days=days)
        recent = [m for m in await ctx.history.history() if (parse_time(m.get('started_at')) or cutoff) >= cutoff]
        if not recent:
            return await interaction.followup.send(f'No Premier matches in the last {days} days.')
        pairs = await ctx.premier.load_summaries(recent[:10])
    except Exception as e:
        log_command_error("/results", e)
        return await interaction.followup.send(f"Couldn't fetch results: {e}")
    embed = discord.Embed(title=f"{ctx.settings.team_name or 'Premier'} results, last {days} days", colour=16729685)
    wins = 0
    for m, s in pairs:
        if 'error' in s:
            embed.add_field(name='Match', value=f"Couldn't load details: {s['error'][:100]}", inline=False)
            continue
        wins += s['won']
        top = s['rows'][0] if s['rows'] else None
        delta = (m.get('points_after', 0) or 0) - (m.get('points_before', 0) or 0)
        embed.add_field(name=f"{('WIN' if s['won'] else 'LOSS')} {s['score']} on {s['map']}", value=f"{discord_timestamp(s['started'])}" + (f'\nPoints: {delta:+d}' if 'points_after' in m else '') + (f"\nTop: {top['name']} ({top['agent']}) {top['k']}/{top['d']}/{top['a']}, ACS {top['acs']}" if top else ''), inline=False)
    embed.set_footer(text=f'{wins}W - {len(pairs) - wins}L')
    good = [(m, with_points(m, s)) for m, s in pairs if 'error' not in s]
    if not good:
        return await interaction.followup.send(embed=embed)
    file = await ctx.premier.render_scoreboard(good[0][1], 'latest.png')
    embed.set_image(url='attachment://latest.png')
    view = ScoreboardView(good, embed, ctx.premier.render_scoreboard) if len(good) > 1 else discord.utils.MISSING
    await interaction.followup.send(embed=embed, file=file, view=view)

async def mapresults(ctx, interaction, map_name, limit=3):
    await interaction.response.defer()
    try:
        pairs = await ctx.premier.load_summaries((await ctx.history.history())[:25])
    except Exception as e:
        log_command_error("/mapresults", e)
        return await interaction.followup.send(f"Couldn't fetch results: {e}")
    on_map = [(m, with_points(m, s)) for m, s in pairs if 'error' not in s and s['map'].lower() == map_name.lower()]
    if not on_map:
        return await interaction.followup.send(f'No recent Premier matches found on {map_name}.')
    wins = sum((s['won'] for _, s in on_map))
    embeds = [discord.Embed(title=f"{on_map[0][1]['map']}: {wins}W - {len(on_map) - wins}L", description=f'{len(on_map)} recent matches on this map', colour=16729685)]
    files = []
    for i, (_, s) in enumerate(on_map[:max(1, min(limit, 5))]):
        e = discord.Embed(title=f"{('WIN' if s['won'] else 'LOSS')} {s['score']}", colour=3066993 if s['won'] else 15158332)
        files.append(await ctx.premier.render_scoreboard(s, f'm{i}.png'))
        e.set_image(url=f'attachment://m{i}.png')
        embeds.append(e)
    await interaction.followup.send(embeds=embeds, files=files)

async def findteam(ctx, interaction, riot_name, riot_tag):
    await interaction.response.defer(ephemeral=True)
    try:
        data = await ctx.api.get(f'/valorant/v2/premier/players/{ctx.settings.affinity}/{quote(riot_name)}/{quote(riot_tag)}')
        await interaction.followup.send(f'```json\n{json.dumps(data, indent=1)[:1800]}\n```')
    except Exception as e:
        log_command_error("/findteam", e)
        await interaction.followup.send(str(e)[:1800])

async def scout(ctx, interaction, team_name, team_tag, acts=1):
    await interaction.response.defer()
    team_name, team_tag = (team_name.strip(), team_tag.strip())
    if not team_name or not team_tag:
        return await interaction.followup.send('Provide both the Premier team name and tag.')
    team_endpoint = f'/valorant/v1/premier/{quote(team_name)}/{quote(team_tag)}'
    team_v2_endpoint = f'/valorant/v2/premier/teams/{ctx.settings.affinity}/{quote(team_name)}/{quote(team_tag)}'
    try:
        try:
            team = await ctx.api.cached(team_v2_endpoint, 86400)
        except Exception as exc:
            logger.info("Premier v2 team lookup failed for %s#%s (%s); trying v1", team_name, team_tag, exc, exc_info=is_unexpected(exc))
            team = await ctx.api.cached(team_endpoint, 86400)
        premier_season_data = await ctx.api.cached(f'/valorant/v1/premier/seasons/{ctx.settings.affinity}', 86400)
        act_list = await ctx.assets.acts()
    except Exception as exc:
        log_command_error("/scout", exc)
        return await interaction.followup.send(f"Couldn't look up **{team_name}#{team_tag}**: {str(exc)[:300]}")
    selected_acts = act_list[:acts]
    if not selected_acts:
        return await interaction.followup.send("Couldn't find current or past VALORANT acts from the VALORANT API.")
    premier_seasons = extract_premier_seasons(premier_season_data)
    if not premier_seasons:
        return await interaction.followup.send("Couldn't read Premier match history seasons from HenrikDev.")
    premier_seasons = premier_seasons[:min(len(premier_seasons), max(2, int(acts) * 2))]
    team_id = team.get('id') or team.get('team_id')
    team_members_data = team.get('member') or team.get('members') or []
    member_keys = set()
    for player in team_members_data:
        if player.get('puuid'):
            member_keys.add(player['puuid'].lower())
        if player.get('name'):
            member_keys.add(f"{player['name']}#{player.get('tag', '')}".lower())

    async def season_history(season):
        cache_key = f"scout-history:{ctx.settings.affinity}:{team_name.casefold()}#{team_tag.casefold()}:{season['id']}"

        async def fetch_history():
            try:
                data = await ctx.api.get(team_endpoint + '/history', season=season['id'])
                return data.get('league_matches', []) if isinstance(data, dict) else data
            except Exception as exc:
                if is_not_found(exc):  # the team didn't play Premier that season
                    return []
                logger.warning("Scout history lookup failed for season %s: %s", season['id'], exc,
                               exc_info=is_unexpected(exc))
                return []
        return await ctx.cache.get(cache_key, 86400, fetch_history)
    history_lists = await asyncio.gather(*(season_history(season) for season in premier_seasons))
    act_windows = [(act['start'], act['end']) for act in selected_acts]
    match_records = {}
    for season_matches in history_lists:
        for match in season_matches if isinstance(season_matches, list) else []:
            match_id = match.get('id') or match.get('match_id') or (match.get('meta') or {}).get('id')
            if not match_id:
                continue
            started = parse_time(match.get('started_at') or (match.get('meta') or {}).get('started_at'))
            if started:
                if started.tzinfo is None:
                    started = started.replace(tzinfo=timezone.utc)
                if not any((start <= started <= end for start, end in act_windows)):
                    continue
            match_records.setdefault(str(match_id), match)
    matches = list(match_records.values())
    if not matches:
        act_names = ', '.join(act['name'] for act in selected_acts)
        return await interaction.followup.send(f'No Premier matches found for **{team_name}#{team_tag}** during {act_names}.')
    detail_gate = asyncio.Semaphore(1)

    async def summarize_match(match):
        match_id = match.get('id') or match.get('match_id') or (match.get('meta') or {}).get('id')
        if not match_id:
            return None
        try:
            cache_key = f'scoutmatch:{match_id}'
            hit = ctx.cache.peek(cache_key)
            is_fresh = hit and (hit.get('ttl') is None or time.time() - hit['t'] < hit['ttl'])
            if is_fresh:
                detail = await ctx.cache.get(cache_key, None, lambda: ctx.history.match_detail(match_id))
            else:
                async with detail_gate:
                    await asyncio.sleep(1.25)
                    detail = await ctx.cache.get(cache_key, None, lambda: ctx.history.match_detail(match_id))
            summary = ctx.premier.summarise(detail, member_keys, team_id, team_name, team_tag)
            if not summary['rows']:
                return None
            started = parse_time(summary.get('started'))
            if not started:
                return None
            if started.tzinfo is None:
                started = started.replace(tzinfo=timezone.utc)
            if not any((start <= started <= end for start, end in act_windows)):
                return None
            return summary
        except Exception as exc:
            logger.warning("Scout match %s failed: %s", match_id, exc, exc_info=is_unexpected(exc))
            return None
    summaries = await asyncio.gather(*(summarize_match(match) for match in matches))
    summaries = [item for item in summaries if item]
    if not summaries:
        return await interaction.followup.send(f"Found **{team_name}#{team_tag}**, but couldn't match its Premier history to detailed match data in the selected acts.")
    maps = {}
    wins = 0
    for summary in summaries:
        won = summary['won']
        wins += int(won)
        record = maps.setdefault(summary['map'], {'wins': 0, 'losses': 0, 'agents': {}})
        record['wins' if won else 'losses'] += 1
        for row in summary['rows']:
            agent = row.get('agent') or 'Unknown'
            if agent != '?':
                record['agents'][agent] = record['agents'].get(agent, 0) + 1
    total = len(summaries)
    act_names = ', '.join(act['name'] for act in selected_acts)
    embed = discord.Embed(title=f'Premier scout · {team_name}#{team_tag}', description=f'**Record:** {wins}W–{total - wins}L · **Win rate:** {wins / total:.0%}\nBased on {total} detailed matches across {len(selected_acts)} VALORANT act(s): {act_names}.', colour=16729685)
    for map_name, record in sorted(maps.items(), key=lambda item: item[0].casefold()):
        picks = sorted(record['agents'].items(), key=lambda item: (-item[1], item[0].casefold()))
        pick_text = ', '.join((f'{agent} ×{count}' for agent, count in picks)) or 'No agent data'
        embed.add_field(name=f"{map_name} · {record['wins']}W–{record['losses']}L", value=f'Agent picks: {pick_text}'[:1024], inline=False)
    embed.set_footer(text='Agent pick counts are pooled across players and matches on each map.')
    await interaction.followup.send(embed=embed)

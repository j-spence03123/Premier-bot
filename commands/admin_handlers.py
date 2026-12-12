"""Administration and troubleshooting commands. Each handler takes the CommandContext first."""
from __future__ import annotations

import asyncio
import json
from datetime import datetime, timezone

import discord

from commands.errors import log_command_error
from graphics.help_card import render_help_card
from services.matchfeed import format_match_footer
from utils.recap_tones import normalize_tone

HELP_SECTIONS = [
    ("Premier", ["schedule", "results", "mapresults", "scout", "agent", "lineup", "clearagent", "playbook"]),
    ("Players", ["register", "registersmurf", "unregister", "registeredusers", "accounts", "rank", "player", "recent", "recap"]),
    ("Server managers", ["registeruser", "deregister", "assignagent", "createplaybook", "importlineup", "importplaybook", "setschedule", "matchfeed", "matchfeed_tone", "squadlore", "testreminder", "testmatchcard", "testrankcard", "weeklyrecap", "testweeklyrecap", "clearcache"]),
    ("Troubleshooting", ["findteam", "debug"]),
]


async def clearcache(ctx, interaction):
    ctx.cache.clear_expiring()
    await interaction.response.send_message('Cleared. Match summaries stay cached.', ephemeral=True)

async def test_match_card(ctx, interaction):
    if not interaction.guild or not interaction.permissions.administrator:
        return await interaction.response.send_message('Only server administrators can use this command.', ephemeral=True)
    await interaction.response.defer(ephemeral=True)
    now = datetime.now(timezone.utc)
    player1 = {'puuid': 'test-player1-puuid', 'name': 'Player', 'tag': 'TEST', 'team_id': 'Red', 'agent': {'id': 'dade69b4-4f5a-8528-247b-219e5a1facd6', 'name': 'Fade'}, 'stats': {'kills': 14, 'deaths': 17, 'assists': 11, 'score': 6963, 'headshots': 49, 'bodyshots': 106, 'legshots': 12}}
    player2 = {'puuid': 'test-player2-puuid', 'name': 'Player2', 'tag': 'TEST', 'team_id': 'Red', 'agent': {'id': '22697a3d-45bf-8dd7-4fec-84a9e28c69d7', 'name': 'Chamber'}, 'stats': {'kills': 7, 'deaths': 18, 'assists': 7, 'score': 3927, 'headshots': 18, 'bodyshots': 74, 'legshots': 6}}
    blue = {'puuid': 'test-opponent-puuid', 'name': 'Opponent', 'tag': 'TEST', 'team_id': 'Blue', 'agent': {'id': '707eab51-4836-f488-046a-cda6bf494859', 'name': 'Viper'}, 'stats': {'kills': 19, 'deaths': 10, 'assists': 5, 'score': 6540, 'headshots': 44, 'bodyshots': 83, 'legshots': 10}}
    kills = []
    for round_number in range(1, 22):
        killer = player1 if round_number % 2 else player2
        if round_number == 11:
            killers = [player2, player2, player2, player2, player1]
        else:
            killers = [killer, blue, player1 if killer is player2 else player2]
        for kill_index, player in enumerate(killers):
            victim = blue if player['team_id'] == 'Red' else player1 if kill_index % 2 else player2
            weapon = 'Operator' if player is player2 and round_number == 11 else 'Sheriff' if round_number == 1 else 'Vandal'
            kills.append({'round': round_number, 'time_in_round_in_ms': 1000 + kill_index * 2500, 'killer': {'puuid': player['puuid']}, 'victim': {'puuid': victim['puuid']}, 'weapon': {'name': weapon, 'type': 'Weapon'}})
    detail = {'metadata': {'map': {'id': '224b0a95-48b9-f703-1bd8-67aca101a61f', 'name': 'Abyss'}, 'started_at': now.isoformat(), 'game_length_in_ms': 44 * 60 * 1000}, 'teams': [{'team_id': 'Red', 'won': False, 'rounds': {'won': 8, 'lost': 13}, 'premier_roster': {'name': 'Queue'}}, {'team_id': 'Blue', 'won': True, 'rounds': {'won': 13, 'lost': 8}, 'premier_roster': {'name': 'Opponents'}}], 'players': [player1, player2, blue], 'kills': kills,
              'rounds': [{'id': number, 'winning_team': 'Red' if result == 'W' else 'Blue'} for number, result in enumerate('WLWLLWWLLWLLLWLLWLLWL', start=1)]}
    feed = ctx.state.load_matchfeeds().get(str(interaction.guild_id)) or {}
    tone = normalize_tone(feed.get('tone'))
    card = await ctx.images.play_match_image(detail, [player1, player2], [player1, player2], player1, summary_players=[player1, player2], tone=tone,
                                  footer=format_match_footer(1, 2),
                                  discord_names={"player#test": "Player", "player2#test": "Player2"})
    await interaction.followup.send(file=card, ephemeral=True)

async def test_rank_card(ctx, interaction, scenario):
    if not interaction.guild or not interaction.permissions.administrator:
        return await interaction.response.send_message('Only server administrators can use this command.', ephemeral=True)
    await interaction.response.defer(ephemeral=True)
    previews = {'subrank': (15, 'Platinum 1', 16, 'Platinum 2', 'up'), 'promotion': (17, 'Platinum 3', 18, 'Diamond 1', 'up'), 'derank': (18, 'Diamond 1', 17, 'Platinum 3', 'down')}
    from_id, from_name, to_id, to_name, direction = previews[scenario.value]
    from_rr, to_rr, rr_change = (0, 80, -20) if direction == 'down' else (90, 15, 25)
    context = {'subrank': 'After a 13–8 win on Bind', 'promotion': 'After a 13–8 win on Bind  ·  First time in Diamond this act', 'derank': 'After an 8–13 loss on Lotus'}[scenario.value]
    card = await ctx.images.rank_change_image(interaction.user.display_name, from_id, from_name, to_id, to_name, direction, from_rr, to_rr, rr_change, context=context)
    direction_text = 'ranked up' if direction == 'up' else 'deranked'
    await interaction.followup.send(content=f'{interaction.user.mention} {direction_text}!', file=card, ephemeral=True)

async def weekly_recap_preview(ctx, interaction, *, previous=False):
    if not interaction.guild or not interaction.permissions.administrator:
        return await interaction.response.send_message('Only server administrators can use this command.', ephemeral=True)
    await interaction.response.defer(ephemeral=True, thinking=True)
    try:
        card = await ctx.preview_weekly_recap(interaction.guild, previous=previous)
    except Exception as exc:
        log_command_error("Weekly recap preview", exc)
        return await interaction.followup.send(f"Couldn't build the weekly recap: {exc}", ephemeral=True)
    message = ('Test preview of last week\'s recap. Nothing was posted to the match feed.' if previous else
               'Preview of this week so far. The full recap posts in the match feed channel every Sunday at 20:00 UK time.')
    await interaction.followup.send(message, file=card, ephemeral=True)

async def help_cmd(ctx, interaction):
    await interaction.response.defer(ephemeral=True)
    listed = {n for _, names in HELP_SECTIONS for n in names}
    sections = list(HELP_SECTIONS) + [('Other', [c.name for c in ctx.tree.get_commands() if c.name not in listed])]
    content = []
    for title, names in sections:
        lines = []
        for n in names:
            cmd = ctx.tree.get_command(n)
            if not cmd:
                continue
            commands = cmd.commands if isinstance(cmd, discord.app_commands.Group) else (cmd,)
            for command in commands:
                params = ' '.join(f'<{p.display_name}>' if p.required else f'[{p.display_name}]'
                                  for p in command.parameters)
                lines.append((f"/{command.qualified_name}{(' ' + params if params else '')}", command.description))
        if lines:
            content.append((title, lines))
    loop = asyncio.get_running_loop()
    image = await loop.run_in_executor(None, render_help_card, content)
    await interaction.followup.send(file=discord.File(image, filename='help.png'), ephemeral=True)

async def debug(ctx, interaction, what):
    await interaction.response.defer(ephemeral=True)
    try:
        data = await ctx.api.cached(f'/valorant/v1/premier/seasons/{ctx.settings.affinity}', 3600) if what.value == 'schedule' else (await ctx.history.history())[:2]
        await interaction.followup.send(f'```json\n{json.dumps(data, indent=1)[:1800]}\n```')
    except Exception as e:
        log_command_error("/debug", e)
        await interaction.followup.send(str(e))

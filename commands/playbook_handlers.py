"""Open the playbook browser and editor. Each handler takes the CommandContext first."""
from __future__ import annotations

import discord

from commands.playbook_admin import PlaybookAdminView
from commands.playbook_views import PlaybookView
from services.json_store import JsonStoreError


async def playbook(ctx, interaction, map_name=''):
    await interaction.response.defer()
    try:
        maps = await ctx.playbook_cards.menu_maps()
        picked = ctx.playbook_cards.find_map(maps, map_name)
        if map_name and (not picked):
            return await interaction.followup.send('Map not found. Choose a map from the menu.', ephemeral=True)
        view = PlaybookView(ctx.playbooks, maps, interaction.user.id, picked, ctx.playbook_cards.strategy_file)
        view.message = await interaction.followup.send(embed=view.embed(), view=view, allowed_mentions=discord.AllowedMentions.none(), wait=True)
    except JsonStoreError as exc:
        await interaction.followup.send(f'Playbook unavailable: {exc}', ephemeral=True)

async def createplaybook(ctx, interaction, map_name=''):
    if not interaction.guild or not interaction.permissions.administrator:
        return await interaction.response.send_message('Only server administrators can use this command.', ephemeral=True)
    await interaction.response.defer(ephemeral=True)
    try:
        maps = await ctx.playbook_cards.menu_maps()
        picked = ctx.playbook_cards.find_map(maps, map_name)
        if map_name and (not picked):
            return await interaction.followup.send('Map not found. Choose a map from the menu.', ephemeral=True)
        view = PlaybookAdminView(ctx.playbooks, maps, interaction.user.id, picked)
        view.message = await interaction.followup.send(embed=view.embed(), view=view, ephemeral=True, allowed_mentions=discord.AllowedMentions.none(), wait=True)
    except JsonStoreError as exc:
        await interaction.followup.send(f'Playbook unavailable: {exc}', ephemeral=True)

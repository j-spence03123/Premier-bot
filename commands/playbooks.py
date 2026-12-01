"""Discord slash commands for playbooks."""
import discord
from discord import app_commands
from discord.ext import commands

from commands import playbook_handlers
from commands.autocomplete import choices
from commands.context import CommandContext


class PlaybooksCog(commands.Cog):
    def __init__(self, runtime: CommandContext):
        self.runtime = runtime

    @app_commands.command(name='playbook', description='Browse strategies by map and side')
    @app_commands.describe(map_name='Optional map to open first')
    async def playbook(self, interaction: discord.Interaction, map_name: str=''):
        return await playbook_handlers.playbook(self.runtime, interaction, map_name)

    @app_commands.command(name='createplaybook', description='Create, edit or delete playbook strategies (administrators only)')
    @app_commands.default_permissions(administrator=True)
    @app_commands.describe(map_name='Optional map')
    async def createplaybook(self, interaction: discord.Interaction, map_name: str=''):
        return await playbook_handlers.createplaybook(self.runtime, interaction, map_name)

    @playbook.autocomplete("map_name")
    @createplaybook.autocomplete("map_name")
    async def playbook_map_autocomplete(self, interaction: discord.Interaction, current: str):
        return choices(await self.runtime.playbook_cards.menu_maps(), current)

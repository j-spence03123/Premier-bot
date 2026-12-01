"""Discord slash commands for agents."""
import discord
from discord import app_commands
from discord.ext import commands

from commands import agent_handlers
from commands.autocomplete import choices
from commands.context import CommandContext


class AgentsCog(commands.Cog):
    def __init__(self, runtime: CommandContext):
        self.runtime = runtime

    @app_commands.command(name='agent', description='Pick your agent for a Premier map')
    @app_commands.describe(agent_name="The agent you'll play", map_name='Map (default: the current or next map)')
    async def agent_cmd(self, interaction: discord.Interaction, agent_name: str, map_name: str=''):
        return await agent_handlers.agent_cmd(self.runtime, interaction, agent_name, map_name)

    @app_commands.command(name='assignagent', description='Assign an agent to a player (administrators only)')
    @app_commands.default_permissions(administrator=True)
    @app_commands.describe(user='Player to assign', agent_name='Agent to assign', map_name='Map (default: the current or next map)')
    async def assignagent(self, interaction: discord.Interaction, user: discord.Member, agent_name: str, map_name: str=''):
        return await agent_handlers.assignagent(self.runtime, interaction, user, agent_name, map_name)

    @app_commands.command(name='lineup', description='See the team lineup and agent icons for a map')
    @app_commands.describe(map_name='Map (default: the current or next map)', week='Week label or start date from /schedule')
    async def lineup(self, interaction: discord.Interaction, map_name: str='', week: str=''):
        return await agent_handlers.lineup(self.runtime, interaction, map_name, week)

    @app_commands.command(name='clearagent', description='Remove your agent pick for a map')
    @app_commands.describe(map_name='Map (default: the current or next map)')
    async def clearagent(self, interaction: discord.Interaction, map_name: str=''):
        return await agent_handlers.clearagent(self.runtime, interaction, map_name)

    @agent_cmd.autocomplete("agent_name")
    @assignagent.autocomplete("agent_name")
    async def agent_autocomplete(self, interaction: discord.Interaction, current: str):
        return choices(await self.runtime.agents.names(), current)

    @agent_cmd.autocomplete("map_name")
    @assignagent.autocomplete("map_name")
    @lineup.autocomplete("map_name")
    @clearagent.autocomplete("map_name")
    async def map_autocomplete(self, interaction: discord.Interaction, current: str):
        return choices(self.runtime.premier.season_maps(), current)

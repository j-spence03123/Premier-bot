"""Discord slash commands for administration."""
import discord
from discord import app_commands
from discord.ext import commands
from commands.context import CommandContext

from commands import admin_handlers
from commands import sheet_import
from commands import premier_handlers

class AdministrationCog(commands.Cog):
    def __init__(self, runtime: CommandContext):
        self.runtime = runtime

    @app_commands.command(name='importlineup', description='Import all scheduled Premier lineups from a Google Sheet')
    @app_commands.default_permissions(administrator=True)
    @app_commands.describe(sheet='Google Sheets tab link')
    async def import_lineup(self, interaction: discord.Interaction, sheet: str):
        return await sheet_import.import_lineup(self.runtime, interaction, sheet)

    @app_commands.command(name='importplaybook', description='Import strategies from a Google Sheet')
    @app_commands.default_permissions(administrator=True)
    @app_commands.describe(sheet='Google Sheets sharing link (leave blank to see the template)')
    async def import_playbook(self, interaction: discord.Interaction, sheet: str = ""):
        return await sheet_import.import_playbook(self.runtime, interaction, sheet)

    @app_commands.command(name='clearcache', description='Force fresh data on the next command')
    @app_commands.default_permissions(manage_guild=True)
    async def clearcache(self, interaction: discord.Interaction):
        return await admin_handlers.clearcache(self.runtime, interaction)

    @app_commands.command(name='testreminder', description='Post a test queue reminder showing agent picks and mentioning picked players (administrators only)')
    @app_commands.default_permissions(administrator=True)
    @app_commands.describe(channel='Where to post the test reminder (defaults to the configured reminder channel)')
    async def testreminder(self, interaction: discord.Interaction, channel: discord.TextChannel=None):
        return await premier_handlers.testreminder(self.runtime, interaction, channel)

    @app_commands.command(name='testplaycard', description='Preview a sample play-session match card (administrators only)')
    @app_commands.default_permissions(administrator=True)
    async def test_play_card(self, interaction: discord.Interaction):
        return await admin_handlers.test_play_card(self.runtime, interaction)

    @app_commands.command(name='testrankcard', description='Preview a rank change image (administrators only)')
    @app_commands.default_permissions(administrator=True)
    @app_commands.describe(scenario='Choose a subrank promotion, full-rank promotion, or derank preview')
    @app_commands.choices(scenario=[app_commands.Choice(name='Subrank promotion: Platinum 1 → Platinum 2', value='subrank'), app_commands.Choice(name='Full promotion: Platinum 3 → Diamond 1', value='promotion'), app_commands.Choice(name='Derank: Diamond 1 → Platinum 3', value='derank')])
    async def test_rank_card(self, interaction: discord.Interaction, scenario: app_commands.Choice[str]):
        return await admin_handlers.test_rank_card(self.runtime, interaction, scenario)

    @app_commands.command(name='weeklyrecap', description='Preview this week\'s recap so far (posts automatically Sundays 20:00 UK)')
    @app_commands.default_permissions(administrator=True)
    async def weekly_recap(self, interaction: discord.Interaction):
        return await admin_handlers.weekly_recap_preview(self.runtime, interaction)

    @app_commands.command(name='testweeklyrecap', description='Preview last week\'s recap without posting it (administrators only)')
    @app_commands.default_permissions(administrator=True)
    async def test_weekly_recap(self, interaction: discord.Interaction):
        return await admin_handlers.weekly_recap_preview(self.runtime, interaction, previous=True)

    @app_commands.command(name='help', description='List all commands')
    async def help_cmd(self, interaction: discord.Interaction):
        return await admin_handlers.help_cmd(self.runtime, interaction)

    @app_commands.command(name='debug', description='Dump raw API data (to check field names)')
    @app_commands.choices(what=[app_commands.Choice(name='schedule', value='schedule'), app_commands.Choice(name='history', value='history')])
    async def debug(self, interaction: discord.Interaction, what: app_commands.Choice[str]):
        return await admin_handlers.debug(self.runtime, interaction, what)

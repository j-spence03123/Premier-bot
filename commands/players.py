"""Discord slash commands for players."""
import discord
from discord import app_commands
from discord.ext import commands
from commands.context import CommandContext
from config import REGIONS

from commands import player_handlers
from graphics.player_history import render_player_history
from services.account_registry import AccountSlot
from utils.riot_id import split_riot_id
from utils.stored_matches import parse_stored

class PlayersCog(commands.Cog):
    def __init__(self, runtime: CommandContext):
        self.runtime = runtime

    async def register_account(self, interaction, target, riot_id, region, *, smurf=False):
        return await player_handlers.register_account(
            interaction, target, riot_id, region, AFFINITY=self.runtime.settings.affinity, REGIONS=REGIONS,
            cached_api=self.runtime.api.cached, load_accounts=self.runtime.state.load_accounts,
            save_accounts=self.runtime.state.save_accounts, split_riot_id=split_riot_id, smurf=smurf)

    @app_commands.command(name='register', description='Link your Valorant account to your Discord user')
    @app_commands.describe(riot_id='Your Riot ID, like Name#TAG', region="eu, na, ap, kr, latam or br (default: your team's)")
    async def register(self, interaction: discord.Interaction, riot_id: str, region: str=''):
        return await player_handlers.register(interaction, riot_id, region, register_account=self.register_account)

    @app_commands.command(name='registersmurf', description='Link an alternate VALORANT account (up to two)')
    @app_commands.describe(
        riot_id='Riot ID for the smurf, like Name#TAG',
        region='Region (defaults to the linked main account region)',
        member='Link a smurf for this member (administrators only)',
    )
    async def registersmurf(self, interaction: discord.Interaction, riot_id: str, region: str='',
                            member: discord.Member=None):
        target = member or interaction.user
        if target.id != interaction.user.id and (not interaction.guild or not interaction.permissions.administrator):
            return await interaction.response.send_message(
                'Only server administrators can register a smurf for someone else.', ephemeral=True,
            )
        return await self.register_account(interaction, target, riot_id, region, smurf=True)

    @app_commands.command(name='registeruser', description='Link a Valorant account to another server member (administrators only)')
    @app_commands.default_permissions(administrator=True)
    @app_commands.describe(member='Server member to register', riot_id='Riot ID, like Name#TAG', region="eu, na, ap, kr, latam or br (default: your team's)")
    async def register_user(self, interaction: discord.Interaction, member: discord.Member, riot_id: str, region: str=''):
        return await player_handlers.register_user(interaction, member, riot_id, region, register_account=self.register_account)

    @app_commands.command(name='unregister', description='Unlink all your accounts or remove a specific smurf')
    @app_commands.describe(riot_id='Riot ID of the smurf to remove (leave blank to unlink all)')
    async def unregister(self, interaction: discord.Interaction, riot_id: str=''):
        return await player_handlers.unregister(interaction, riot_id, load_accounts=self.runtime.state.load_accounts, save_accounts=self.runtime.state.save_accounts)

    @app_commands.command(name='accounts', description='Show registered Valorant accounts')
    async def accounts_cmd(self, interaction: discord.Interaction):
        return await player_handlers.accounts_cmd(interaction, load_accounts=self.runtime.state.load_accounts)

    @app_commands.command(name='registeredusers', description='See the VALORANT accounts linked by members of this server')
    @app_commands.guild_only()
    @app_commands.describe(member='Show accounts for just this member')
    async def registered_users(self, interaction: discord.Interaction, member: discord.Member=None):
        return await player_handlers.registered_users(interaction, member, load_accounts=self.runtime.state.load_accounts)

    @app_commands.command(name='rank', description='Current and peak rank for a Riot ID, you, or a member with a linked account')
    @app_commands.describe(name='Riot name, or Name#TAG', tag='Tag (after the #)', region='eu, na, ap, kr, latam or br', member='Select or @mention a member', account='Linked account to use when no Riot ID is entered')
    async def rank_cmd(self, interaction: discord.Interaction, name: str='', tag: str='', region: str='', member: discord.Member=None, account: AccountSlot="Main"):
        return await player_handlers.rank_cmd(interaction, name, tag, region, member, AFFINITY=self.runtime.settings.affinity, NO_PLAYER=player_handlers.NO_PLAYER, REGIONS=REGIONS, cached_api=self.runtime.api.cached, icon_maps=self.runtime.assets.icon_maps, icon_img=self.runtime.assets.icon_img, load_accounts=self.runtime.state.load_accounts, resolve_player=self.runtime.accounts.resolve_player, account_slot=account)

    @app_commands.command(name='player', description='Recent matches and averages for a Riot ID, you, or a member with a linked account')
    @app_commands.describe(name='Riot name, or Name#TAG', tag='Tag (after the #)', mode='Game mode (default competitive)', region='eu, na, ap, kr, latam or br', member='Select or @mention a member', account='Linked account to use when no Riot ID is entered')
    @app_commands.choices(mode=[app_commands.Choice(name='Competitive', value='competitive'), app_commands.Choice(name='Unrated', value='unrated'), app_commands.Choice(name='Premier', value='premier')])
    async def player_cmd(self, interaction: discord.Interaction, name: str='', tag: str='', mode: app_commands.Choice[str]=None, region: str='', member: discord.Member=None, account: AccountSlot="Main"):
        return await player_handlers.player_cmd(interaction, name, tag, mode, region, member, AFFINITY=self.runtime.settings.affinity, NO_PLAYER=player_handlers.NO_PLAYER, REGIONS=REGIONS, cached_api=self.runtime.api.cached, icon_img=self.runtime.assets.icon_img, icon_maps=self.runtime.assets.icon_maps, load_accounts=self.runtime.state.load_accounts, parse_stored=parse_stored, render_player_history=render_player_history, resolve_player=self.runtime.accounts.resolve_player, account_slot=account)

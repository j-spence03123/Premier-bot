"""Discord slash commands for matches."""
import discord
from discord import app_commands
from discord.ext import commands
from commands.autocomplete import choices
from commands.context import CommandContext
from utils.recap_tones import TONE_LABELS

from commands import matchfeed_commands
from commands import premier_handlers
from commands import squad_lore
from commands.scoreboard_view import ScoreboardView
from commands.recent import recent_command, recent_scoreboard_view
from services.account_registry import AccountSlot
from services.squad_lore import TRIGGERS
from utils.formatting import discord_timestamp, parse_time

class MatchesCog(commands.Cog):
    lore = app_commands.Group(name="squadlore", description="Manage the squad's match recap callbacks",
                              default_permissions=discord.Permissions(administrator=True), guild_only=True)

    def __init__(self, runtime: CommandContext):
        self.runtime = runtime

    async def recent_scoreboard_view(self, detail, target):
        assets = self.runtime.assets
        return await recent_scoreboard_view(detail, target, map_background_path=assets.map_background_path,
                                            icon_maps=assets.icon_maps, icon_img=assets.icon_img)

    @app_commands.command(name='results', description='Premier results from the past week')
    @app_commands.describe(days='How many days back (default 7)')
    async def results(self, interaction: discord.Interaction, days: int=7):
        return await premier_handlers.results(interaction, days, ScoreboardView=lambda matches, embed: ScoreboardView(matches, embed, self.runtime.premier.render_scoreboard), TEAM_NAME=self.runtime.settings.team_name, history=self.runtime.history.history, load_summaries=self.runtime.premier.load_summaries, parse_time=parse_time, render_scoreboard=self.runtime.premier.render_scoreboard, ts=discord_timestamp)

    @app_commands.command(name='mapresults', description='Results and player stats on a specific map')
    @app_commands.describe(map_name='e.g. Ascent', limit='How many recent matches to show (max 5)')
    async def mapresults(self, interaction: discord.Interaction, map_name: str, limit: int=3):
        return await premier_handlers.mapresults(interaction, map_name, limit, history=self.runtime.history.history, load_summaries=self.runtime.premier.load_summaries, render_scoreboard=self.runtime.premier.render_scoreboard)

    @app_commands.command(name='play', description='Start or stop tracking a Valorant queue session')
    @app_commands.describe(action='Start tracking or stop your active session', players='Optional queued players, as @mentions')
    @app_commands.choices(action=[app_commands.Choice(name='Start', value='start'), app_commands.Choice(name='Stop', value='stop')])
    async def play_cmd(self, interaction: discord.Interaction, action: app_commands.Choice[str], players: str=''):
        return await matchfeed_commands.play_cmd(interaction, action, players, load_accounts=self.runtime.state.load_accounts, load_play_sessions=self.runtime.state.load_play_sessions, save_play_sessions=self.runtime.state.save_play_sessions)

    @app_commands.command(name='matchfeed', description="Set this server's automatic Valorant match and rank report channel")
    @app_commands.default_permissions(administrator=True)
    @app_commands.describe(channel='Channel for match reports; leave blank to disable')
    async def matchfeed_cmd(self, interaction: discord.Interaction, channel: discord.TextChannel=None):
        return await matchfeed_commands.matchfeed_cmd(interaction, channel, load_matchfeeds=self.runtime.state.load_matchfeeds, save_matchfeeds=self.runtime.state.save_matchfeeds)

    @app_commands.command(name='matchfeed_tone', description="Set the tone of this server's matchfeed recaps")
    @app_commands.default_permissions(administrator=True)
    @app_commands.describe(tone='How the matchfeed recap should describe performances')
    @app_commands.choices(tone=[app_commands.Choice(name=label, value=value) for value, label in TONE_LABELS.items()])
    async def matchfeed_tone_cmd(self, interaction: discord.Interaction, tone: app_commands.Choice[str]):
        return await matchfeed_commands.matchfeed_tone_cmd(interaction, tone, load_matchfeeds=self.runtime.state.load_matchfeeds, save_matchfeeds=self.runtime.state.save_matchfeeds)

    @lore.command(name="set", description="Save or update a nickname or inside joke")
    @app_commands.describe(label="The exact nickname or phrase to use", trigger="What has to happen in the match",
                           player="Optional player this callback belongs to", map_name="Optional map filter",
                           nickname="Mark this as the selected player's nickname")
    @app_commands.choices(trigger=[app_commands.Choice(name=label, value=key) for key, label in TRIGGERS.items()])
    async def set_lore(self, interaction: discord.Interaction, label: str, trigger: app_commands.Choice[str],
                       player: discord.Member = None, map_name: str = "", nickname: bool = False):
        return await squad_lore.set_entry(interaction, label, trigger.value, player, map_name, nickname,
                                         load_matchfeeds=self.runtime.state.load_matchfeeds,
                                         save_matchfeeds=self.runtime.state.save_matchfeeds)

    @set_lore.autocomplete("map_name")
    async def lore_map_autocomplete(self, interaction: discord.Interaction, current: str):
        return choices(self.runtime.premier.season_maps(), current)

    @lore.command(name="list", description="Show this server's saved callbacks and when they apply")
    async def list_lore(self, interaction: discord.Interaction):
        return await squad_lore.list_entries(interaction, load_matchfeeds=self.runtime.state.load_matchfeeds)

    @lore.command(name="remove", description="Remove a nickname or inside joke by its label")
    async def remove_lore(self, interaction: discord.Interaction, label: str):
        return await squad_lore.remove_entry(interaction, label, load_matchfeeds=self.runtime.state.load_matchfeeds,
                                            save_matchfeeds=self.runtime.state.save_matchfeeds)

    @app_commands.command(name='recent', description="Show a player's most recent competitive match scoreboard")
    @app_commands.describe(player='Mention a member with a linked account (defaults to you)', account='Linked account to use')
    async def recent_cmd(self, interaction: discord.Interaction, player: discord.Member=None, account: AccountSlot="Main"):
        return await recent_command(interaction, player, load_accounts=self.runtime.state.load_accounts, affinity=self.runtime.settings.affinity, cached_api=self.runtime.api.cached, cached=self.runtime.cache.get, match_detail=self.runtime.history.match_detail, recent_scoreboard_view=self.recent_scoreboard_view, account_slot=account)

    @mapresults.autocomplete("map_name")
    async def map_autocomplete(self, interaction: discord.Interaction, current: str):
        return choices(self.runtime.premier.season_maps(), current)

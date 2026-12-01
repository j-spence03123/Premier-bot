"""Register the bot's feature Cogs."""

from .administration import AdministrationCog
from .agents import AgentsCog
from .context import CommandContext
from .matches import MatchesCog
from .playbooks import PlaybooksCog
from .players import PlayersCog
from .premier import PremierCog

COG_TYPES = (PremierCog, MatchesCog, PlayersCog, AgentsCog, PlaybooksCog, AdministrationCog)


async def install_command_cogs(bot, runtime: CommandContext):
    for cog_type in COG_TYPES:
        await bot.add_cog(cog_type(runtime))

"""Shared helpers for slash command autocomplete."""

from discord import app_commands

MAX_CHOICES = 25  # Discord's limit per autocomplete response
MAX_CHOICE_LENGTH = 100  # Discord's limit for a choice name and value


def choices(names, current):
    """Choices for the names containing the typed text, ignoring case."""
    typed = current.casefold()
    return [app_commands.Choice(name=name[:MAX_CHOICE_LENGTH], value=name[:MAX_CHOICE_LENGTH])
            for name in names if typed in name.casefold()][:MAX_CHOICES]

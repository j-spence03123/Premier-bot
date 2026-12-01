"""Logging for failures that a command reports to the user."""

import logging

from services.valorant_api import API_ERRORS

logger = logging.getLogger(__name__)


def log_command_error(action, exc):
    """Log why a command failed: one line for API and network errors, a stack trace for anything else."""
    if isinstance(exc, API_ERRORS):
        logger.warning("%s failed: %s", action, exc)
    else:
        logger.error("%s failed", action, exc_info=exc)

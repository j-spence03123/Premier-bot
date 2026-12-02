"""Telling expected failures (the API, the network, a state file) apart from likely bugs."""

from services.json_store import JsonStoreError
from services.valorant_api import API_ERRORS

EXPECTED_ERRORS = (*API_ERRORS, JsonStoreError)


def is_unexpected(exc: BaseException) -> bool:
    """True when ``exc`` is probably a bug, so its log line should carry a traceback.

    Use as ``logger.warning("...: %s", exc, exc_info=is_unexpected(exc))`` where a broad ``except`` keeps one
    failure from stopping a poll or a card.
    """
    return not isinstance(exc, EXPECTED_ERRORS)

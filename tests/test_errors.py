import asyncio
import logging
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import aiohttp

from commands.errors import log_command_error
from commands.player_handlers import register_account
from services.valorant_api import ValorantAPIError, is_not_found


def test_not_found_uses_the_status_rather_than_the_message():
    assert is_not_found(ValorantAPIError(404, "Player not found"))
    assert not is_not_found(ValorantAPIError(500, "mentions 404 in passing"))
    assert not is_not_found(RuntimeError("API 404"))


def test_api_failures_log_one_line_and_other_errors_log_a_stack_trace(caplog):
    caplog.set_level(logging.WARNING)
    for exc in (ValorantAPIError(503, "down"), aiohttp.ClientConnectionError("reset"), asyncio.TimeoutError()):
        log_command_error("/rank", exc)
    assert all(record.levelno == logging.WARNING and record.exc_info is None for record in caplog.records)
    caplog.clear()
    try:
        {}["missing"]
    except KeyError as exc:
        log_command_error("/rank", exc)
    (record,) = caplog.records
    assert record.levelno == logging.ERROR and record.exc_info[0] is KeyError


async def test_register_reports_an_unknown_riot_id_from_a_404():
    interaction = SimpleNamespace(user=SimpleNamespace(id=1), response=SimpleNamespace(defer=AsyncMock()),
                                  followup=SimpleNamespace(send=AsyncMock()))
    save = Mock()
    ctx = SimpleNamespace(state=SimpleNamespace(load_accounts=dict, save_accounts=save),
                          api=SimpleNamespace(cached=AsyncMock(side_effect=ValorantAPIError(404, "not found"))),
                          settings=SimpleNamespace(affinity="eu"))
    await register_account(ctx, interaction, interaction.user, "Nobody#EU", "eu")
    assert interaction.followup.send.await_args.args[0] == "Couldn't find Nobody#EU in eu. Check the spelling and region."
    save.assert_not_called()


def test_api_and_state_failures_are_expected_and_anything_else_is_a_likely_bug():
    import asyncio

    from services.errors import is_unexpected
    from services.json_store import JsonStoreError
    from services.valorant_api import ValorantAPIError

    assert not is_unexpected(ValorantAPIError(503, "down"))
    assert not is_unexpected(asyncio.TimeoutError())
    assert not is_unexpected(JsonStoreError("bad file"))
    assert is_unexpected(KeyError("tier"))

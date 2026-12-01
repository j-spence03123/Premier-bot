import discord
from discord.ext import commands
import pytest
import ast
import importlib
import inspect
from dataclasses import FrozenInstanceError
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

from commands import install_command_cogs
from commands import admin_handlers
from commands.admin_handlers import help_cmd


@pytest.mark.asyncio
async def test_command_cogs_preserve_all_slash_command_metadata(monkeypatch, command_context):
    temporary = commands.Bot(command_prefix="!", intents=discord.Intents.none())
    def metadata(tree):
        return {command.name: (command.description,
                [(p.name, p.required, p.type, p.autocomplete) for p in command.parameters])
                for command in tree.get_commands() if isinstance(command, discord.app_commands.Command)}

    await install_command_cogs(temporary, command_context)
    commands_by_name = metadata(temporary.tree)
    assert len(commands_by_name) == 34
    assert {"recent", "matchfeed", "matchfeed_tone", "player", "playbook", "importlineup", "importplaybook",
            "registersmurf", "registeredusers"}.issubset(commands_by_name)
    agent_params = commands_by_name["agent"][1]
    assert [(p[0], p[1], p[3]) for p in agent_params] == [("agent_name", True, True), ("map_name", False, True)]
    assert commands_by_name["recent"][1][0][0] == "player"
    lore = temporary.tree.get_command("squadlore")
    assert lore.default_permissions.administrator
    assert {command.name for command in lore.commands} == {"set", "list", "remove"}
    interaction = SimpleNamespace(response=SimpleNamespace(defer=AsyncMock()),
                                  followup=SimpleNamespace(send=AsyncMock()))
    render = Mock(return_value=BytesIO(b"help"))
    monkeypatch.setattr(admin_handlers, "render_help_card", render)
    await help_cmd(SimpleNamespace(tree=temporary.tree), interaction)
    managers = dict(render.call_args.args[0])["Server managers"]
    assert any(label.startswith("/squadlore set ") for label, _ in managers)
    interaction.followup.send.await_args.kwargs["file"].close()
    await temporary.close()


def test_application_feature_dependency_bindings():
    modules = {name: f"commands.{name}" for name in
               ("premier_handlers", "player_handlers", "agent_handlers", "playbook_handlers", "admin_handlers",
                "matchfeed_commands", "squad_lore", "sheet_import")}
    modules.update({name: f"services.{name}" for name in
                    ("discord_helpers",)})
    root = Path(__file__).resolve().parents[1]
    sources = [root / "bot.py"] + [root / "commands" / f"{name}.py" for name in
                                   ("administration", "agents", "matches", "players", "playbooks", "premier")]
    checked = 0
    for source in sources:
        for call in ast.walk(ast.parse(source.read_text(encoding="utf-8"))):
            if not (isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute)
                    and isinstance(call.func.value, ast.Name) and call.func.value.id in modules):
                continue
            function = getattr(importlib.import_module(modules[call.func.value.id]), call.func.attr)
            inspect.signature(function).bind(*([None] * len(call.args)),
                                             **{kw.arg: None for kw in call.keywords if kw.arg})
            checked += 1
    assert checked >= 20  # the scan found the cogs' handler calls


def test_cogs_have_their_runtime_dependencies(command_context):
    from commands.context import CommandContext

    context = command_context
    assert isinstance(context, CommandContext)
    with pytest.raises(FrozenInstanceError):
        context.settings = None
    root = Path(__file__).resolve().parents[1] / "commands"
    for filename in ("administration.py", "agents.py", "matches.py", "players.py", "playbooks.py", "premier.py"):
        tree = ast.parse((root / filename).read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if (isinstance(node, ast.Attribute) and isinstance(node.value, ast.Attribute)
                    and isinstance(node.value.value, ast.Name) and node.value.value.id == "self"
                    and node.value.attr == "runtime"):
                assert hasattr(context, node.attr), f"{filename} requires runtime.{node.attr}"

from datetime import date, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock

from services.agents import FALLBACK_AGENTS, AgentService, week_pick_key


def agents(season=None, data=None, assets=None):
    store = {"data": data if data is not None else {}}
    service = AgentService(load_agents=lambda: store["data"], save_agents=lambda value: store.update(data=value),
                           load_season=lambda: season, assets=assets or SimpleNamespace())
    return service, store


def week(map_name, offset_days=0):
    start = date.today() + timedelta(days=offset_days)
    return {"map": map_name, "label": f"Week {offset_days}", "start": start.isoformat(),
            "end": (start + timedelta(days=6)).isoformat()}


def test_resolve_map_matches_season_maps_or_falls_back_to_this_week():
    service, _ = agents({"weeks": [week("Haven"), week("Bind", 7)]})
    assert service.resolve_map("bind") == "Bind"
    assert service.resolve_map("Ascent") is None
    assert service.resolve_map("") == "Haven"
    assert agents()[0].resolve_map("ascent") == "Ascent"


def test_assign_refuses_a_taken_agent_and_a_sixth_planned_player():
    haven = week("Haven")
    key = week_pick_key(haven, 9)
    service, store = agents({"weeks": [haven]}, {key: {str(i): f"Agent {i}" for i in range(4)}})

    assert service.assign("Haven", 1, "agent 2", guild_id=9) == ("agent 2 is already taken on Haven by <@2>. Pick another agent.", 4)
    assert service.assign("Haven", 7, "Omen", guild_id=9) == (None, 5)
    assert store["data"][key]["7"] == "Omen"
    assert service.assign("Haven", 8, "Sova", guild_id=9) == ("The planned lineup on Haven already has five players.", 5)
    assert service.assign("Haven", 7, "Sova", guild_id=9) == (None, 5)


async def test_names_fall_back_to_the_built_in_list():
    service, _ = agents(assets=SimpleNamespace(icon_maps=AsyncMock(side_effect=RuntimeError("down"))))
    assert await service.names() == list(FALLBACK_AGENTS)
    service, _ = agents(assets=SimpleNamespace(icon_maps=AsyncMock(return_value={"agent_names": {"b": "Sova", "a": "Omen"}})))
    assert await service.names() == ["Omen", "Sova"]

import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

from commands.autocomplete import choices
from services.premier import PremierService
from utils.formatting import discord_timestamp


class FakeCache:
    async def get(self, key, ttl, fetch):
        return await fetch()


def premier(tmp_path, **overrides):
    options = dict(match_history=SimpleNamespace(), assets=SimpleNamespace(), cache=FakeCache(),
                   cached_api=AsyncMock(), affinity="eu", team_name="Squad", season_file=tmp_path / "season.json")
    options.update(overrides)
    return PremierService(**options)


def test_season_maps_skip_playoffs_and_a_missing_file_reads_as_no_season(tmp_path):
    service = premier(tmp_path)
    assert service.load_season() is None and service.season_maps() == []
    (tmp_path / "season.json").write_text(json.dumps({"weeks": [{"map": "Haven"}, {"map": "Playoffs"}]}))
    assert service.season_maps() == ["Haven"]


async def test_current_rank_reads_the_tier_and_survives_api_errors(tmp_path):
    api = AsyncMock(return_value={"current": {"tier": {"id": 21, "name": "Ascendant 1"}}})
    service = premier(tmp_path, cached_api=api)
    assert await service.current_rank("Friend", "EU 1") == (21, "Ascendant 1")
    assert api.await_args.args == ("/valorant/v3/mmr/eu/pc/Friend/EU%201", 6 * 3600)
    assert await service.current_rank("Friend", "") is None
    api.side_effect = RuntimeError("API 500")
    assert await service.current_rank("Friend", "EU") is None


async def test_load_summaries_reports_matches_that_fail_to_load(tmp_path):
    async def match_detail(match_id):
        if match_id == "bad":
            raise RuntimeError("API 404")
        return {"metadata": {}, "players": [], "teams": []}

    history = SimpleNamespace(team_members=AsyncMock(return_value=set()), match_detail=match_detail)
    pairs = await premier(tmp_path, match_history=history).load_summaries([{"id": "good"}, {"id": "bad"}])
    assert [match["id"] for match, _ in pairs] == ["good", "bad"]
    assert "error" not in pairs[0][1]
    assert pairs[1][1] == {"error": "API 404"}


def test_choices_match_ignoring_case_and_respect_discord_limits():
    assert [c.value for c in choices(["Haven", "Bind", "Ascent"], "a")] == ["Haven", "Ascent"]
    assert len(choices([f"Map {i}" for i in range(40)], "")) == 25
    assert choices(["x" * 150], "")[0].name == "x" * 100


def test_discord_timestamp_accepts_iso_text_and_missing_values():
    assert discord_timestamp("2026-01-01T00:00:00Z", "R") == "<t:1767225600:R>"
    assert discord_timestamp(None) == "unknown"

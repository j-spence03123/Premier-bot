from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock

import pytest

from services.assets import AssetService


class FakeCache:
    async def get(self, key, ttl, fetch):
        return await fetch()


def service(tmp_path, **json_by_url):
    assets = AssetService(FakeCache(), tmp_path)

    async def get_json(url):
        return json_by_url[url.rsplit("/", 1)[-1]]

    assets._get_json = get_json
    return assets


def test_session_must_be_bound_before_use(tmp_path):
    with pytest.raises(RuntimeError):
        _ = AssetService(FakeCache(), tmp_path).session


async def test_icon_img_skips_missing_urls(tmp_path):
    assert await AssetService(FakeCache(), tmp_path).icon_img(None, 32) is None


async def test_agent_art_looks_up_the_agent_by_name_when_the_id_is_missing(tmp_path):
    assets = AssetService(FakeCache(), tmp_path)
    assets.icon_maps = AsyncMock(return_value={"agent_names": {"omen-id": "Omen"}})
    assets.icon_img = AsyncMock(return_value="icon")

    assert await assets.agent_art("", "omen") == "icon"
    assert assets.icon_img.await_args.args == ("https://media.valorant-api.com/agents/omen-id/displayicon.png", 112)
    assets.icon_img.reset_mock()
    assert await assets.agent_art("", "Nobody") is None
    assets.icon_img.assert_not_awaited()


async def test_map_art_prefers_the_catalog_entry_matching_the_name(tmp_path):
    assets = AssetService(FakeCache(), tmp_path)
    assets.map_catalog = AsyncMock(return_value=[{"displayName": "Haven", "uuid": "haven-id"}])
    assets.map_background_path = AsyncMock(return_value="haven.jpg")

    assert await assets.map_art("stale-id", "HAVEN") == "haven.jpg"
    assert assets.map_background_path.await_args.args == ("haven-id", "HAVEN")
    await assets.map_art("ascent-id", "Ascent")
    assert assets.map_background_path.await_args.args == ("ascent-id", "Ascent")


async def test_icon_maps_indexes_agents_and_the_latest_tier_set(tmp_path):
    assets = service(tmp_path, **{
        "agents?isPlayableCharacter=true": {"data": [
            {"uuid": "OMEN-ID", "displayName": "Omen", "displayIcon": None, "bustPortrait": "bust.png",
             "fullPortrait": "bust.png"},
        ]},
        "competitivetiers": {"data": [{"tiers": [{"tier": 3, "smallIcon": "old.png"}]},
                                      {"tiers": [{"tier": 3, "smallIcon": "iron.png"}]}]},
    })

    maps = await assets.icon_maps()

    assert maps["agents"] == {"omen-id": "bust.png"}
    assert maps["agent_icon_urls"] == {"omen-id": ["bust.png"]}
    assert maps["agent_names"] == {"omen-id": "Omen"}
    assert maps["tiers"] == {"3": "iron.png"}


async def test_acts_lists_started_acts_newest_first(tmp_path):
    now = datetime.now(timezone.utc)

    def act(name, start_days, kind="act"):
        start = now + timedelta(days=start_days)
        return {"uuid": name, "displayName": name, "type": kind,
                "startTime": start.isoformat(), "endTime": (start + timedelta(days=60)).isoformat()}

    assets = service(tmp_path, seasons={"data": [act("Old", -100), act("Current", -10),
                                                 act("Future", 10), act("Episode", -200, kind="episode")]})

    assert [a["name"] for a in await assets.acts()] == ["Current", "Old"]


async def test_acts_name_their_episode(tmp_path):
    now = datetime.now(timezone.utc)
    seasons = [{"uuid": "v26", "displayName": "V26", "type": None},
               {"uuid": "a6", "displayName": "ACT VI", "type": "EAresSeasonType::Act", "parentUuid": "v26",
                "startTime": (now - timedelta(days=5)).isoformat(), "endTime": (now + timedelta(days=50)).isoformat()}]
    assets = service(tmp_path, seasons={"data": seasons})

    assert [(a["episode"], a["name"]) for a in await assets.acts()] == [("V26", "ACT VI")]

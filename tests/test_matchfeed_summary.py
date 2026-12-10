import asyncio
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from utils.match_summary import _clutch_rounds, _play_headline, _play_recap, clutch_records
from utils.recap_tones import DEFAULT_TONE


def test_registered_only_fallback_mentions_only_the_selected_player():
    registered = {"puuid": "p1", "name": "Friend", "team_id": "Red",
                  "stats": {"score": 2100, "kills": 10, "deaths": 12, "assists": 2}}
    other = {"puuid": "p2", "name": "Stranger", "team_id": "Red"}
    detail = {"players": [registered, other], "kills": [
        {"round": 0, "time_in_round_in_ms": 1000, "killer": {"puuid": "p2"}, "victim": {"puuid": "p1"}}
    ]}

    text = _play_recap("Haven", False, 8, 13, [], [registered], "30 min", detail, registered_only=True)
    headline = _play_headline([registered], 8, 13, registered_only=True)

    assert "Friend" in text
    assert "Stranger" not in text and "STRANGER" not in headline
    assert "topping the team" not in text


@pytest.mark.parametrize("tone", ["kind", "constructive", "harsh"])
def test_fallback_tone_avoids_default_profanity(tone):
    friend = {"puuid": "p1", "name": "Friend", "stats": {"kills": 3, "deaths": 20, "score": 400}}
    text = _play_recap("Haven", False, 8, 13, [], [friend], "30 min", tone=tone)
    headline = _play_headline([friend], 8, 13, tone=tone)
    assert "Friend" in text and "3/20/0" in text
    assert not any(word in (text + headline).lower() for word in ("fuck", "shit", "bastard"))


@pytest.mark.asyncio
async def test_matchfeed_tone_is_saved_per_server(monkeypatch, command_context):
    feeds = {"1": {"channel_id": 5, "seen": ["match"]}, "2": {"channel_id": 6}}
    monkeypatch.setattr(command_context.state, "load_matchfeeds", lambda: feeds)
    save = Mock()
    monkeypatch.setattr(command_context.state, "save_matchfeeds", lambda value: save(value))
    interaction = SimpleNamespace(guild=object(), guild_id=1, permissions=SimpleNamespace(administrator=True),
                                  response=SimpleNamespace(send_message=AsyncMock()))
    from commands.matches import MatchesCog
    cog = MatchesCog(command_context)
    await cog.matchfeed_tone_cmd.callback(cog, interaction, SimpleNamespace(value="kind"))
    assert feeds["1"]["tone"] == "kind" and "tone" not in feeds["2"]
    assert feeds["1"]["seen"] == ["match"]
    assert save.call_count == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("feeds,expected", [({"1": {"tone": "kind"}}, "kind"),
                                          ({"1": {"tone": "constructive"}}, "constructive"),
                                          ({"1": {"tone": "harsh"}}, "harsh"),
                                          ({}, DEFAULT_TONE)])
async def test_match_card_preview_uses_server_tone(monkeypatch, command_context, feeds, expected):
    from commands.administration import AdministrationCog

    monkeypatch.setattr(command_context.state, "load_matchfeeds", lambda: feeds)
    render = AsyncMock(return_value=object())
    monkeypatch.setattr(command_context.images, "play_match_image", render)
    interaction = SimpleNamespace(guild=object(), guild_id=1, permissions=SimpleNamespace(administrator=True),
                                  response=SimpleNamespace(defer=AsyncMock()),
                                  followup=SimpleNamespace(send=AsyncMock()))
    cog = AdministrationCog(command_context)
    await cog.test_match_card.callback(cog, interaction)
    assert render.await_args.kwargs["tone"] == expected
    interaction.followup.send.assert_awaited_once()


@pytest.mark.asyncio
async def test_matchfeed_card_sends_registered_players_to_summary_only():
    from services.match_images import MatchImageService

    friend = {"puuid": "p1", "name": "Friend", "team_id": "Red", "agent": {"id": "agent-id"}}
    stranger = {"puuid": "p2", "name": "Stranger", "team_id": "Red", "agent": {"id": "agent-id"}}
    team = [friend, stranger]
    detail = {"metadata": {"map": {}}, "players": team}
    ai = AsyncMock(return_value=None)
    captured = []

    def render(*args):
        captured.append(args)
        return BytesIO(b"png")

    assets = SimpleNamespace(icon_maps=AsyncMock(), icon_img=AsyncMock(return_value=None),
                             map_background_path=AsyncMock())
    images = MatchImageService(assets=assets, write_recap=ai, draw_match=render)
    card = await images.play_match_image(detail, [friend], team, friend, summary_players=[friend])
    card.close()

    assert ai.await_args.args[4] == [friend]
    assert ai.await_args.kwargs["registered_only"] is True
    assert captured[0][2] == team
    assert captured[0][6] == [friend]


@pytest.mark.asyncio
async def test_recent_displays_full_scoreboard(monkeypatch, command_context):
    from commands import matches, recent

    friend = {"puuid": "p1", "name": "Friend", "tag": "123", "team_id": "Red"}
    teammate = {"puuid": "p2", "name": "Teammate", "tag": "123", "team_id": "Red"}
    stranger = {"puuid": "p3", "name": "Stranger", "tag": "123", "team_id": "Red"}
    outsider = {"puuid": "p4", "name": "Outsider", "tag": "123", "team_id": "Red"}
    team = [friend, teammate, stranger, outsider]
    accounts = {str(i): {"name": name, "tag": "123"} for i, name in
                [(1, "Friend"), (2, "Teammate"), (4, "Outsider")]}
    guild = SimpleNamespace(get_member=lambda user_id: object() if user_id == 2 else None,
                            fetch_member=AsyncMock(return_value=None))
    interaction = SimpleNamespace(user=SimpleNamespace(id=1), guild=guild,
                                  response=SimpleNamespace(defer=AsyncMock()),
                                  followup=SimpleNamespace(send=AsyncMock()))
    monkeypatch.setattr(command_context.state, "load_accounts", lambda: accounts)
    monkeypatch.setattr(command_context.api, "cached",
                        AsyncMock(return_value=[{"meta": {"id": "m1"}, "stats": {"puuid": "p1"}}]))
    cache = AsyncMock(return_value={"players": team})
    monkeypatch.setattr(command_context.cache, "get", cache)
    view = SimpleNamespace(card=AsyncMock(return_value=object()))
    render = AsyncMock(return_value=view)
    monkeypatch.setattr(recent, "recent_scoreboard_view", render)

    cog = matches.MatchesCog(command_context)
    await cog.recent_cmd.callback(cog, interaction)

    assert render.await_args.args == ({"players": team}, friend)
    assert cache.await_args.args[:2] == ("matchdetail:m1", 30 * 86400)
    view.card.assert_awaited_once_with("full")
    interaction.followup.send.assert_awaited_once()


@pytest.mark.asyncio
async def test_match_card_overlaps_artwork_and_ai_and_falls_back_on_timeout(monkeypatch):
    from services import ai_recap
    from services.match_images import MatchImageService

    art_started = asyncio.Event()
    ai_started = asyncio.Event()
    ai_cancelled = asyncio.Event()
    player = {"puuid": "one", "name": "Friend", "team_id": "Red", "agent": {"id": "omen"}}
    detail = {"metadata": {"map": {"id": "haven", "name": "Haven"}}, "players": [player]}

    async def load_map(*args):
        art_started.set()
        await ai_started.wait()
        return None

    async def slow_recap(*args, **kwargs):
        await art_started.wait()
        ai_started.set()
        try:
            await asyncio.Event().wait()
        finally:
            ai_cancelled.set()

    monkeypatch.setattr(ai_recap, "RECAP_DEADLINE_SECONDS", 0.05)
    draw = Mock(side_effect=lambda *args: BytesIO(b"png"))
    assets = SimpleNamespace(map_background_path=load_map, icon_maps=AsyncMock(), icon_img=AsyncMock(return_value=None))
    images = MatchImageService(assets=assets, write_recap=slow_recap, draw_match=draw)
    card = await asyncio.wait_for(images.play_match_image(
        detail, [player], [player], player, summary_players=[player],
    ), timeout=2)
    card.close()
    assert ai_cancelled.is_set()
    assert draw.call_args.args[5]["recap"] == "The team played on Haven."


def test_recap_mentions_use_discord_display_names_and_match_whole_names():
    from graphics.match_card import _recap_mentions

    players = [{"name": "Riot Name", "tag": "EUW"}, {"name": "Riot", "tag": "TEST"}]
    text, mentions = _recap_mentions(
        "Riot Name dropped a 4K. @Riot set it up. Rioter watched.",
        players,
        {"riot name#euw": "Server Nick", "riot#test": "Other"},
    )
    assert text == "@Server\u00a0Nick dropped a 4K. @Other set it up. Rioter watched."
    assert mentions.findall(text) == ["@Server\u00a0Nick", "@Other"]


def test_headline_uses_the_same_server_names_as_the_recap():
    from graphics.match_card import _headline_names

    players = [{"name": "XxDeviousMoneyXx", "tag": "EUW"}, {"name": "Soupreme", "tag": "TEST"}]
    names = {"xxdeviousmoneyxx#euw": "raincandy", "soupreme#test": "@Soup"}
    assert _headline_names("XXDEVIOUSMONEYXX DERANKS, SOUPREME'S BIND", players, names) == \
        "raincandy DERANKS, Soup'S BIND"
    assert _headline_names("BIND RECAP", players, None) == "BIND RECAP"


@pytest.mark.asyncio
async def test_rank_change_card_loads_both_tier_icons_and_survives_a_missing_catalog():
    from services.match_images import MatchImageService

    icon_img = AsyncMock(side_effect=lambda url, size: url)
    assets = SimpleNamespace(icon_maps=AsyncMock(return_value={"tiers": {"20": "plat3.png", "21": "dia1.png"}}),
                             icon_img=icon_img)
    draw = Mock(return_value=BytesIO(b"png"))
    images = MatchImageService(assets=assets, draw_rank_change=draw)

    card = await images.rank_change_image("Friend", 20, "Platinum 3", 21, "Diamond 1", "up", 90, 10, 20)
    card.close()
    assert draw.call_args.args[:6] == ("Friend", "Platinum 3", "Diamond 1", "up", "plat3.png", "dia1.png")

    assets.icon_maps.side_effect = RuntimeError("down")
    (await images.rank_change_image("Friend", 20, "Platinum 3", 21, "Diamond 1", "up")).close()
    assert draw.call_args.args[4:6] == (None, None)


def _clutch_detail(winner, extra_kills=()):
    """Red-0 is left alone against Blue-0 and Blue-1 after both teams trade down."""
    players = [{"puuid": f"{team}-{i}", "team_id": team} for team in ("Red", "Blue") for i in range(5)]
    kills = [{"round": 0, "time_in_round_in_ms": 1000 * (i + 1), "killer": {"puuid": "Blue-0"},
              "victim": {"puuid": f"Red-{i}"}} for i in range(1, 5)]
    kills += [{"round": 0, "time_in_round_in_ms": 10_000 + i, "killer": {"puuid": "Red-0"},
               "victim": {"puuid": f"Blue-{i}"}} for i in (2, 3, 4)]
    kills += list(extra_kills)
    return {"players": players, "kills": kills, "rounds": [{"id": 0, "winning_team": winner}]}


def test_clutch_win_counts_when_the_clutcher_survives():
    won, lost = _clutch_rounds(_clutch_detail("Red"), [])

    assert won == {"Red-0": 1} and lost == {}


def test_clutch_win_counts_when_the_clutcher_dies_but_the_team_still_wins():
    died = {"round": 0, "time_in_round_in_ms": 20_000, "killer": {"puuid": "Blue-1"}, "victim": {"puuid": "Red-0"}}

    won, lost = _clutch_rounds(_clutch_detail("Red", [died]), [])

    assert won == {"Red-0": 1} and lost == {}


def test_clutch_loss_counts_when_the_team_loses():
    won, lost = _clutch_rounds(_clutch_detail("Blue"), [])

    assert won == {} and lost == {"Red-0": 1}


def test_a_clutch_that_ends_as_a_1v1_is_only_a_clutch():
    last = {"round": 0, "time_in_round_in_ms": 20_000, "killer": {"puuid": "Red-0"}, "victim": {"puuid": "Blue-1"}}

    assert clutch_records(_clutch_detail("Red", [last]), []) == {"Red-0": [1, 0, 0, 0], "Blue-0": [0, 0, 0, 1]}


def test_a_1v1_is_recorded_apart_from_clutches():
    """Red trades Blue down to Blue-0, who takes four back: Red-0 is left in a 1v1, Blue-0 in a 1v5 clutch."""
    players = [{"puuid": f"{team}-{i}", "team_id": team} for team in ("Red", "Blue") for i in range(5)]
    kills = [{"round": 0, "time_in_round_in_ms": 1000 * i, "killer": {"puuid": "Red-0"},
              "victim": {"puuid": f"Blue-{i}"}} for i in range(1, 5)]
    kills += [{"round": 0, "time_in_round_in_ms": 10_000 + i, "killer": {"puuid": "Blue-0"},
               "victim": {"puuid": f"Red-{i}"}} for i in range(1, 5)]
    detail = {"players": players, "kills": kills, "rounds": [{"id": 0, "winning_team": "Red"}]}

    assert clutch_records(detail, []) == {"Red-0": [0, 0, 1, 0], "Blue-0": [0, 1, 0, 0]}
    assert _clutch_rounds(detail, []) == ({}, {"Blue-0": 1})

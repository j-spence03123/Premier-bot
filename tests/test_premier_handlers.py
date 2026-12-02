from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import discord
import pytest

from commands import premier_handlers
from services.bot_state import BotState


def make_interaction(*, admin=True, guild=True, channel=None):
    return SimpleNamespace(
        guild=SimpleNamespace(id=1, get_channel=Mock(return_value=channel)) if guild else None, guild_id=1,
        permissions=SimpleNamespace(administrator=admin), channel=None,
        response=SimpleNamespace(send_message=AsyncMock(), defer=AsyncMock()),
        followup=SimpleNamespace(send=AsyncMock()),
    )


def replied(interaction):
    """The text of the interaction's reply, whether sent directly or as a follow-up."""
    call = interaction.response.send_message.await_args or interaction.followup.send.await_args
    return call.args[0] if call.args else call.kwargs.get("content")


@pytest.fixture
def state(tmp_path):
    return BotState(SimpleNamespace(queue_schedule_file=tmp_path / "queue.json"))


async def test_setschedule_saves_the_reminder_schedule(state):
    channel = SimpleNamespace(id=55, mention="#queue")
    interaction = make_interaction()
    await premier_handlers.setschedule(SimpleNamespace(state=state), interaction, "wed, Mon, monday", "20:30",
                                       "Europe/London", channel)
    assert state.load_queue_schedules()["1"] == {"days": [0, 2], "time": "20:30", "timezone": "Europe/London",
                                                 "channel_id": 55, "last_reminder_date": None}
    assert replied(interaction).startswith("Reminders set for Monday, Wednesday at 20:30 Europe/London in #queue")


@pytest.mark.parametrize("args, message", [
    (("mon", "", ""), "provide days, local_time, and timezone_name together"),
    (("mon", "20:00", "Mars/Olympus"), "I don't recognize that IANA time zone."),
    (("mon", "8pm", "Europe/London"), "Use 24-hour HH:MM"),
    (("someday", "20:00", "Europe/London"), "Use weekday names separated by commas."),
    (("mon", "20:00", "Europe/London"), "Choose a text channel for reminders."),  # no channel given or current
])
async def test_setschedule_rejects_bad_input_without_saving(state, args, message):
    interaction = make_interaction()
    await premier_handlers.setschedule(SimpleNamespace(state=state), interaction, *args)
    assert message in replied(interaction)
    assert state.load_queue_schedules() == {}


async def test_setschedule_is_for_administrators(state):
    interaction = make_interaction(admin=False)
    await premier_handlers.setschedule(SimpleNamespace(state=state), interaction, "mon", "20:00", "Europe/London")
    assert replied(interaction) == "Only server administrators can set the schedule."


async def test_testreminder_needs_a_channel(state):
    interaction = make_interaction()
    await premier_handlers.testreminder(SimpleNamespace(state=state), interaction)
    assert "No reminder channel is configured" in replied(interaction)


async def test_testreminder_posts_to_the_configured_channel_and_pings_pickers(state):
    channel = SimpleNamespace(send=AsyncMock(), mention="#queue")
    state.save_queue_schedules({"1": {"days": [0, 4], "time": "20:00", "timezone": "Europe/London", "channel_id": 55}})
    reminder = AsyncMock(return_value=(discord.Embed(), [7], None))
    interaction = make_interaction(channel=channel)
    await premier_handlers.testreminder(SimpleNamespace(state=state, build_lineup_reminder=reminder), interaction)
    assert reminder.await_args.args[0] == "Test reminder · Mon, Fri at 20:00 Europe/London"
    assert channel.send.await_args.kwargs["content"].endswith("<@7>")
    assert replied(interaction) == "Test reminder posted in #queue."


async def test_schedule_without_a_season():
    interaction = make_interaction()
    await premier_handlers.schedule(SimpleNamespace(premier=SimpleNamespace(load_season=lambda: None)), interaction)
    assert replied(interaction) == "No season schedule is configured."


def summary(map_name, won, score="13-9"):
    return {"won": won, "score": score, "map": map_name, "started": "2026-11-28T19:00:00Z",
            "rows": [{"name": "Ace", "agent": "Jett", "k": 20, "d": 10, "a": 3, "acs": 280}]}


def premier_ctx(entries, pairs):
    return SimpleNamespace(
        history=SimpleNamespace(history=AsyncMock(return_value=entries)),
        premier=SimpleNamespace(load_summaries=AsyncMock(return_value=pairs),
                                render_scoreboard=AsyncMock(side_effect=lambda s, name: discord.File(
                                    __import__("io").BytesIO(b"png"), filename=name))),
        settings=SimpleNamespace(team_name="Squad"),
    )


async def test_results_lists_the_weeks_matches_with_a_record():
    recent = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()
    match = {"started_at": recent, "points_before": 100, "points_after": 125}
    ctx = premier_ctx([match], [(match, summary("Bind", True)), (match, summary("Haven", False, "9-13"))])
    interaction = make_interaction()
    await premier_handlers.results(ctx, interaction)
    embed = interaction.followup.send.await_args.kwargs["embed"]
    assert embed.footer.text == "1W - 1L"
    assert [field.name for field in embed.fields] == ["WIN 13-9 on Bind", "LOSS 9-13 on Haven"]
    assert "Points: +25" in embed.fields[0].value


async def test_results_with_no_recent_matches():
    old = (datetime.now(timezone.utc) - timedelta(days=30)).isoformat()
    interaction = make_interaction()
    await premier_handlers.results(premier_ctx([{"started_at": old}], []), interaction)
    assert replied(interaction) == "No Premier matches in the last 7 days."


async def test_results_reports_a_failed_lookup():
    ctx = premier_ctx([], [])
    ctx.history.history.side_effect = RuntimeError("down")
    interaction = make_interaction()
    await premier_handlers.results(ctx, interaction)
    assert replied(interaction) == "Couldn't fetch results: down"


async def test_mapresults_only_counts_the_chosen_map():
    pairs = [({}, summary("Bind", True)), ({}, summary("bind", False)), ({}, summary("Haven", True)),
             ({}, {"error": "missing"})]
    ctx = premier_ctx([{}] * 4, pairs)
    interaction = make_interaction()
    await premier_handlers.mapresults(ctx, interaction, "BIND", limit=1)
    kwargs = interaction.followup.send.await_args.kwargs
    assert kwargs["embeds"][0].title == "Bind: 1W - 1L" and len(kwargs["files"]) == 1


async def test_mapresults_with_no_matches_on_that_map():
    interaction = make_interaction()
    await premier_handlers.mapresults(premier_ctx([], []), interaction, "Lotus")
    assert replied(interaction) == "No recent Premier matches found on Lotus."


async def test_scout_needs_a_name_and_tag():
    interaction = make_interaction()
    await premier_handlers.scout(SimpleNamespace(), interaction, " ", "TAG")
    assert replied(interaction) == "Provide both the Premier team name and tag."


async def test_scout_summarises_the_teams_maps_and_agents(monkeypatch):
    monkeypatch.setattr(premier_handlers.asyncio, "sleep", AsyncMock())
    act_start = datetime(2026, 11, 1, tzinfo=timezone.utc)
    acts = [{"name": "V26A6", "start": act_start, "end": act_start + timedelta(days=60)}]
    team = {"id": "team-1", "member": [{"puuid": "P1", "name": "Ace", "tag": "EU"}]}

    async def cached(path, ttl, **params):
        return [{"id": "s1"}] if "seasons" in path else team

    history = {"league_matches": [{"id": "m1", "started_at": "2026-11-10T19:00:00Z"},
                                  {"id": "m2", "started_at": "2026-11-12T19:00:00Z"},
                                  {"id": "old", "started_at": "2026-09-01T19:00:00Z"}]}
    summaries = {"m1": {"won": True, "map": "Bind", "started": "2026-11-10T19:00:00Z",
                        "rows": [{"agent": "Jett"}, {"agent": "Omen"}]},
                 "m2": {"won": False, "map": "Bind", "started": "2026-11-12T19:00:00Z", "rows": [{"agent": "Jett"}]}}
    cache_entries = {}

    async def cache_get(key, ttl, fetch):
        cache_entries[key] = await fetch()
        return cache_entries[key]

    ctx = SimpleNamespace(
        settings=SimpleNamespace(affinity="eu"),
        api=SimpleNamespace(cached=cached, get=AsyncMock(return_value=history)),
        assets=SimpleNamespace(acts=AsyncMock(return_value=acts)),
        cache=SimpleNamespace(get=cache_get, peek=lambda key: None),
        history=SimpleNamespace(match_detail=AsyncMock(side_effect=lambda match_id: {"id": match_id})),
        premier=SimpleNamespace(summarise=lambda detail, *args: summaries[detail["id"]]),
    )
    interaction = make_interaction()
    await premier_handlers.scout(ctx, interaction, "Rivals", "RVL")

    embed = interaction.followup.send.await_args.kwargs["embed"]
    assert "**Record:** 1W–1L" in embed.description
    assert embed.fields[0].name == "Bind · 1W–1L" and embed.fields[0].value == "Agent picks: Jett ×2, Omen ×1"
    assert "scoutmatch:old" not in cache_entries  # outside the selected act

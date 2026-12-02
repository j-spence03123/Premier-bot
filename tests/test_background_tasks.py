from io import BytesIO
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from services import background_tasks


def fake_app(*, api=None, cache=None, state=None, play_match_image=None, rank_change_image=None, record_clutches=None):
    """An App stand-in with the services the workers use."""
    return SimpleNamespace(
        state=SimpleNamespace(**(state or {})),
        api=SimpleNamespace(cached=api or AsyncMock(), is_cached=Mock(return_value=False)),
        cache=SimpleNamespace(get=cache or AsyncMock(), is_fresh=Mock(return_value=False)),
        history=SimpleNamespace(match_detail=AsyncMock()),
        images=SimpleNamespace(play_match_image=play_match_image or AsyncMock(),
                               rank_change_image=rank_change_image or AsyncMock()),
        record_clutches=record_clutches or Mock(), settings=SimpleNamespace(affinity="eu"))


@pytest.mark.asyncio
async def test_background_pollers_run_one_empty_cycle(monkeypatch):
    sleep = AsyncMock()
    monkeypatch.setattr(background_tasks.asyncio, "sleep", sleep)

    def client():
        return Mock(wait_until_ready=AsyncMock(), is_closed=Mock(side_effect=[False, True]))

    empty = Mock(return_value={})
    app = fake_app(state={name: empty for name in ("load_queue_schedules", "load_play_sessions", "load_matchfeeds",
                                                   "load_accounts", "load_rank_states")})
    bots = []
    for worker in (background_tasks.QueueReminderWorker, background_tasks.PlaySessionWorker,
                   background_tasks.MatchFeedWorker):
        bots.append(client())
        await worker(bots[-1], app).run()
    for bot in bots:
        bot.wait_until_ready.assert_awaited_once()
    # The match feed starts cycles 120 seconds apart, so it subtracts the time the cycle took.
    assert [call.args[0] for call in sleep.await_args_list] == [60, 300, pytest.approx(120, abs=1)]
    app.api.cached.assert_not_awaited()
    app.images.play_match_image.assert_not_awaited()


@pytest.mark.asyncio
async def test_a_failed_cycle_is_logged_and_the_worker_keeps_running(monkeypatch, caplog):
    monkeypatch.setattr(background_tasks.asyncio, "sleep", AsyncMock())
    client = Mock(wait_until_ready=AsyncMock(), is_closed=Mock(side_effect=[False, False, True]))
    load = Mock(side_effect=[RuntimeError("disk on fire"), {}])
    await background_tasks.QueueReminderWorker(client, fake_app(state={"load_queue_schedules": load})).run()
    assert load.call_count == 2
    assert "Background task queue-reminders failed" in caplog.text


@pytest.mark.asyncio
@pytest.mark.parametrize("smurf", [False, True])
async def test_matchfeed_posts_new_match_before_checking_current_ranks(monkeypatch, smurf):
    monkeypatch.setattr(background_tasks.asyncio, "sleep", AsyncMock())
    order = []
    player = {"puuid": "one", "name": "Friend", "tag": "EUW", "team_id": "Red"}
    detail = {"players": [player], "teams": [{"team_id": "Red", "won": True, "rounds": {"won": 13, "lost": 7}}]}
    feeds = {"1": {"channel_id": 2, "started_at": "2026-11-01T00:00:00Z",
                   "squad_lore": {"the closer": {"label": "The Closer", "kind": "nickname", "trigger": "win",
                                                  "member_id": "1"}}}}
    main = {"name": "Friend", "tag": "EUW"}
    if smurf:
        main = {"name": "Main", "tag": "EUW", "smurfs": [main]}

    async def api(path, ttl, **params):
        if "stored-matches" in path:
            order.append("history")
            if "/Main/" in path:
                return []
            return [{"meta": {"id": "match", "started_at": "2026-11-17T12:00:00Z"}}]
        if "mmr-history" in path:
            return []
        order.append("rank")
        return {"current": {"tier": {"id": 18, "name": "Diamond 1"}}}

    async def send(**kwargs):
        order.append("post")
        kwargs["file"].close()

    guild = SimpleNamespace(id=1, get_member=Mock(return_value=object()))
    client = Mock(wait_until_ready=AsyncMock(), is_closed=Mock(side_effect=[False, True]),
                  get_guild=Mock(return_value=guild),
                  get_channel=Mock(return_value=SimpleNamespace(send=send)))
    match_image = AsyncMock(return_value=SimpleNamespace(fp=BytesIO(b"image"), squad_callback_used=True))
    record_clutches = Mock()
    app = fake_app(api=api, cache=AsyncMock(return_value=detail), play_match_image=match_image,
                   record_clutches=record_clutches,
                   state=dict(load_matchfeeds=lambda: feeds, load_accounts=lambda: {"1": main}, load_rank_states=dict,
                              save_rank_states=Mock(), save_matchfeed_progress=Mock()))
    await background_tasks.MatchFeedWorker(client, app).run()
    match_id, _, recorded_detail, linked_keys = record_clutches.call_args.args
    assert (match_id, recorded_detail) == ("match", detail) and "friend#euw" in linked_keys
    account_count = 2 if smurf else 1
    assert order == ["history"] * account_count + ["post"] + ["rank"] * account_count
    assert match_image.await_args.kwargs["summary_players"][0]["is_smurf"] is smurf
    assert match_image.await_args.kwargs["squad_context"]["callback"]["player"] == "Friend"
    assert feeds["1"]["match_counts"]["squad_memory"]["used"] == {"the closer": 1}


@pytest.mark.asyncio
async def test_rank_up_card_gets_match_and_act_context(monkeypatch):
    from datetime import datetime, timedelta, timezone

    monkeypatch.setattr(background_tasks.asyncio, "sleep", AsyncMock())
    now = datetime.now(timezone.utc)
    stamp = lambda hours: int((now - timedelta(hours=hours)).timestamp())  # noqa: E731
    stored = [{"meta": {"id": "match", "started_at": (now - timedelta(minutes=50)).isoformat(),
                        "map": {"name": "Bind"}},
               "stats": {"team": "Red", "kills": 20, "deaths": 10, "score": 5000}, "teams": {"red": 13, "blue": 8}}]
    history = [{"date_raw": stamp(90), "currenttier": 17, "season_id": "old", "match_id": "a"},
               {"date_raw": stamp(40), "currenttier": 15, "season_id": "new", "match_id": "b"},
               {"date_raw": stamp(20), "currenttier": 14, "season_id": "new", "match_id": "c"}]

    async def api(path, ttl, **params):
        if "stored-matches" in path:
            return stored
        if "mmr-history" in path:
            return history
        return {"current": {"tier": {"id": 15, "name": "Platinum 1"}, "rr": 12, "last_change": 21}}

    saved = Mock()
    rank_image = AsyncMock(return_value=SimpleNamespace(fp=BytesIO(b"rank")))
    sent = []
    guild = SimpleNamespace(id=1, get_member=Mock(return_value=object()))
    client = Mock(wait_until_ready=AsyncMock(), is_closed=Mock(side_effect=[False, True]),
                  get_guild=Mock(return_value=guild),
                  get_channel=Mock(return_value=SimpleNamespace(send=AsyncMock(side_effect=lambda **kw: sent.append(kw)))))
    feeds = {"1": {"channel_id": 2, "started_at": "2026-11-01T00:00:00Z", "seen": ["match"]}}
    app = fake_app(api=api, rank_change_image=rank_image, state=dict(
        load_matchfeeds=lambda: feeds, load_accounts=lambda: {"1": {"name": "Friend", "tag": "EUW"}},
        load_rank_states=lambda: {"friend#euw": {"tier_id": 14, "tier_name": "Gold 3", "rr": 90}},
        save_rank_states=saved, save_matchfeed_progress=Mock()))
    await background_tasks.MatchFeedWorker(client, app).run()
    assert rank_image.await_args.kwargs["context"] == "After a 13–8 win on Bind  ·  Second time in Platinum this act"
    state = saved.call_args.args[0]["friend#euw"]
    assert state["tier_id"] == 15 and state["act"] == {"season": "new", "complete": True, "groups": {"4": 2}}
    assert sent[0]["content"].endswith("ranked up!")


@pytest.mark.asyncio
async def test_weekly_recap_worker_prefetches_once_per_week_then_runs_the_recap(monkeypatch):
    from datetime import datetime, timedelta, timezone

    from services import weekly_recap, weekly_stats

    week_end = datetime(2026, 12, 6, 20, tzinfo=timezone.utc)
    monkeypatch.setattr(weekly_stats, "next_week_end", lambda now: week_end)
    monkeypatch.setattr(weekly_stats, "prefetch_lead", lambda count: timedelta(days=30))  # always inside the lead
    prefetch, run = AsyncMock(), AsyncMock()
    monkeypatch.setattr(weekly_recap, "prefetch_weekly_recap", prefetch)
    monkeypatch.setattr(weekly_recap, "run_weekly_recap", run)
    app = fake_app(state=dict(load_accounts=lambda: {"1": {"name": "A", "tag": "B"}}, load_matchfeeds=lambda: {"1": {}},
                              save_weekly_recaps=Mock()))
    app.api.is_cached = Mock()
    app.history.history = AsyncMock()
    app.premier = SimpleNamespace(load_summaries=AsyncMock())
    app.weekly_recap_sources = lambda: {"affinity": "eu"}
    worker = background_tasks.WeeklyRecapWorker(Mock(), app)

    await worker.run_once()
    await worker.run_once()

    prefetch.assert_awaited_once()
    assert prefetch.await_args.kwargs["end"] == week_end
    assert run.await_count == 2
    assert run.await_args.kwargs["affinity"] == "eu" and run.await_args.kwargs["save_weekly_recaps"] is app.state.save_weekly_recaps


@pytest.mark.asyncio
async def test_play_session_marks_older_matches_seen_but_only_returns_new_ones():
    async def api(path, ttl, **params):
        return [{"meta": {"id": "old", "started_at": "2026-11-20T17:00:00Z"}},
                {"meta": {"id": "new", "started_at": "2026-11-20T19:00:00Z"}},
                {"meta": {"id": "posted", "started_at": "2026-11-20T19:30:00Z"}}]

    worker = background_tasks.PlaySessionWorker(Mock(), fake_app(api=api))
    session = {"players": [1], "started_at": "2026-11-20T18:00:00Z", "seen": ["posted"]}
    tracked = worker.tracked_accounts(session, {"1": {"name": "Friend", "tag": "EUW"}, "2": {"name": "Other", "tag": "X"}})
    assert list(tracked) == ["friend#euw"]

    fresh = await worker.new_matches(session, tracked)

    assert [match_id for match_id, _, region in fresh] == ["new"]
    assert set(session["seen"]) == {"old", "new", "posted"}


@pytest.mark.asyncio
async def test_play_session_posts_only_matches_with_a_tracked_account():
    detail = {"players": [{"name": "Friend", "tag": "EUW", "team_id": "Red"}, {"name": "Mate", "tag": "X", "team_id": "Red"},
                          {"name": "Enemy", "tag": "Y", "team_id": "Blue"}]}
    app = fake_app(cache=AsyncMock(return_value=detail))
    channel = SimpleNamespace(send=AsyncMock())
    worker = background_tasks.PlaySessionWorker(Mock(), app)

    await worker.post_match(channel, "m1", "eu", {"friend#euw": ({"name": "Friend", "tag": "EUW"}, True)})

    args, kwargs = app.images.play_match_image.await_args
    assert [p["name"] for p in args[1]] == ["Friend", "Mate"]
    assert [p["name"] for p in kwargs["summary_players"]] == ["Friend"]  # a smurf's recap focuses on the session
    channel.send.assert_awaited_once()

    app.images.play_match_image.reset_mock()
    await worker.post_match(channel, "m1", "eu", {"nobody#x": ({"name": "Nobody", "tag": "X"}, False)})
    app.images.play_match_image.assert_not_awaited()

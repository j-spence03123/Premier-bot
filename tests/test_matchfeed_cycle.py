import json
from datetime import datetime, timedelta, timezone
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import discord
import pytest

from services import matchfeed_cycle
from services.matchfeed_cycle import MatchFeedCycle, RankChange, eligible_feeds, linked_accounts, match_result

STARTED = datetime(2026, 11, 20, 18, tzinfo=timezone.utc)


def player(name, team, puuid=None):
    return {"name": name, "tag": "EU", "team_id": team, "puuid": puuid or name.lower()}


def make_cycle(*, accounts=None, feeds=None, rank_states=None, guild=None, channel=None, api=None, is_cached=False,
               play_match_image=None):
    guild = guild if guild is not None else SimpleNamespace(id=1, get_member=Mock(return_value=SimpleNamespace(
        display_name="Member")))
    channel = channel or SimpleNamespace(send=AsyncMock())
    client = Mock(get_guild=Mock(return_value=guild), get_channel=Mock(return_value=channel))
    app = SimpleNamespace(
        settings=SimpleNamespace(affinity="eu"),
        state=SimpleNamespace(save_matchfeed_progress=Mock(), save_rank_states=Mock()),
        api=SimpleNamespace(cached=api or AsyncMock(return_value=[]), is_cached=Mock(return_value=is_cached)),
        cache=SimpleNamespace(get=AsyncMock(), is_fresh=Mock(return_value=False)),
        history=SimpleNamespace(match_detail=AsyncMock()),
        images=SimpleNamespace(play_match_image=play_match_image or AsyncMock(
            return_value=SimpleNamespace(fp=BytesIO(b"card"))), rank_change_image=AsyncMock()),
        record_clutches=Mock(), record_recap=Mock(),
    )
    pacer = SimpleNamespace(wait=AsyncMock())
    accounts = accounts if accounts is not None else {"1": {"name": "Alice", "tag": "EU"}}
    feeds = feeds if feeds is not None else {"1": {"channel_id": 2, "started_at": "2026-11-01T00:00:00Z"}}
    return MatchFeedCycle(client, app, feeds, accounts, rank_states or {}, pacer=pacer)


def test_an_account_linked_by_two_members_is_one_entry_with_both_user_ids():
    accounts = {"1": {"name": "Alice", "tag": "EU"}, "2": {"name": "Bob", "tag": "EU",
                                                          "smurfs": [{"name": "ALICE", "tag": "eu"}]}}
    linked = linked_accounts(accounts)
    assert set(linked) == {"alice#eu", "bob#eu"}
    assert linked["alice#eu"]["user_ids"] == {"1", "2"}


def test_eligible_feeds_skip_posted_matches_and_feeds_set_up_after_the_match():
    feeds = {
        "posted": {"started_at": "2026-11-01T00:00:00Z", "seen": ["m1"]},
        "later": {"started_at": "2026-11-21T00:00:00Z"},
        "unset": {},
        "ready": {"started_at": "2026-11-01T00:00:00Z", "seen": ["other"]},
    }
    assert [key for key, _ in eligible_feeds(feeds, "m1", STARTED)] == ["ready"]


def test_match_result_reads_the_team_record():
    assert match_result({"won": True, "rounds": {"won": 13, "lost": 7}}) == ("won", "13-7")
    assert match_result({}) == ("lost", "0-0")


def test_level_round_scores_are_a_draw_like_on_the_card():
    assert match_result({"won": False, "rounds": {"won": 12, "lost": 12}}) == ("drew", "12-12")
    assert match_result({"rounds": {"won": 0}}) == ("lost", "0-0")  # a missing score isn't taken for a draw


def test_rank_change_direction():
    change = RankChange("a#eu", ["1"], "A", 15, "Plat 1", 14, "Gold 3", 10, 80, -18)
    assert change.direction == "down"


@pytest.mark.asyncio
async def test_fetch_waits_for_the_pacer_only_when_the_cache_cannot_answer():
    cycle = make_cycle(is_cached=True)
    await cycle.fetch("/path", size=10)
    cycle.pacer.wait.assert_not_awaited()
    cycle.app.api.cached.assert_awaited_once_with("/path", matchfeed_cycle.MATCHFEED_CACHE_SECONDS, size=10)

    cycle.app.api.is_cached.return_value = False
    await cycle.fetch("/path")
    cycle.pacer.wait.assert_awaited_once()


@pytest.mark.asyncio
async def test_collect_candidates_merges_matches_shared_by_two_accounts_and_survives_a_failed_history():
    histories = {
        "Alice": [{"meta": {"id": "m1", "started_at": "2026-11-20T18:00:00Z"}}, {"meta": {"id": None}}],
        "Bob": [{"meta": {"id": "m1", "started_at": "2026-11-20T18:00:00Z"}}],
    }

    async def api(path, ttl, **params):
        name = path.split("/")[-2]
        if name == "Carol":
            raise RuntimeError("API down")
        return histories[name]

    cycle = make_cycle(api=api, accounts={str(i): {"name": name, "tag": "EU"}
                                          for i, name in enumerate(["Alice", "Bob", "Carol"])})
    candidates = await cycle.collect_candidates()
    assert list(candidates) == ["m1"]
    assert candidates["m1"]["account_keys"] == {"alice#eu", "bob#eu"}
    assert candidates["m1"]["started"] == STARTED and candidates["m1"]["region"] == "eu"
    assert cycle.histories["carol#eu"] == []


@pytest.mark.asyncio
async def test_build_post_picks_the_side_with_more_linked_players():
    accounts = {"1": {"name": "Alice", "tag": "EU"}, "2": {"name": "Bob", "tag": "EU"}, "3": {"name": "Cat", "tag": "EU"}}
    cycle = make_cycle(accounts=accounts)
    players = [player("Alice", "Red"), player("Bob", "Blue"), player("Cat", "Blue"), player("Stranger", "Blue")]
    detail = {"players": players, "teams": [{"team_id": "Red", "won": True, "rounds": {"won": 13, "lost": 9}},
                                            {"team_id": "Blue", "won": False, "rounds": {"won": 9, "lost": 13}}]}
    groups = matchfeed_cycle.group_registered_players(players, cycle.linked)
    feed = cycle.feeds["1"]

    post = await cycle.build_post("1", feed, "m1", detail, groups)

    assert post.team_id == "Blue" and (post.result_word, post.score) == ("lost", "9-13")
    assert [p["name"] for p in post.players] == ["Bob", "Cat"]
    assert len(post.team_players) == 3 and sorted(post.mentions) == ["2", "3"]
    assert post.squad_members == {"2": "Bob", "3": "Cat"}
    cycle.app.state.save_matchfeed_progress.assert_not_called()


@pytest.mark.asyncio
async def test_build_post_counts_only_the_players_in_this_server_when_picking_a_side():
    # Blue has more linked players overall, but only Bob of them is in this server, level with Alice on Red.
    accounts = {"1": {"name": "Alice", "tag": "EU"}, "2": {"name": "Bob", "tag": "EU"}, "3": {"name": "Cat", "tag": "EU"},
                "4": {"name": "Dan", "tag": "EU"}}
    members = {1: SimpleNamespace(display_name="Al"), 2: SimpleNamespace(display_name="Bo")}
    guild = SimpleNamespace(id=1, get_member=members.get,
                            fetch_member=AsyncMock(side_effect=discord.NotFound(Mock(status=404), "gone")))
    cycle = make_cycle(accounts=accounts, guild=guild)
    players = [player("Alice", "Red"), player("Bob", "Blue"), player("Cat", "Blue"), player("Dan", "Blue")]
    detail = {"players": players, "teams": [{"team_id": "Red", "won": True, "rounds": {"won": 13, "lost": 9}},
                                            {"team_id": "Blue", "won": False, "rounds": {"won": 9, "lost": 13}}]}
    post = await cycle.build_post("1", cycle.feeds["1"], "m1", detail,
                                  matchfeed_cycle.group_registered_players(players, cycle.linked))
    assert post.team_id == "Red" and post.mentions == ["1"]


@pytest.mark.asyncio
async def test_build_post_retries_next_poll_when_discord_cannot_say_who_is_in_the_server():
    outage = discord.HTTPException(Mock(status=503), "unavailable")
    guild = SimpleNamespace(id=1, get_member=Mock(return_value=None), fetch_member=AsyncMock(side_effect=outage))
    cycle = make_cycle(guild=guild)
    players = [player("Alice", "Red")]
    groups = matchfeed_cycle.group_registered_players(players, cycle.linked)
    feed = cycle.feeds["1"]

    assert await cycle.build_post("1", feed, "m1", {"players": players}, groups) is None
    assert "seen" not in feed
    cycle.app.state.save_matchfeed_progress.assert_not_called()
    # The failure is remembered for the rest of the poll rather than asked again.
    assert await cycle.build_post("1", feed, "m1", {"players": players}, groups) is None
    guild.fetch_member.assert_awaited_once()

    # Next poll Discord answers, and the match is posted.
    guild.fetch_member = AsyncMock(return_value=SimpleNamespace(display_name="Al"))
    cycle = make_cycle(guild=guild, feeds={"1": feed})
    post = await cycle.build_post("1", feed, "m1", {"players": players}, groups)
    assert post is not None and post.mentions == ["1"]


@pytest.mark.asyncio
async def test_build_post_prefers_the_winners_when_both_sides_have_one_linked_player():
    accounts = {"1": {"name": "Alice", "tag": "EU"}, "2": {"name": "Bob", "tag": "EU"}}
    cycle = make_cycle(accounts=accounts)
    players = [player("Alice", "Red"), player("Bob", "Blue")]
    detail = {"players": players, "teams": [{"team_id": "Red", "won": False}, {"team_id": "Blue", "won": True}]}
    post = await cycle.build_post("1", cycle.feeds["1"], "m1", detail,
                                  matchfeed_cycle.group_registered_players(players, cycle.linked))
    assert post.team_id == "Blue" and post.result_word == "won"


@pytest.mark.asyncio
async def test_build_post_marks_the_match_seen_when_nobody_in_it_is_in_the_server():
    guild = SimpleNamespace(id=1, get_member=Mock(return_value=None),
                            fetch_member=AsyncMock(side_effect=discord.NotFound(Mock(status=404), "gone")))
    cycle = make_cycle(guild=guild)
    players = [player("Alice", "Red")]
    feed = cycle.feeds["1"]
    post = await cycle.build_post("1", feed, "m1", {"players": players},
                                  matchfeed_cycle.group_registered_players(players, cycle.linked))
    assert post is None and feed["seen"] == ["m1"]
    cycle.app.state.save_matchfeed_progress.assert_called_once_with(cycle.feeds, "1")


@pytest.mark.asyncio
async def test_build_post_retries_later_when_the_server_is_unavailable():
    cycle = make_cycle()
    cycle.client.get_guild.return_value = None
    players = [player("Alice", "Red")]
    feed = cycle.feeds["1"]
    post = await cycle.build_post("1", feed, "m1", {"players": players},
                                  matchfeed_cycle.group_registered_players(players, cycle.linked))
    assert post is None and "seen" not in feed


def test_mark_seen_keeps_the_most_recent_match_ids():
    cycle = make_cycle()
    feed = {"seen": [str(i) for i in range(matchfeed_cycle.SEEN_LIMIT)]}
    cycle.mark_seen("1", feed, "new")
    assert len(feed["seen"]) == matchfeed_cycle.SEEN_LIMIT and feed["seen"][0] == "1" and feed["seen"][-1] == "new"


def feed_post(cycle, guild_key, channel):
    alice = {**player("Alice", "Red"), "is_smurf": False}
    return matchfeed_cycle.FeedPost(
        guild_key=guild_key, feed={"started_at": "2026-11-01T00:00:00Z"}, channel=channel, mentions=["1"],
        team_id="Red", players=[alice], team_players=[alice], result_word="won", score="13-7",
        discord_names={"alice#eu": "Al"}, squad_members={"1": "Alice"})


@pytest.mark.asyncio
async def test_identical_cards_are_rendered_once_and_a_failed_post_is_retried_next_poll():
    cycle = make_cycle()
    working = SimpleNamespace(id=7, send=AsyncMock(return_value=SimpleNamespace(id=99)))
    broken = SimpleNamespace(send=AsyncMock(side_effect=discord.HTTPException(Mock(status=500), "boom")))
    posts = [feed_post(cycle, "1", working), feed_post(cycle, "2", broken)]
    detail = {"players": posts[0].players, "metadata": {"map": {"name": "Bind"}, "game_length_in_ms": 1_800_000}}

    await cycle.post_match("m1", STARTED, detail, posts)

    cycle.app.images.play_match_image.assert_awaited_once()
    assert working.send.await_args.kwargs["content"] == "<@1> won 13-7 on Bind!"
    assert posts[0].feed["seen"] == ["m1"] and posts[0].feed["match_counts"]["sessions"]
    last = posts[0].feed["last_post"]  # what /recap rebuilds the card from
    assert (last["match_id"], last["channel_id"], last["message_id"], last["team_id"]) == ("m1", 7, 99, "Red")
    assert last["players"] == [{"key": "alice#eu", "is_smurf": False}] and last["discord_names"] == {"alice#eu": "Al"}
    assert last["content"] == "<@1> won 13-7 on Bind!" and last["footer"] == "First solo game of this session"
    assert json.loads(json.dumps(last)) == last
    assert "seen" not in posts[1].feed and "match_counts" not in posts[1].feed and "last_post" not in posts[1].feed
    cycle.app.state.save_matchfeed_progress.assert_called_once_with(cycle.feeds, "1")


@pytest.mark.asyncio
async def test_a_posted_cards_recap_is_saved_for_the_website():
    recap = {"headline": "Al carries", "body": "@Al did it all.", "ai": True}
    cycle = make_cycle(play_match_image=AsyncMock(return_value=SimpleNamespace(fp=BytesIO(b"card"), recap=recap)))
    working = SimpleNamespace(id=7, send=AsyncMock(return_value=SimpleNamespace(id=99)))
    broken = SimpleNamespace(send=AsyncMock(side_effect=discord.HTTPException(Mock(status=500), "boom")))
    posts = [feed_post(cycle, "1", working), feed_post(cycle, "2", broken)]
    detail = {"players": posts[0].players, "metadata": {"map": {"name": "Bind"}, "game_length_in_ms": 1_800_000}}

    await cycle.post_match("m1", STARTED, detail, posts)

    # Only the post that went out is saved; the failed one is retried, and saved, next poll.
    cycle.app.record_recap.assert_called_once_with("m1", STARTED, "1", recap, "constructive")

    # A recap that can't be saved doesn't undo the post.
    cycle = make_cycle(play_match_image=AsyncMock(return_value=SimpleNamespace(fp=BytesIO(b"card"), recap=recap)))
    cycle.app.record_recap.side_effect = OSError("disk full")
    post = feed_post(cycle, "1", working)
    await cycle.post_match("m2", STARTED, detail, [post])
    assert post.feed["seen"] == ["m2"]


@pytest.mark.asyncio
async def test_first_rank_check_saves_the_rank_without_posting_a_change():
    cycle = make_cycle(api=AsyncMock(return_value={"current": {"tier": {"id": 12, "name": "Gold 1"}, "rr": 40}}))
    changes, updates = await cycle.check_ranks()
    assert changes == [] and updates == {"alice#eu": {"tier_id": 12, "tier_name": "Gold 1", "rr": 40}}


@pytest.mark.asyncio
async def test_an_unchanged_rank_needs_no_save_and_a_missing_tier_is_skipped():
    saved = {"tier_id": 12, "tier_name": "Gold 1", "rr": 40}
    cycle = make_cycle(rank_states={"alice#eu": dict(saved)},
                       api=AsyncMock(return_value={"current": {"tier": {"id": 12, "name": "Gold 1"}, "rr": 40}}))
    assert await cycle.check_ranks() == ([], {})
    cycle.app.api.cached.return_value = {"current": {}}
    assert await cycle.check_ranks() == ([], {})


@pytest.mark.asyncio
async def test_a_derank_is_posted_to_servers_with_the_player():
    async def api(path, ttl, **params):
        if "stored-matches" in path:
            return []
        return {"current": {"tier": {"id": 11, "name": "Silver 3"}, "rr": 80, "last_change": -20}}

    cycle = make_cycle(rank_states={"alice#eu": {"tier_id": 12, "tier_name": "Gold 1", "rr": 5}}, api=api)
    cycle.app.images.rank_change_image.return_value = SimpleNamespace(fp=BytesIO(b"rank"))
    channel = cycle.client.get_channel.return_value

    await cycle.run()

    change = cycle.app.images.rank_change_image.await_args.args
    assert change[:6] == ("Alice", 12, "Gold 1", 11, "Silver 3", "down")
    assert channel.send.await_args.kwargs["content"] == "<@1> deranked!"
    cycle.app.state.save_rank_states.assert_called_once()
    assert cycle.rank_states["alice#eu"]["tier_id"] == 11


def rank_api(tier_id, tier_name):
    async def api(path, ttl, **params):
        if "stored-matches" in path:
            return []
        return {"current": {"tier": {"id": tier_id, "name": tier_name}, "rr": 80, "last_change": -20}}
    return api


@pytest.mark.asyncio
async def test_a_rank_change_stays_pending_in_a_server_until_it_is_delivered_there():
    feeds = {"1": {"channel_id": 2, "started_at": "2026-11-01T00:00:00Z"},
             "2": {"channel_id": 3, "started_at": "2026-11-01T00:00:00Z"}}
    cycle = make_cycle(rank_states={"alice#eu": {"tier_id": 12, "tier_name": "Gold 1", "rr": 5}}, feeds=feeds,
                       api=rank_api(11, "Silver 3"))
    cycle.app.images.rank_change_image.return_value = SimpleNamespace(fp=BytesIO(b"rank"))
    working = SimpleNamespace(send=AsyncMock())
    broken = SimpleNamespace(send=AsyncMock(side_effect=discord.HTTPException(Mock(status=500), "boom")))
    cycle.client.get_channel.side_effect = {2: working, 3: broken}.get

    await cycle.run()

    working.send.assert_awaited_once()
    cycle.app.images.rank_change_image.assert_awaited_once()  # one render for both servers
    assert feeds["1"]["pending_rank_changes"] == []
    assert [entry["change"]["to_name"] for entry in feeds["2"]["pending_rank_changes"]] == ["Silver 3"]
    assert cycle.rank_states["alice#eu"]["tier_id"] == 11  # the rank still moves on

    # Next poll the rank hasn't changed again, so only server 2's pending announcement goes out.
    rank_states = cycle.rank_states
    cycle = make_cycle(rank_states=rank_states, feeds=feeds, api=rank_api(11, "Silver 3"))
    cycle.app.images.rank_change_image.return_value = SimpleNamespace(fp=BytesIO(b"rank"))
    fixed = SimpleNamespace(send=AsyncMock())
    cycle.client.get_channel.side_effect = {2: working, 3: fixed}.get
    await cycle.run()
    working.send.assert_awaited_once()
    assert fixed.send.await_args.kwargs["content"] == "<@1> deranked!"
    assert feeds["2"]["pending_rank_changes"] == []
    cycle.app.state.save_matchfeed_progress.assert_called_with(feeds, "2")


@pytest.mark.asyncio
async def test_pending_rank_changes_wait_out_outages_and_drop_for_players_who_left():
    change = RankChange("alice#eu", ["1"], "Alice", 12, "Gold 1", 13, "Gold 2", 90, 10, 20)
    now = STARTED + timedelta(hours=1)
    entry = {"change": matchfeed_cycle.asdict(change), "detected_at": STARTED.isoformat()}

    async def pending_after(guild=None, *, client_guild=True, render=None, at=now):
        cycle = make_cycle(guild=guild, feeds={"1": {"channel_id": 2, "pending_rank_changes": [dict(entry)]}})
        if not client_guild:
            cycle.client.get_guild.return_value = None
        cycle.app.images.rank_change_image.side_effect = render
        cycle.app.images.rank_change_image.return_value = SimpleNamespace(fp=BytesIO(b"rank"))
        await cycle.post_pending_rank_changes(at)
        return cycle.feeds["1"]["pending_rank_changes"]

    outage = discord.HTTPException(Mock(status=503), "unavailable")
    unreachable = SimpleNamespace(id=1, get_member=Mock(return_value=None), fetch_member=AsyncMock(side_effect=outage))
    left = SimpleNamespace(id=1, get_member=Mock(return_value=None),
                           fetch_member=AsyncMock(side_effect=discord.NotFound(Mock(status=404), "gone")))
    assert len(await pending_after(unreachable)) == 1        # Discord couldn't say: retried
    assert len(await pending_after(client_guild=False)) == 1  # the server isn't available: retried
    assert len(await pending_after(render=RuntimeError("no font"))) == 1  # the card didn't render: retried
    assert await pending_after(left) == []                     # confirmed gone: nothing to announce there
    assert await pending_after(unreachable, at=STARTED + matchfeed_cycle.RANK_CHANGE_RETRY + timedelta(minutes=1)) == []
    assert await pending_after() == []                         # delivered


def test_a_rank_change_is_queued_once_per_server_and_bad_saved_copies_are_ignored():
    change = RankChange("alice#eu", ["1"], "Alice", 12, "Gold 1", 13, "Gold 2", 90, 10, 20)
    cycle = make_cycle()
    cycle.queue_rank_changes([change], STARTED)
    cycle.queue_rank_changes([change], STARTED)  # e.g. found again after a crash before the rank was saved
    assert len(cycle.feeds["1"]["pending_rank_changes"]) == 1
    assert RankChange.from_saved(matchfeed_cycle.asdict(change)) == change
    assert RankChange.from_saved({"riot_key": "a#eu"}) is None and RankChange.from_saved("junk") is None

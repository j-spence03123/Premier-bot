"""The website's data path end to end: the bot's sync publishes, the server's views read.

These run the real SiteSync against the synthetic demo world (fake HenrikDev, fake Discord server), so they
cover the checks the site promises: one feed entry per match, per-account stats, unlinking, and keeping the
last good data when a sync fails.
"""

import copy
import json
import re
import sqlite3
from contextlib import closing
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock

import discord
import pytest

from services import site_sync
from services.site_sync import RequestBudget, SiteSync
from services.valorant_api import ValorantAPIError
from website.build import DETAIL_VERSION
from website.demo import MEMBERS, DemoWorld, demo_sync
from website.store import SiteStore, StoreUnavailable, open_reader
from website.views import NotFound, SiteView, tier_name

NOW = datetime(2026, 12, 10, 12, 0, tzinfo=timezone.utc)
UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")


@pytest.fixture(scope="module")
def world():
    return DemoWorld(NOW)


@pytest.fixture
def store(tmp_path):
    return SiteStore(tmp_path / "site.sqlite3")


async def sync(world, store, registry=None, *, guild=None, now=NOW):
    registry = world.registry() if registry is None else registry
    return await demo_sync(world, store, registry=lambda: copy.deepcopy(registry), guild=guild).run(now)


def read(store, build):
    with open_reader(store.path) as reader:
        return build(SiteView(reader))


def member_slug(store, name):
    return next(player for player in read(store, lambda view: view.players()) if player["display_name"] == name)


def match_ids_played_together(world, *names):
    """Matches where every one of these demo accounts played."""
    sets = [{item["meta"]["id"] for item in world.accounts[name.casefold()]["matches"]} for name in names]
    return set.intersection(*sets)


# ---------- The four promised checks ----------
async def test_two_linked_accounts_in_one_match_make_one_feed_entry(world, store):
    assert await sync(world, store)
    overview = read(store, lambda view: view.overview())

    ids = [match["id"] for match in overview["matches"]]
    assert len(ids) == len(set(ids))
    shared = [match for match in overview["matches"] if len(match["squad"]) >= 2]
    assert shared, "the demo should have squad games with several linked accounts"
    for match in shared:
        profiles = {(line["player"]["member"], line["player"]["account"]) for line in match["squad"]}
        assert len(profiles) == len(match["squad"])  # each linked player once, linked to their own profile
    # And a match two squad accounts played is stored once, with a row for each of them.
    with closing(sqlite3.connect(store.path)) as db:
        rows = db.execute("SELECT match_id, COUNT(*) FROM match_players GROUP BY match_id HAVING COUNT(*) > 1").fetchall()
        assert rows
        assert db.execute("SELECT COUNT(*) FROM matches").fetchone()[0] == \
            db.execute("SELECT COUNT(DISTINCT match_id) FROM match_players").fetchone()[0]


async def test_switching_accounts_changes_the_profile_stats(world, store):
    assert await sync(world, store)
    ash = member_slug(store, "Ash")
    main_slug, smurf_slug = [account["account"] for account in ash["accounts"]]
    assert [account["slot"] for account in ash["accounts"]] == ["main", "smurf"]

    main = read(store, lambda view: view.profile(ash["member"]))
    smurf = read(store, lambda view: view.profile(ash["member"], smurf_slug))

    assert main["selected"] == main_slug and smurf["selected"] == smurf_slug
    assert main["rank"]["tier"] != smurf["rank"]["tier"]
    assert main["form"]["kd"] != smurf["form"]["kd"]
    main_ids = {match["id"] for match in main["matches"]}
    smurf_ids = {match["id"] for match in smurf["matches"]}
    assert main_ids and smurf_ids and not main_ids & smurf_ids
    expected = {item["meta"]["id"] for item in world.accounts["ashsmurfdemo"]["matches"]}
    assert smurf_ids == expected
    assert {point["match_id"] for point in smurf["rank_history"]} <= expected
    with pytest.raises(NotFound):
        read(store, lambda view: view.profile(ash["member"], "not-an-account"))


async def test_unlinking_removes_the_account_from_the_site_after_the_next_sync(world, store):
    registry = world.registry()
    assert await sync(world, store, registry)
    cinder = member_slug(store, "Cinder")
    gone_slug = cinder["accounts"][2]["account"]
    gone_matches = {item["meta"]["id"] for item in world.accounts["cinderthirddemo"]["matches"]}
    others = {item["meta"]["id"] for name in ("cinderdemo", "cinderaltdemo") + tuple(
        account[0].casefold() for member in MEMBERS if member["name"] != "Cinder" for account in member["accounts"])
        for item in world.accounts[name]["matches"]}
    only_theirs = gone_matches - others

    registry["1003"]["smurfs"].pop()  # /unlink of Cinder's second smurf
    del registry["1002"]  # Bramble unlinks entirely
    assert await sync(world, store, registry)

    players = read(store, lambda view: view.players())
    assert "Bramble" not in {player["display_name"] for player in players}
    cinder_now = next(player for player in players if player["display_name"] == "Cinder")
    assert gone_slug not in {account["account"] for account in cinder_now["accounts"]}
    with pytest.raises(NotFound):
        read(store, lambda view: view.profile(cinder["member"], gone_slug))
    feed = read(store, lambda view: view.overview())
    for match in feed["matches"]:
        assert all(line["player"]["display_name"] != "Bramble" for line in match["squad"])
    for match_id in only_theirs:
        with pytest.raises(NotFound):
            read(store, lambda view, match_id=match_id: view.match(match_id))
    with closing(sqlite3.connect(store.path)) as db:
        puuids = {row[0] for row in db.execute("SELECT DISTINCT puuid FROM match_players")}
        puuids |= {row[0] for row in db.execute("SELECT DISTINCT puuid FROM rank_history")}
    assert world.accounts["cinderthirddemo"]["puuid"] not in puuids
    assert world.accounts["brambledemo"]["puuid"] not in puuids


async def test_a_sync_says_whose_match_history_it_really_checked(world, store, monkeypatch):
    """Cash outs wait on this: a sync publishes even without the histories it couldn't get."""
    def checked():
        with open_reader(store.path) as reader:
            return reader.history_checked()

    ash, bramble = (world.accounts[name]["puuid"] for name in ("ashdemo", "brambledemo"))
    assert await sync(world, store)
    first = checked()
    assert first[ash] == first[bramble] == "2026-12-10T11:45:00Z"  # a saved response may be up to 15 minutes old

    respond = DemoWorld.response

    def down_for_bramble(self, path, params):
        if "stored-matches" in path and "brambledemo" in path.casefold():
            raise ValorantAPIError(503, "down")
        return respond(self, path, params)

    monkeypatch.setattr(DemoWorld, "response", down_for_bramble)
    assert await sync(world, store, now=NOW + timedelta(hours=2))
    assert checked()[ash] == "2026-12-10T13:45:00Z" and checked()[bramble] == first[bramble]

    registry = world.registry()
    del registry["1002"]
    assert await sync(world, store, registry, now=NOW + timedelta(hours=3))
    assert bramble not in checked()


async def test_a_failed_sync_keeps_the_previous_dashboard(world, store):
    assert await sync(world, store)
    before = read(store, lambda view: (view.overview(), view.players()))
    good = read(store, lambda view: view.status())

    broken = SimpleNamespace(get_guild=lambda guild_id: None)  # the bot can't see the server
    failed = SiteSync(broken, SimpleNamespace(state=SimpleNamespace(load_accounts=lambda: {})), store, "1",
                      budget=RequestBudget(5))
    assert not await failed.run(datetime(2026, 12, 10, 12, 5, tzinfo=timezone.utc))

    status = read(store, lambda view: view.status())
    assert status["last_sync_failed"] is True
    assert status["last_success_at"] == good["last_success_at"]
    assert status["last_attempt_at"] == "2026-12-10T12:05:00Z"
    assert read(store, lambda view: (view.overview(), view.players())) == before

    # The next good sync clears the warning.
    assert await sync(world, store, now=datetime(2026, 12, 10, 12, 10, tzinfo=timezone.utc))
    assert read(store, lambda view: view.status())["last_sync_failed"] is False


async def test_an_unreadable_registry_or_discord_outage_fails_without_publishing(world, store):
    assert await sync(world, store)
    before = read(store, lambda view: view.players())

    def unreadable():
        raise json.JSONDecodeError("bad", "", 0)

    app = SimpleNamespace(state=SimpleNamespace(load_accounts=unreadable))
    assert not await SiteSync(SimpleNamespace(), app, store, "1", budget=RequestBudget(5)).run(NOW)

    class Outage:
        name = "Squad"

        def get_member(self, user_id):
            return None

        async def fetch_member(self, user_id):
            raise discord.HTTPException(SimpleNamespace(status=503, reason="Unavailable"), "down")

    assert not await sync(world, store, guild=Outage())
    assert read(store, lambda view: view.players()) == before  # not "everyone left"


# ---------- Directory scope, identity and privacy ----------
async def test_directory_follows_the_server_and_handles_old_registrations(world, store):
    assert await sync(world, store)
    players = read(store, lambda view: view.players())
    names = [player["display_name"] for player in players]
    assert "Gone" not in names  # registered, but no longer in the server
    dusk = next(player for player in players if player["display_name"] == "Dusk")  # no PUUID in accounts.json
    profile = read(store, lambda view: view.profile(dusk["member"]))
    assert profile["matches"] and profile["rank"]["tier"]["name"]
    ember = next(player for player in players if player["display_name"] == "Ember")
    assert ember["accounts"][0]["rank"] is None  # shown as unavailable, not as Unrated


async def test_profile_urls_survive_a_riot_id_change(store):
    world = DemoWorld(NOW)  # this test renames an account, so it gets its own world
    registry = world.registry()
    assert await sync(world, store, registry)
    flint = member_slug(store, "Flint")

    account = world.accounts.pop("flintdemo")
    account["name"] = "FlintRenamed"
    world.accounts["flintrenamed"] = account
    registry["1006"]["name"] = "FlintRenamed"
    assert await sync(world, store, registry)

    again = member_slug(store, "Flint")
    assert again["member"] == flint["member"]
    assert again["accounts"][0]["account"] == flint["accounts"][0]["account"]
    assert again["accounts"][0]["riot_id"] == "FlintRenamed#DEMO"


async def test_pages_never_contain_puuids_or_discord_ids(world, store):
    assert await sync(world, store)

    def everything(view):
        pages = [view.status(), view.overview(), view.players()]
        for player in view.players():
            for account in player["accounts"]:
                pages.append(view.profile(player["member"], account["account"]))
        for match in view.overview()["matches"]:
            pages.append(view.match(match["id"]))
        return json.dumps(pages)

    text = read(store, everything)
    puuids = {account["puuid"] for account in world.accounts.values()}
    assert not puuids & set(UUID.findall(text))
    for member in MEMBERS:
        assert f'"{member["id"]}"' not in text


async def test_match_page_has_both_teams_rounds_and_squad_links(world, store):
    assert await sync(world, store)
    overview = read(store, lambda view: view.overview())
    detailed = next(match for match in overview["matches"] if match["has_detail"])
    page = read(store, lambda view: view.match(detailed["id"]))

    assert [team["squad_side"] for team in page["teams"]] == [True, False]
    assert sum(len(team["players"]) for team in page["teams"]) == 10
    squad = [player for team in page["teams"] for player in team["players"] if player["squad"]]
    assert {player["squad"]["account"] for player in squad} == {line["player"]["account"] for line in detailed["squad"]}
    assert len(page["rounds"]) == page["score"]["us"] + page["score"]["them"]
    assert sum(item["squad_won"] for item in page["rounds"]) == page["score"]["us"]

    bare = next(match for match in read(store, lambda view: view.overview())["matches"] if not match["has_detail"])
    bare_page = read(store, lambda view: view.match(bare["id"]))
    assert bare_page["teams"] == [] and bare_page["rounds"] == [] and bare_page["squad"]
    with pytest.raises(NotFound):
        read(store, lambda view: view.match("00000000-0000-0000-0000-000000000000"))


async def test_players_are_listed_by_their_main_accounts_rank(world, store):
    assert await sync(world, store)
    players = read(store, lambda view: view.players())
    mains = [next(account for account in player["accounts"] if account["slot"] == "main") for player in players]
    order = [((main["rank"] or {}).get("tier") or {}).get("id") or 0 for main in mains]
    assert order == sorted(order, reverse=True) and len(set(order)) > 1
    for higher, lower in zip(mains, mains[1:]):
        if (higher["rank"] or {}).get("tier") and (lower["rank"] or {}).get("tier") \
                and higher["rank"]["tier"]["id"] == lower["rank"]["tier"]["id"]:
            assert (higher["rank"]["rr"] or 0) >= (lower["rank"]["rr"] or 0)


async def test_overview_form_and_rank_changes_give_their_sample(world, store):
    assert await sync(world, store)
    overview = read(store, lambda view: view.overview())
    form = overview["form"]
    assert form["sample"] == len(overview["matches"])
    assert form["from"] <= form["to"]
    assert form["wins"] + form["losses"] + form["other"] == form["sample"]
    for change in overview["rank_changes"]:
        assert change["direction"] == ("up" if change["to"]["id"] > change["from"]["id"] else "down")
    # One change per member, the newest first, from main accounts only, three at most.
    changes = overview["rank_changes"]
    members = [change["player"]["member"] for change in changes]
    assert 0 < len(changes) <= 3 and len(set(members)) == len(members)
    assert all(change["player"]["slot"] == "main" for change in changes)
    assert [change["date"] for change in changes] == sorted((change["date"] for change in changes), reverse=True)


async def test_backfill_runs_once_and_history_is_kept(world, store):
    assert await sync(world, store)
    state = store.sync_state()
    assert len(state["pages"]) == 13  # every linked demo account, the Premier-only players included
    assert all(pages == {"matches": None, "rr": None} for pages in state["pages"].values())  # every history complete
    with closing(sqlite3.connect(store.path)) as db:
        before = db.execute("SELECT COUNT(*) FROM matches").fetchone()[0]
    # A later sync with no budget at all still publishes, and keeps what it can't refetch.
    app_sync = demo_sync(world, store)
    app_sync.budget = RequestBudget(0)
    assert await app_sync.run(NOW)
    with closing(sqlite3.connect(store.path)) as db:
        assert db.execute("SELECT COUNT(*) FROM matches").fetchone()[0] == before
    ash = member_slug(store, "Ash")
    profile = read(store, lambda view: view.profile(ash["member"]))
    assert profile["rank"] is not None  # carried forward
    assert profile["totals"]["complete"] is True


def _busiest(world, count=1):
    """The demo accounts with the most matches, as the sync's backfill takes them."""
    accounts = sorted(world.accounts.values(), key=lambda item: len(item["matches"]), reverse=True)[:count]
    return {item["puuid"]: ({"name": item["name"], "tag": item["tag"]}, "eu") for item in accounts}, accounts


async def test_backfill_pages_through_the_whole_history_across_syncs(world, store, monkeypatch):
    monkeypatch.setattr(site_sync, "BACKFILL_SIZE", 4)
    accounts, (busiest,) = _busiest(world)
    assert len(busiest["matches"]) > 3 * 4 and len(busiest["points"]) > 3 * 4  # several pages of each
    puuid = busiest["puuid"]
    pages = {puuid: {"matches": 1, "rr": 1}}
    sync_ = demo_sync(world, store)

    # Out of budget mid-way: match and RR pages take turns, and the next sync carries on from there.
    sync_.budget = RequestBudget(3)
    first = await sync_.backfill(accounts, pages)
    assert pages[puuid] == {"matches": 3, "rr": 2}
    assert len(first[puuid][0]) == 8 and len(first[puuid][1]) == 4

    sync_.budget = RequestBudget(1000)
    rest = await sync_.backfill(accounts, pages)
    assert pages[puuid] == {"matches": None, "rr": None}
    games = {match["match_id"] for match, _ in first[puuid][0] + rest[puuid][0]}
    assert games == {item["meta"]["id"] for item in busiest["matches"]}
    assert len(first[puuid][1]) + len(rest[puuid][1]) == len(busiest["points"])

    # A finished history costs nothing on later syncs.
    sync_.budget = RequestBudget(1000)
    assert await sync_.backfill(accounts, pages) == {puuid: ([], [])}
    assert sync_.budget.left == 1000


async def test_backfill_gives_every_account_a_turn(world, store, monkeypatch):
    monkeypatch.setattr(site_sync, "BACKFILL_SIZE", 4)
    accounts, _ = _busiest(world, 2)
    pages = {puuid: {"matches": 1, "rr": 1} for puuid in accounts}
    sync_ = demo_sync(world, store)
    sync_.budget = RequestBudget(4)
    await sync_.backfill(accounts, pages)
    assert all(item == {"matches": 2, "rr": 2} for item in pages.values())


async def test_backfill_stops_at_the_end_and_retries_failures_next_sync(monkeypatch):
    monkeypatch.setattr(site_sync, "BACKFILL_SIZE", 2)
    errors = {}

    async def cached(path, ttl, **params):
        if params["page"] in errors:
            raise errors[params["page"]]
        return [{}] * 2 if params["page"] < 3 else []

    api = SimpleNamespace(recent=lambda path, max_age, **params: (False, None), is_cached=lambda path, **params: False,
                          cached=cached)
    sync_ = SiteSync(SimpleNamespace(), SimpleNamespace(api=api), None, "1", budget=RequestBudget(100),
                     pacer=SimpleNamespace(wait=AsyncMock()))
    account = {"name": "A", "tag": "B"}
    assert await sync_.history_page("matches", account, "eu", 1) == ("more", [{}, {}])
    assert (await sync_.history_page("rr", account, "eu", 3))[0] == "end"  # an empty page
    errors[2] = ValorantAPIError(404, "Not found")
    assert await sync_.history_page("matches", account, "eu", 2) == ("end", [])  # past the end
    errors[1] = ValorantAPIError(404, "Not found")
    assert await sync_.history_page("matches", account, "eu", 1) == ("later", [])  # the player isn't found
    errors[2] = ValorantAPIError(503, "Down")
    assert await sync_.history_page("matches", account, "eu", 2) == ("later", [])
    pages = {"P": {"matches": 2, "rr": None}}
    await sync_.backfill({"P": (account, "eu")}, pages)
    assert pages == {"P": {"matches": 2, "rr": None}}  # tried again next time
    sync_.budget = RequestBudget(0)
    assert await sync_.history_page("matches", account, "eu", 3) == ("later", [])


async def test_partly_backfilled_accounts_say_older_games_are_still_loading(world, store):
    assert await sync(world, store)
    with closing(sqlite3.connect(store.path)) as db, db:
        db.execute("UPDATE history_pages SET matches_page = 4")
    ash = member_slug(store, "Ash")
    assert read(store, lambda view: view.profile(ash["member"]))["totals"]["complete"] is False
    assert store.sync_state()["pages"][next(iter(store.sync_state()["pages"]))]["matches"] == 4


def test_the_old_once_only_backfill_carries_on_from_page_three(tmp_path):
    path = tmp_path / "site.sqlite3"
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("CREATE TABLE backfills (puuid TEXT PRIMARY KEY, done_at TEXT NOT NULL)")
        db.execute("INSERT INTO backfills VALUES ('p1', '2026-12-01T00:00:00Z')")
    store = SiteStore(path)
    assert store.sync_state()["pages"] == {"p1": {"matches": 3, "rr": 3}}
    with closing(sqlite3.connect(path)) as db:
        assert db.execute("SELECT name FROM sqlite_master WHERE name = 'backfills'").fetchone() is None
    assert store.sync_state()["pages"] == {"p1": {"matches": 3, "rr": 3}}  # migrated once


# ---------- Request budget ----------
async def test_sync_requests_stay_within_the_budget_and_reuse_saved_responses():
    api = SimpleNamespace(recent=lambda path, max_age, **params: (True, {"saved": True}) if path == "/saved" else (False, None),
                          is_cached=lambda path, **params: False, cached=AsyncMock(return_value={"new": True}))
    pacer = SimpleNamespace(wait=AsyncMock())
    sync_ = SiteSync(SimpleNamespace(), SimpleNamespace(api=api), None, "1", budget=RequestBudget(1), pacer=pacer)

    assert await sync_.get("/saved", 60) == {"saved": True}
    assert await sync_.get("/v3/mmr/a", 60) == {"new": True}
    assert await sync_.get("/v3/mmr/b", 60) is None  # out of budget, nothing saved
    assert api.cached.await_count == 1 and pacer.wait.await_count == 1
    assert sync_.budget.skipped == 1

    api.cached = AsyncMock(side_effect=RuntimeError("boom"))
    sync_.budget = RequestBudget(1)
    assert await sync_.get("/v3/mmr/c", 60) is None


def test_store_reader_reports_a_missing_store(tmp_path):
    with pytest.raises(StoreUnavailable):
        with open_reader(tmp_path / "nope.sqlite3"):
            pass


def test_tier_names():
    assert [tier_name(tier) for tier in (0, 3, 5, 6, 24, 26, 27, None)] == [
        "Unrated", "Iron 1", "Iron 3", "Bronze 1", "Immortal 1", "Immortal 3", "Radiant", None]


async def test_match_pages_split_the_scoreboard_by_half_and_overtime(world, store):
    assert await sync(world, store)
    overview = read(store, lambda view: view.overview())
    pages = [read(store, lambda view, match_id=match["id"]: view.match(match_id)) for match in overview["matches"]]
    pages = [page for page in pages if page["teams"]]
    overtime = next(page for page in pages if max(page["score"]["us"], page["score"]["them"]) > 13)
    regulation = next(page for page in pages if max(page["score"]["us"], page["score"]["them"]) == 13)
    assert overtime["periods"] == ["first", "second", "overtime"] and regulation["periods"] == ["first", "second"]
    for player in (player for team in overtime["teams"] for player in team["players"]):
        periods = player["periods"]
        assert set(periods) == {"first", "second", "overtime"}
        # The halves and overtime add up to the match, from the same code as /recent; Riot's PS is match-only.
        assert sum(stats["k"] for stats in periods.values()) == player["k"]
        assert all(stats["prs"]["tier"] and "ps" not in stats for stats in periods.values())


async def test_unrated_has_its_icon_and_the_unused_tiers_have_none(world, store):
    assert await sync(world, store)
    unrated, unused, gold = read(store, lambda view: (view.tier(0), view.tier(1), view.tier(12)))
    assert unrated["name"] == "Unrated" and unrated["icon"].endswith("/0/smallicon.png")
    assert unused["icon"] is None and gold["icon"].endswith("/12/smallicon.png")


# ---------- The bot's card look: tags, lobby places, form ----------
async def test_feed_lines_carry_the_bots_play_tags_and_lobby_places(world, store):
    assert await sync(world, store)
    overview = read(store, lambda view: view.overview())
    detailed = [match for match in overview["matches"] if match["has_detail"]]
    lines = [line for match in detailed for line in match["squad"]]
    assert any(line["tags"] for line in lines)
    assert all(1 <= line["lobby"] <= 10 and line["fb"] is not None and line["fd"] is not None for line in lines)
    for match in detailed:
        assert match["top_acs"] >= max(line["acs"] for line in match["squad"])
        assert len(match["rounds"]) == match["score"]["us"] + match["score"]["them"]
    bare = next(match for match in overview["matches"] if not match["has_detail"])
    assert bare["rounds"] == [] and all(line["tags"] == [] and line["lobby"] is None for line in bare["squad"])

    # The match page shows tags for both teams, and exactly one MVP a side (the top combat score).
    page = read(store, lambda view: view.match(detailed[0]["id"]))
    for team in page["teams"]:
        assert sum("MVP" in player["tags"] for player in team["players"]) == 1
    places = sorted(player["lobby"] for team in page["teams"] for player in team["players"])
    assert places[0] == 1 and places[-1] <= 10


async def test_overview_form_profile_moves_and_directory_results(world, store):
    assert await sync(world, store)
    overview = read(store, lambda view: view.overview())
    form = overview["form"]
    assert form["results"] == [match["result"] for match in overview["matches"]]
    lines = [line for match in overview["matches"] for line in match["squad"]]
    kills, deaths = sum(line["k"] for line in lines), sum(line["d"] for line in lines)
    assert form["kd"] == round(kills / deaths, 2) and form["avg_adr"] > 0
    assert form["top"]["agent"]["name"]
    change = overview["rank_changes"][0]
    assert change["match"]["map"] and change["match"]["result"] in ("win", "loss")

    players = read(store, lambda view: view.players())
    assert all(len(account["recent"]) <= 5 for member in players for account in member["accounts"])
    ash = member_slug(store, "Ash")
    assert ash["accounts"][0]["recent"]
    profile = read(store, lambda view: view.profile(ash["member"]))
    moves = [match["rank_move"] for match in profile["matches"] if match["rank_move"]]
    assert moves and all(move["direction"] in ("up", "down") and move["to"]["id"] >= 3 for move in moves)


async def test_older_scoreboards_are_rebuilt_from_the_bots_cache_without_requests(world, store):
    assert await sync(world, store)
    with closing(sqlite3.connect(store.path)) as db:
        stored = dict(db.execute("SELECT match_id, detail FROM matches WHERE detail IS NOT NULL"))
        for match_id, detail in stored.items():  # as an earlier version saved them: no version, no tags
            document = json.loads(detail)
            document.pop("version")
            for team in document["teams"]:
                for player in team["players"]:
                    player.pop("tags")
            db.execute("UPDATE matches SET detail = ? WHERE match_id = ?", (json.dumps(document), match_id))
        db.commit()
    assert set(store.sync_state(DETAIL_VERSION)["outdated_detail"]) == set(stored)

    cached = next(iter(stored))  # the bot still has one of them cached; the rest have expired
    app_sync = demo_sync(world, store)
    app_sync.app.cache = SimpleNamespace(
        peek=lambda key: {"data": world.details[cached]} if key == f"matchdetail:{cached}" else None,
        is_fresh=lambda key: False)
    app_sync.budget = RequestBudget(0)
    assert await app_sync.run(NOW)

    assert store.sync_state(DETAIL_VERSION)["outdated_detail"] and cached not in store.sync_state(DETAIL_VERSION)["outdated_detail"]
    page = read(store, lambda view: view.match(cached))
    assert any(player["tags"] for team in page["teams"] for player in team["players"])
    assert all(player["prs"] and player["ps"] for team in page["teams"] for player in team["players"])
    other = next(match_id for match_id in stored if match_id != cached)
    assert read(store, lambda view: view.match(other))["teams"]  # an outdated scoreboard still shows, untagged


async def test_profiles_split_games_by_act(world, store):
    assert await sync(world, store)
    ash = member_slug(store, "Ash")
    profile = read(store, lambda view: view.profile(ash["member"]))

    acts = profile["acts"]  # every act in the calendar, newest first, with or without games
    assert [act["name"] for act in acts[:2]] == ["V26 · Act VI", "V26 · Act V"]
    assert acts[-1]["name"] == "Episode 9 · Act I" and acts[-1]["episode"] == "Episode 9" and acts[-1]["act"] == "Act I"
    assert acts[0]["current"] and not any(act["current"] for act in acts[1:])
    assert acts[0]["games"] and acts[1]["games"] and not any(act["games"] for act in acts[2:])
    assert sum(act["games"] for act in acts) == len(profile["matches"])
    for act in acts:
        games = [match for match in profile["matches"] if match["act"] == act["id"]]
        assert len(games) == act["games"]
        assert all(act["start"] <= match["started_at"] < act["end"] for match in games)
    assert all(point["act"] in {act["id"] for act in acts} for point in profile["rank_history"])

    # Without an act calendar (valorant-api.com never reached), nothing is split.
    with closing(sqlite3.connect(store.path)) as db:
        catalog = json.loads(db.execute("SELECT value FROM meta WHERE key = 'catalog'").fetchone()[0])
        catalog["acts"] = []
        db.execute("UPDATE meta SET value = ? WHERE key = 'catalog'", (json.dumps(catalog),))
        db.commit()
    bare = read(store, lambda view: view.profile(ash["member"]))
    assert bare["acts"] == [] and all(match["act"] is None for match in bare["matches"])


async def test_profiles_show_each_acts_peak(world, store):
    assert await sync(world, store)
    ash = member_slug(store, "Ash")
    profile = read(store, lambda view: view.profile(ash["member"]))
    peaks = profile["act_peaks"]
    calendar = [act["id"] for act in profile["acts"]]

    # Newest first: the calendar's acts by date, then acts it doesn't cover, named by their short code.
    known = [peak["id"] for peak in peaks if peak["name"]]
    assert known and known == sorted(known, key=calendar.index)
    old = peaks[-1]
    assert (old["name"], old["short"], old["games"], old["wins"]) == (None, "e4a3", 37, 21)
    # Before Ascendant, Immortal 1 was tier 21: it's shown as today's Immortal 1, not as Ascendant 1.
    assert (old["peak"]["id"], old["peak"]["name"], old["peak"]["rr"]) == (24, "Immortal 1", None)
    assert (old["final"]["id"], old["final"]["name"], old["final"]["rr"]) == (20, "Diamond 3", 12)

    # An act's peak is never below the best rank held after a game in the stored RR history.
    for peak in peaks:
        held = [(point["tier"]["id"], point["rr"]) for point in profile["rank_history"]
                if point["act"] == peak["id"] and point["tier"] and point["tier"]["id"] >= 3]
        if held:
            assert (peak["peak"]["id"], peak["peak"]["rr"] or 0) >= max(held)
    # Where the RR history gives the peak, it says when.
    assert any(peak["peak"]["date"] for peak in peaks)

    # A rank saved before act summaries were collected still gets peaks from the RR history alone.
    def history_only(view):
        account = next(item for item in view.accounts if item["member_slug"] == ash["member"])
        return view.act_peaks({**account["rank"], "acts": None}, view.reader.rank_history([account["puuid"]]))
    alone = read(store, history_only)
    assert alone and all(peak["games"] is None and peak["final"] is None and peak["peak"]["date"] for peak in alone)
    assert read(store, lambda view: view.act_peaks(None, [])) == []


# ---------- Match feed recaps ----------
async def test_the_match_feeds_recaps_show_with_their_matches(world, store):
    assert await sync(world, store)
    overview = read(store, lambda view: view.overview())
    recapped = [match for match in overview["matches"] if match["recap"]]
    assert recapped and any(match["recap"] is None for match in overview["matches"])
    first = recapped[0]
    assert set(first["recap"]) == {"headline", "body"} and first["recap"]["body"].startswith("@")
    assert read(store, lambda view: view.match(first["id"]))["recap"] == first["recap"]


async def test_recaps_for_unknown_matches_are_skipped_and_an_unreadable_file_is_not_fatal(world, store):
    sync_ = demo_sync(world, store)
    sync_.app.state.load_recaps = lambda: {"not-a-stored-match": {"started": "2026-12-10T00:00:00Z", "posts": {
        "1": {"headline": "Ghost", "body": "Nobody played this.", "ai": True}}}}
    assert await sync_.run(NOW)
    with closing(sqlite3.connect(store.path)) as db:
        assert db.execute("SELECT COUNT(*) FROM recaps").fetchone()[0] == 0

    def unreadable():
        raise OSError("disk error")

    sync_ = demo_sync(world, store)
    sync_.app.state.load_recaps = unreadable
    assert await sync_.run(NOW)  # the site still updates, just without recaps

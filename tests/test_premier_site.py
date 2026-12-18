"""The website's Premier section: stats, stage views, the shared lineup, permissions, CSRF and the demo."""

import asyncio
import json
import shutil
import sqlite3
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest
from aiohttp.test_utils import TestClient, TestServer
from yarl import URL

from services.json_store import JsonStoreError
from services.playbook_service import PlaybookService
from services.premier_sync import numbers_supported
from website import premier_build as build
from website import premier_stats as stats
from website.config import SiteSettings
from website.demo import GUILD_ID, publish_demo
from website.premier_api import csrf_token
from website.premier_state import (
    MIGRATIONS,
    STATE_DB_NAME,
    Conflict,
    PremierState,
    agents_lock,
    edit_agents,
    read_agents,
    team_key,
)
from website.premier_views import PremierView, lineup_revision, week_pick_key
from website.server import SESSION_COOKIE, STATE_COOKIE, create_app
from website.store import open_reader

ORIGIN = "http://127.0.0.1:8090"


def member(user_id, name):
    return {"user": {"id": user_id, "username": name.lower(), "global_name": name}, "nick": name}


MANAGER = member("1001", "Ash")      # a server administrator in the demo: a team manager
PLAYER = member("1002", "Bramble")    # on the Premier roster, not an administrator
OUTSIDER = member("1004", "Drift")    # in the server, not on the Premier roster


# ---------- Fixtures ----------
@pytest.fixture(scope="module")
def built_demo(tmp_path_factory):
    folder = tmp_path_factory.mktemp("premier") / "data"
    asyncio.run(publish_demo(folder, now=datetime.now(timezone.utc)))
    return folder


@pytest.fixture
def data_dir(built_demo, tmp_path):
    """A private copy of the demo data, so tests that save things don't affect each other."""
    folder = tmp_path / "data"
    shutil.copytree(built_demo, folder)
    return folder


@pytest.fixture
def static_dir(tmp_path):
    folder = tmp_path / "dist"
    folder.mkdir()
    (folder / "index.html").write_text("<!doctype html><title>app</title>")
    return folder


def settings_for(data_dir, static_dir, **changes):
    values = dict(site_db_file=data_dir / "site.sqlite3", session_db_file=data_dir / "sessions.sqlite3",
                  static_dir=static_dir, guild_id=GUILD_ID, client_id="client", client_secret="secret",
                  public_url=ORIGIN, data_dir=data_dir)
    values.update(changes)
    return SiteSettings(**values)


class Visitor:
    """A signed-in browser: GETs and POSTs with the session's CSRF token and the site's Origin."""

    def __init__(self, client, csrf):
        self.client, self.csrf = client, csrf

    async def get(self, path, status=200):
        response = await self.client.get(path)
        assert response.status == status, (path, response.status, await response.text())
        return await response.json() if response.content_type == "application/json" else await response.text()

    async def post(self, path, body, status=200, **headers):
        sent = {"Origin": ORIGIN, "X-CSRF-Token": self.csrf, **headers}
        response = await self.client.post(path, json=body, headers=sent)
        assert response.status == status, (path, response.status, await response.text())
        return await response.json()


async def visitor(settings, who):
    from unittest.mock import AsyncMock, Mock
    oauth = Mock()
    oauth.authorize_url = Mock(side_effect=lambda state: f"https://discord.com/oauth2/authorize?state={state}")
    oauth.exchange = AsyncMock(return_value={"access_token": "a", "refresh_token": "r", "expires_in": 604800})
    oauth.member = AsyncMock(return_value=who)
    oauth.refresh = AsyncMock()
    client = TestClient(TestServer(create_app(settings, oauth=oauth)))
    await client.start_server()
    login = await client.get("/auth/login", allow_redirects=False)
    state = login.cookies[STATE_COOKIE].value
    await client.get(f"/auth/callback?code=abc&state={state}", allow_redirects=False)
    context = await (await client.get("/api/premier/context")).json()
    return Visitor(client, context["csrf"]), context


# ---------- Pure statistics ----------
@pytest.mark.parametrize("number, name", [(1, "Open 1"), (5, "Open 5"), (6, "Intermediate 1"), (13, "Advanced 3"),
                                          (20, "Elite 5"), (21, "Contender"), (22, "Invite"), (0, None), ("x", None)])
def test_division_numbers_become_names(number, name):
    assert build.division_name(number) == name


def test_conference_labels_read_naturally():
    assert build.conference_label("EU_WEST") == "EU West"
    assert build.conference_label("EU_DACH_SUPER") == "EU DACH Super"
    assert build.conference_label("") is None


def test_teams_parse_from_both_henrikdev_shapes():
    """v1 has the placement at the top; v2 nests it under current_season (as HenrikDev returns it)."""
    v1 = {"id": "t", "name": "Night Shift", "tag": "NS", "stats": {"wins": 5, "losses": 2},
          "placement": {"points": 550, "conference": "EU_WEST", "division": 13, "place": 4},
          "member": [{"puuid": "P1", "name": "Ash", "tag": "NS"}]}
    v2 = {"id": "t", "name": "Night Shift", "tag": "NS", "member": [{"puuid": "P1", "role": "OWNER"}],
          "customization": {"image": "https://cdn.henrikdev.xyz/x.png", "primary": "bcbabf"},
          "current_season": {"enrolled": True, "stats": {"wins": 5, "losses": 2},
                             "placement": {"points": 550, "conference": "EU_WEST", "division": 13}}}
    one, two = build.parse_team(v1), build.parse_team(v2)
    for team in (one, two):
        assert (team["division_name"], team["region"], team["points"], team["wins"], team["losses"]) == \
            ("Advanced 3", "EU West", 550, 5, 2)
    assert one["place"] == 4 and two["place"] is None
    assert two["icon"]["url"].startswith("https://cdn.henrikdev.xyz/") and two["members"][0]["puuid"] == "p1"
    assert build.parse_team({"status": 404}) is None


def test_sides_swap_at_half_time_and_alternate_in_overtime():
    sides = [build.attacking_team(index, "Red") for index in range(28)]
    assert sides[:12] == ["Red"] * 12 and sides[12:24] == ["Blue"] * 12
    assert sides[24:] == ["Red", "Blue", "Red", "Blue"]


@pytest.mark.parametrize("loadout, buy", [(None, None), (3000, "eco"), (7000, "semi-eco"), (15000, "semi-buy"),
                                          (24000, "full")])
def test_buys_come_from_the_team_loadout(loadout, buy):
    assert build._buy(loadout) == buy


def doc(result, us, them, agents=("Jett", "Sova", "Omen", "Killjoy", "KAY/O"), rounds=()):
    return {"result": result, "score": {"us": us, "them": them}, "map_name": "Ascent", "map_id": "m",
            "started_at": "2026-12-01T20:00:00Z", "rounds": list(rounds),
            "players": [{"team": "us", "agent": agent, "agent_id": None} for agent in agents]}


def test_records_count_draws_and_round_difference():
    summary = stats.record([doc("win", 13, 8), doc("loss", 10, 13), doc("draw", 12, 12)])
    assert (summary["wins"], summary["losses"], summary["draws"]) == (1, 1, 1)
    assert summary["round_diff"] == 2 and summary["win_rate"] == 33
    assert stats.record([])["win_rate"] is None


def test_side_rates_and_pistol_conversion():
    rounds = [{"n": 1, "side": "attack", "won": True}, {"n": 2, "side": "attack", "won": True},
              {"n": 13, "side": "defence", "won": True}, {"n": 14, "side": "defence", "won": False},
              {"n": 15, "side": "defence", "won": None}]
    sides = stats.side_rates([doc("win", 13, 5, rounds=rounds)])
    assert sides["attack"] == {"won": 2, "played": 2, "rate": 100}
    assert sides["defence"] == {"won": 1, "played": 2, "rate": 50}  # rounds without a winner are left out
    pistols = stats.pistols([doc("win", 13, 5, rounds=rounds)])
    assert (pistols["won"], pistols["converted"], pistols["conversion"]) == (2, 1, 50)


def test_a_small_sample_composition_is_never_presented_as_proven():
    other = ("Raze", "Fade", "Viper", "Cypher", "Breach")
    docs = [doc("win", 13, 2, agents=other)] + [doc("loss", 5, 13)] * 2 + [doc("win", 13, 9)]
    best = stats.best_composition(docs)
    assert best["agents"] == sorted(("Jett", "Sova", "Omen", "Killjoy", "KAY/O")) and best["enough"]
    lone = stats.best_composition([doc("win", 13, 2, agents=other)])
    assert lone["games"] == 1 and lone["enough"] is False
    assert stats.best_composition([doc("win", 13, 2, agents=("Jett",))]) is None


def test_turning_points_and_economy_come_from_the_rounds():
    rounds = [{"n": n, "side": "attack", "won": n > 1, "buy": "full"} for n in range(1, 6)]
    rounds += [{"n": 13, "side": "defence", "won": False, "buy": "eco"}]
    points = stats.turning_points(doc("win", 13, 5, rounds=rounds))
    assert "Won 4 rounds in a row (rounds 2–5)." in points
    assert "Lost the first-half pistol round." in points and "Lost the second-half pistol round." in points
    economy = {row["buy"]: row for row in stats.economy_summary(doc("win", 13, 5, rounds=rounds))}
    assert economy["pistol"]["played"] == 2 and economy["full"] == {"buy": "full", "won": 4, "played": 4, "rate": 100}


def test_insights_are_plain_facts_and_ai_numbers_must_be_in_the_facts():
    facts = stats.team_insight_facts([doc("win", 13, 5, rounds=[{"n": 1, "side": "attack", "won": True},
                                                                  {"n": 2, "side": "defence", "won": False}])])
    text = stats.deterministic_team_insight(facts, "Ascent")
    assert text.startswith("Attack is your stronger half on Ascent") and "early read" in text
    assert stats.deterministic_team_insight(stats.team_insight_facts([])) is None
    assert stats.facts_hash(facts) == stats.facts_hash(json.loads(json.dumps(facts)))
    assert numbers_supported("You won 100% on attack.", facts)
    assert not numbers_supported("You won 87% on attack.", facts)


# ---------- The demo, through the real sync ----------
def test_the_demo_premier_world_is_synced_like_a_real_team(built_demo):
    with open_reader(built_demo / "site.sqlite3") as reader:
        docs = reader.premier_docs()
        stages = reader.premier_stages()
        view = PremierView(reader, state=PremierState(built_demo / STATE_DB_NAME), agents_file=built_demo / "agents.json",
                           guild_id=GUILD_ID, viewer_id="1001")
        assert [stage["label"] for stage in stages] == ["Stage 1", "Stage 2", "Stage 3", "Stage 4"]
        assert [stage["division_name"] for stage in stages] == ["Intermediate 3"] * 2 + ["Advanced 3"] * 2
        overtime = [item for item in docs if len(item["rounds"]) > 24]
        assert {(item["score"]["us"], item["score"]["them"]) for item in overtime} == {(14, 12), (15, 13)}
        for item in docs:
            first = item["rounds"][0]["side"]
            assert {row["side"] for row in item["rounds"][:12]} == {first}
            assert {row["side"] for row in item["rounds"][12:24]} == {"defence" if first == "attack" else "attack"}
            assert all(item["rounds"][i]["side"] != item["rounds"][i + 1]["side"] for i in range(24, len(item["rounds"]) - 1))

        dashboard = view.dashboard(None)
        assert dashboard["stage"]["label"] == "Stage 4"
        assert (dashboard["record"]["wins"], dashboard["record"]["losses"]) == (3, 1)
        assert dashboard["points"] == 325 and dashboard["qualification"]["needed"] == 275
        first = view.dashboard(stages[0]["id"])
        assert (first["record"]["wins"], first["record"]["losses"]) == (3, 4)
        everything = view.maps("all")
        assert everything["sample"] == len(docs)
        assert sum(row["matches"] for row in everything["maps"]) == len(docs)

        history = view.history()
        assert history["best"]["finish"] == "Champions" and history["totals"]["titles"] == 1
        assert history["totals"]["stages"] == 4

        scout = view.scout("atlas#atl")
        assert scout["selected"]["report"]["team"]["name"] == "Atlas"
        assert [item["status"] for item in scout["requests"][:2]] == ["done", "failed"]
        assert all(item.get("source") != "ai" for item in [dashboard["insight"] or {}])

    with sqlite3.connect(built_demo / "site.sqlite3") as db:
        tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    assert {"premier_matches", "premier_stages"} <= tables


def test_another_servers_picks_and_answers_never_show(built_demo):
    """Guild isolation: picks saved under another server's week key aren't this team's lineup."""
    data = read_agents(built_demo / "agents.json")
    with open_reader(built_demo / "site.sqlite3") as reader:
        mine = PremierView(reader, state=PremierState(built_demo / STATE_DB_NAME), agents_file=built_demo / "agents.json",
                           guild_id=GUILD_ID, viewer_id="1001")
        week = mine.lineup(None)["week"]
        other = PremierView(reader, state=PremierState(built_demo / STATE_DB_NAME), agents_file=built_demo / "agents.json",
                            guild_id="999", viewer_id="1001")
        assert other.lineup(week["start"])["starters"] == [] or all(
            starter["agent"] is None for starter in other.lineup(week["start"])["starters"])
    assert any(key.startswith(f"week:{GUILD_ID}:") for key in data)
    assert not any(key.startswith("week:999:") for key in data)


# ---------- State store ----------
def test_state_migrations_upgrade_old_files_and_keep_their_data(tmp_path):
    path = tmp_path / STATE_DB_NAME
    with sqlite3.connect(path) as db:  # a file from before any migration: only an unrelated table
        db.execute("CREATE TABLE keep (value TEXT)")
        db.execute("INSERT INTO keep VALUES ('still here')")
    state = PremierState(path)
    assert state.schema_version() == len(MIGRATIONS)
    state.set_availability("2026-12-12T21:00:00Z", "1001", "available")
    assert PremierState(path).schema_version() == len(MIGRATIONS)  # reopening doesn't migrate again
    with sqlite3.connect(path) as db:
        assert db.execute("SELECT value FROM keep").fetchone() == ("still here",)
    assert state.availability(["2026-12-12T21:00:00Z"]) == {"2026-12-12T21:00:00Z": {"1001": "available"}}
    state.set_availability("2026-12-12T21:00:00Z", "1001", None)
    assert state.availability(["2026-12-12T21:00:00Z"]) == {}
    with pytest.raises(ValueError):
        state.set_availability("2026-12-12T21:00:00Z", "1001", "sometimes")


def test_notes_and_layouts_refuse_stale_revisions(tmp_path):
    state = PremierState(tmp_path / STATE_DB_NAME)
    assert state.save_note("map:bind", {"text": "one"}, 0, "1001") == 1
    with pytest.raises(Conflict):
        state.save_note("map:bind", {"text": "two"}, 0, "1002")
    assert state.note("map:bind")["body"]["text"] == "one"
    assert state.save_layout("week:1:x:ascent", {"order": ["1"]}, 0, "1001") == 1
    with pytest.raises(Conflict):
        state.save_layout("week:1:x:ascent", {"order": ["2"]}, 0, "1001")


def test_scouting_requests_are_queued_once_and_the_queue_is_bounded(tmp_path):
    state = PremierState(tmp_path / STATE_DB_NAME)
    first = state.request_scout("Atlas", "ATL", "1001")
    assert first["queued"] and team_key(" Atlas ", "atl") == "atlas#atl"
    assert state.request_scout("atlas", "atl", "1001")["queued"] is False
    for number in range(4):
        state.request_scout(f"Team {number}", "T", "1001")
    with pytest.raises(Conflict):
        state.request_scout("One more", "OM", "1001", max_pending=5)
    state.finish_scout(first["id"], "done")
    assert state.scout_requests()[-1]["status"] == "done"
    assert len(state.pending_scouts(10)) == 4


def test_the_agents_file_lock_is_shared_and_times_out(tmp_path):
    path = tmp_path / "agents.json"
    with edit_agents(path) as data:
        data["week:1:x:ascent"] = {"1001": "Jett"}
    assert read_agents(path) == {"week:1:x:ascent": {"1001": "Jett"}}
    held, release = threading.Event(), threading.Event()

    def hold():
        with agents_lock(path):
            held.set()
            release.wait(5)

    thread = threading.Thread(target=hold)
    thread.start()
    held.wait(5)
    try:
        with pytest.raises(JsonStoreError):
            with agents_lock(path, timeout=0.2):
                pass
    finally:
        release.set()
        thread.join()
    with agents_lock(path, timeout=1):
        pass


def test_the_bot_and_site_agree_on_week_pick_keys():
    from services.agents import week_pick_key as bot_key
    week = {"start": "2026-12-10", "map": "Ascent"}
    assert week_pick_key(week, "1") == bot_key(week, "1") == "week:1:2026-12-10:ascent"


# ---------- The API: sign-in, CSRF and permissions ----------
async def test_premier_pages_need_sign_in_and_hide_discord_ids(data_dir, static_dir):
    settings = settings_for(data_dir, static_dir)
    anonymous = TestClient(TestServer(create_app(settings)))
    await anonymous.start_server()
    try:
        for path in ("/api/premier/context", "/api/premier/dashboard", "/api/premier/lineup", "/api/premier/history"):
            assert (await anonymous.get(path)).status == 401, path
        assert (await anonymous.post("/api/premier/availability", json={})).status == 401
    finally:
        await anonymous.close()

    ash, context = await visitor(settings, MANAGER)
    try:
        assert context["viewer"]["manager"] is True and context["csrf"] != "demo"
        session = ash.client.session.cookie_jar.filter_cookies(URL(ORIGIN))[SESSION_COOKIE].value
        assert context["csrf"] == csrf_token(session)
        for path in ("/api/premier/context", "/api/premier/dashboard", "/api/premier/schedule", "/api/premier/matchday",
                     "/api/premier/roster", "/api/premier/lineup", "/api/premier/maps", "/api/premier/maps/ascent",
                     "/api/premier/playbook", "/api/premier/scout", "/api/premier/history"):
            body = json.dumps(await ash.get(path))
            for discord_id in ("1001", "1002", "1003", "1007"):
                assert f'"{discord_id}"' not in body, (path, discord_id)
        calendar = await ash.get("/api/premier/calendar.ics")
        assert calendar.startswith("BEGIN:VCALENDAR") and "BEGIN:VEVENT" in calendar and "DTSTART:" in calendar
        assert (await ash.client.get("/api/premier/players/not-a-member")).status == 404
        assert (await ash.client.get("/api/premier/matches/not-a-match")).status == 404
    finally:
        await ash.client.close()


async def test_changes_need_the_csrf_token_and_the_sites_origin(data_dir, static_dir):
    ash, _context = await visitor(settings_for(data_dir, static_dir), MANAGER)
    try:
        schedule = await ash.get("/api/premier/schedule")
        window = schedule["next"]["start"]
        body = {"window": window, "status": "maybe"}
        assert (await ash.post("/api/premier/availability", body, 403, **{"X-CSRF-Token": "guess"}))["error"] == "bad_csrf"
        assert (await ash.post("/api/premier/availability", body, 403, Origin="https://evil.example"))["error"] == "bad_origin"
        response = await ash.client.post("/api/premier/availability", data="not json",
                                         headers={"Origin": ORIGIN, "X-CSRF-Token": ash.csrf})
        assert response.status == 400
        response = await ash.client.post("/api/premier/availability", data="x" * 40000,
                                         headers={"Origin": ORIGIN, "X-CSRF-Token": ash.csrf})
        assert response.status == 413
        await ash.post("/api/premier/availability", body)
        assert PremierState(data_dir / STATE_DB_NAME).availability([window])[window]["1001"] == "maybe"
        assert (await ash.post("/api/premier/availability", {"window": "2020-01-01T00:00:00Z", "status": "maybe"},
                               400))["error"] == "invalid"
        assert (await ash.post("/api/premier/availability", {"window": window, "status": "sure"}, 400))
    finally:
        await ash.client.close()


ODD_VALUES = ([], {}, [[]], [{}], {"a": []}, 7, 1.5, True, None, "", "x" * 50)


def with_odd_values(body, path=()):
    """Copies of ``body`` with one value at a time, at any depth, replaced by a value of the wrong type."""
    items = list(enumerate(body)) if isinstance(body, list) else list(body.items())
    for key, value in items:
        for odd in ODD_VALUES:
            changed = json.loads(json.dumps(body))
            changed[key] = odd
            yield (*path, key), changed
        if isinstance(value, (dict, list)) and value:
            for where, inner in with_odd_values(value, (*path, key)):
                changed = json.loads(json.dumps(body))
                changed[key] = inner
                yield where, changed


async def test_malformed_saves_are_refused_as_invalid_not_server_errors(data_dir, static_dir):
    ash, _ = await visitor(settings_for(data_dir, static_dir), MANAGER)
    try:
        window = (await ash.get("/api/premier/schedule"))["next"]["start"]
        lineup = await ash.get("/api/premier/lineup")
        strategy = (await ash.get("/api/premier/playbook"))["strategies"][0]
        match_id = (await ash.get("/api/premier/dashboard"))["recent"][0]["id"]
        stage = (await ash.get("/api/premier/history"))["stages"][-1]["stage"]["id"]
        member = starters_of(lineup)[0]["member"]
        draft = {"name": "Fuzz", "map": "Ascent", "side": "attack", "objective": "o", "steps": ["a"],
                 "assignments": [{"role": "Entry", "agent": "Jett", "task": "t"}], "utility": "u",
                 "links": ["https://example.com"], "diagram": {"markers": [{"kind": "step", "x": 0.5, "y": 0.5}]}}
        saves = [
            ("/api/premier/availability", {"window": window, "status": "maybe"}),
            ("/api/premier/lineup", {"week": lineup["week"]["start"], "revision": lineup["revision"],
                                     "starters": starters_of(lineup), "bench": [member], "sync_discord": False}),
            ("/api/premier/favourites", {"strategy": strategy["id"], "on": True}),
            ("/api/premier/strategies", {"draft": draft}),
            (f"/api/premier/strategies/{strategy['id']}", {"revision": strategy["revision"], "draft": draft}),
            ("/api/premier/scout", {"name": "Atlas", "tag": "ATL"}),
            (f"/api/premier/matches/{match_id}/notes", {"text": "t", "vod": "https://example.com", "revision": 0}),
            ("/api/premier/maps/ascent/notes", {"text": "t", "revision": 0}),
            ("/api/premier/config", {"captain": member, "placement": {"stage": stage, "finish": "Final"}}),
        ]
        crashed = []
        for path, valid in saves:
            for where, body in with_odd_values(valid):
                response = await ash.client.post(path, json=body, headers={"Origin": ORIGIN, "X-CSRF-Token": ash.csrf})
                if response.status >= 500:
                    crashed.append((path, where, body))
        assert not crashed
    finally:
        await ash.client.close()


async def test_members_answer_for_themselves_and_managers_run_the_team(data_dir, static_dir):
    settings = settings_for(data_dir, static_dir)
    bramble, context = await visitor(settings, PLAYER)
    drift, _ = await visitor(settings, OUTSIDER)
    try:
        assert context["viewer"]["manager"] is False
        window = (await bramble.get("/api/premier/schedule"))["next"]["start"]
        await bramble.post("/api/premier/availability", {"window": window, "status": "unavailable"})
        assert PremierState(data_dir / STATE_DB_NAME).availability([window])[window]["1002"] == "unavailable"
        assert (await drift.post("/api/premier/availability", {"window": window, "status": "available"}, 403))
        roster = (await bramble.get("/api/premier/roster"))
        someone = roster["starters"][0]["member"]
        match_id = (await bramble.get("/api/premier/dashboard"))["recent"][0]["id"]
        for path, body in (("/api/premier/strategies", {"draft": {"name": "x", "map": "Ascent", "side": "attack"}}),
                           ("/api/premier/scout", {"name": "Atlas", "tag": "ATL"}),
                           ("/api/premier/config", {"captain": someone}),
                           (f"/api/premier/matches/{match_id}/notes", {"text": "x", "revision": 0}),
                           ("/api/premier/maps/ascent/notes", {"text": "x", "revision": 0})):
            assert (await bramble.post(path, body, 403))["error"] == "forbidden", path
        strategy = (await bramble.get("/api/premier/playbook"))["strategies"][0]["id"]
        await bramble.post("/api/premier/favourites", {"strategy": strategy, "on": True})
        assert strategy in PremierState(data_dir / STATE_DB_NAME).favourites("1002")
        assert (await bramble.post("/api/premier/favourites", {"strategy": "gone", "on": True}, 404))
    finally:
        await bramble.client.close()
        await drift.client.close()


# ---------- The lineup and its two-way sync with the bot ----------
def starters_of(lineup):
    return [{"member": row["member"], "agent": (row["agent"] or {}).get("name")} for row in lineup["starters"]]


async def test_the_lineup_is_validated_and_synced_to_the_bots_agent_picks(data_dir, static_dir):
    ash, _ = await visitor(settings_for(data_dir, static_dir), MANAGER)
    try:
        lineup = await ash.get("/api/premier/lineup")
        week = lineup["week"]
        starters = starters_of(lineup)
        assert len(starters) == 5 and all(row["agent"] for row in starters)
        body = {"week": week["start"], "revision": lineup["revision"], "bench": [], "sync_discord": True}

        duplicate_agent = [dict(row) for row in starters]
        duplicate_agent[1]["agent"] = duplicate_agent[0]["agent"]
        assert (await ash.post("/api/premier/lineup", {**body, "starters": duplicate_agent}, 400))["error"] == "duplicate_agent"
        duplicate_player = [dict(row) for row in starters]
        duplicate_player[1]["member"] = duplicate_player[0]["member"]
        assert (await ash.post("/api/premier/lineup", {**body, "starters": duplicate_player}, 400))["error"] == "duplicate_player"
        assert (await ash.post("/api/premier/lineup", {**body, "starters": starters * 2}, 400))
        unknown = [dict(row) for row in starters]
        unknown[0]["agent"] = "Not An Agent"
        assert (await ash.post("/api/premier/lineup", {**body, "starters": unknown}, 400))
        assert (await ash.post("/api/premier/lineup", {**body, "week": "1999-01-01", "starters": starters}, 400))

        changed = [dict(row) for row in starters]
        changed[0]["agent"] = "Neon"
        await ash.post("/api/premier/lineup", {**body, "starters": changed})
        picks = read_agents(data_dir / "agents.json")[week_pick_key(week, GUILD_ID)]
        assert picks["1001"] == "Neon"

        # The bot changes a pick through Discord: the site shows it, and a save from the old page is refused.
        with edit_agents(data_dir / "agents.json") as data:
            data[week_pick_key(week, GUILD_ID)]["1002"] = "Fade"
        stale = await ash.post("/api/premier/lineup", {**body, "starters": starters}, 409)
        assert stale["error"] == "conflict"
        assert {"member": changed[1]["member"], "agent": "Fade"} in stale["current"]["starters"]
        fresh = await ash.get("/api/premier/lineup")
        assert {row["member"]: row["agent"] for row in starters_of(fresh)}[changed[1]["member"]] == "Fade"

        # A draft that isn't synced stays on the website and leaves the bot's picks alone.
        before = read_agents(data_dir / "agents.json")
        await ash.post("/api/premier/lineup", {**body, "revision": fresh["revision"], "starters": starters,
                                               "sync_discord": False})
        assert read_agents(data_dir / "agents.json") == before
        draft = await ash.get("/api/premier/lineup")
        assert draft["sync_discord"] is False and draft["draft"]
    finally:
        await ash.client.close()


async def test_two_managers_saving_at_once_cannot_overwrite_each_other(data_dir, static_dir):
    settings = settings_for(data_dir, static_dir)
    first, _ = await visitor(settings, MANAGER)
    second, _ = await visitor(settings, MANAGER)
    try:
        lineup = await first.get("/api/premier/lineup")
        body = {"week": lineup["week"]["start"], "revision": lineup["revision"], "bench": [], "sync_discord": True}
        starters = starters_of(lineup)
        one = [dict(row) for row in starters]
        one[0]["agent"] = "Neon"
        two = [dict(row) for row in starters]
        two[0]["agent"] = "Yoru"
        results = await asyncio.gather(
            first.client.post("/api/premier/lineup", json={**body, "starters": one},
                              headers={"Origin": ORIGIN, "X-CSRF-Token": first.csrf}),
            second.client.post("/api/premier/lineup", json={**body, "starters": two},
                               headers={"Origin": ORIGIN, "X-CSRF-Token": second.csrf}))
        assert sorted(response.status for response in results) == [200, 409]
        saved = read_agents(data_dir / "agents.json")[week_pick_key(lineup["week"], GUILD_ID)]["1001"]
        assert saved in ("Neon", "Yoru")
    finally:
        await first.client.close()
        await second.client.close()


async def test_members_may_only_change_their_own_pick(data_dir, static_dir):
    bramble, _ = await visitor(settings_for(data_dir, static_dir), PLAYER)
    try:
        lineup = await bramble.get("/api/premier/lineup")
        me = lineup["viewer"]
        body = {"week": lineup["week"]["start"], "revision": lineup["revision"], "bench": [], "sync_discord": True}
        starters = starters_of(lineup)
        others = [dict(row) for row in starters]
        other = next(row for row in others if row["member"] != me)
        other["agent"] = "Yoru"
        assert (await bramble.post("/api/premier/lineup", {**body, "starters": others}, 403))["error"] == "forbidden"
        mine = [dict(row) for row in starters]
        next(row for row in mine if row["member"] == me)["agent"] = "Fade"
        assert (await bramble.post("/api/premier/lineup", {**body, "starters": mine, "sync_discord": False}, 403))
        key = week_pick_key(lineup["week"], GUILD_ID)
        before = read_agents(data_dir / "agents.json")[key]
        await bramble.post("/api/premier/lineup", {**body, "starters": mine})
        after = read_agents(data_dir / "agents.json")[key]
        assert after == {**before, "1002": "Fade"}  # everyone else's picks are as they were
    finally:
        await bramble.client.close()


def test_the_lineup_revision_changes_with_picks_and_layout():
    base = lineup_revision({"1": "Jett"}, {"revision": 1})
    assert base == lineup_revision({"1": "Jett"}, {"revision": 1})
    assert base != lineup_revision({"1": "Raze"}, {"revision": 1})
    assert base != lineup_revision({"1": "Jett"}, {"revision": 2})


# ---------- Playbook, notes, scouting and team settings ----------
async def test_managers_edit_the_shared_playbook_with_conflict_checks(data_dir, static_dir):
    ash, _ = await visitor(settings_for(data_dir, static_dir), MANAGER)
    try:
        draft = {"name": "Mid split", "map": "ascent", "side": "attack", "objective": "Take mid, split B.",
                 "steps": ["Smoke market", "Hit B"], "diagram": {"markers": [{"kind": "step", "x": 0.5, "y": 0.4,
                                                                               "label": "1"}]}}
        created = await ash.post("/api/premier/strategies", {"draft": draft})
        service = PlaybookService(data_dir / "playbooks.json")
        stored = service.get(created["id"])
        assert stored["map"] == "Ascent" and stored["diagram"]["markers"][0]["x"] == 0.5
        listed = {item["id"]: item for item in (await ash.get("/api/premier/playbook"))["strategies"]}
        assert listed[created["id"]]["name"] == "Mid split"

        updated = await ash.post(f"/api/premier/strategies/{created['id']}",
                                 {"revision": stored["revision"], "draft": {**draft, "name": "Mid split v2"}})
        assert service.get(created["id"])["name"] == "Mid split v2"
        assert (await ash.post(f"/api/premier/strategies/{created['id']}",
                               {"revision": stored["revision"], "draft": draft}, 409))["error"] == "conflict"
        assert (await ash.post("/api/premier/strategies", {"draft": {**draft, "map": "Atlantis"}}, 400))
        await ash.post(f"/api/premier/strategies/{created['id']}", {"revision": updated["revision"], "delete": True})
        assert service.get(created["id"]) is None
        assert (await ash.post("/api/premier/strategies/nope", {"revision": 1, "delete": True}, 404))
    finally:
        await ash.client.close()


async def test_notes_scouting_and_team_settings(data_dir, static_dir):
    ash, _ = await visitor(settings_for(data_dir, static_dir), MANAGER)
    try:
        match_id = (await ash.get("/api/premier/dashboard"))["recent"][0]["id"]
        note = (await ash.get(f"/api/premier/matches/{match_id}"))["notes"]
        saved = await ash.post(f"/api/premier/matches/{match_id}/notes",
                               {"text": "Pistols decided it.", "vod": "https://example.com/vod", "revision": note["revision"]})
        assert (await ash.get(f"/api/premier/matches/{match_id}"))["notes"]["text"] == "Pistols decided it."
        assert (await ash.post(f"/api/premier/matches/{match_id}/notes",
                               {"text": "Old page", "revision": note["revision"]}, 409))
        assert (await ash.post(f"/api/premier/matches/{match_id}/notes",
                               {"text": "x", "vod": "javascript:alert(1)", "revision": saved["revision"]}, 400))

        queued = await ash.post("/api/premier/scout", {"name": "Echo Point", "tag": "ECHO"})
        assert queued["queued"] is True
        assert (await ash.post("/api/premier/scout", {"name": "Bad#Name", "tag": "X"}, 400))
        assert (await ash.post("/api/premier/scout", {"name": "Fine", "tag": "TOOLONGTAG"}, 400))

        roster = await ash.get("/api/premier/roster")
        bramble = next(row["member"] for row in roster["starters"] if row["display_name"] == "Bramble")
        await ash.post("/api/premier/config", {"captain": bramble})
        assert PremierState(data_dir / STATE_DB_NAME).config()["captain"] == "1002"
        assert (await ash.post("/api/premier/config", {"captain": "nobody"}, 400))
        stage = (await ash.get("/api/premier/history"))["stages"][-1]["stage"]["id"]
        await ash.post("/api/premier/config", {"placement": {"stage": stage, "finish": "Final"}})
        assert any(row["finish"] == "Final" for row in (await ash.get("/api/premier/history"))["stages"])
        assert (await ash.post("/api/premier/config", {"placement": {"stage": stage, "finish": "Won it all"}}, 400))
    finally:
        await ash.client.close()


async def test_demo_mode_uses_a_fixed_token_and_no_real_services(data_dir, static_dir):
    settings = settings_for(data_dir, static_dir, demo=True)
    client = TestClient(TestServer(create_app(settings)))
    await client.start_server()
    try:
        context = await (await client.get("/api/premier/context")).json()
        assert context["csrf"] == "demo" and context["team"]["name"] == "Night Shift"
        assert context["team"]["division"] == "Advanced 3"
        response = await client.post("/api/premier/favourites", json={"strategy": "x", "on": True},
                                     headers={"Origin": ORIGIN, "X-CSRF-Token": "demo"})
        assert response.status == 404  # the token works; the strategy doesn't exist
    finally:
        await client.close()


# ---------- The bot side ----------
async def test_a_failed_premier_sync_keeps_the_last_good_data(data_dir, monkeypatch):
    from services import premier_sync
    from website import demo
    from website.demo_premier import PremierWorld
    from website.store import SiteStore

    path = data_dir / "site.sqlite3"
    with open_reader(path) as reader:
        before = len(reader.premier_docs())
        team = reader.meta().get("premier_team")

    async def broken(self, now, squad, stored):
        raise RuntimeError("HenrikDev is down")

    monkeypatch.setattr(premier_sync.PremierSync, "collect", broken)
    now = datetime.now(timezone.utc)
    world = demo.DemoWorld(now)
    sync = demo.demo_sync(world, SiteStore(path), premier=PremierWorld(now, world.accounts),
                          premier_state=PremierState(data_dir / STATE_DB_NAME))
    assert await sync.run(now + timedelta(minutes=10))
    with open_reader(path) as reader:
        assert len(reader.premier_docs()) == before and reader.meta().get("premier_team") == team


async def test_scouting_respects_the_request_budget_and_cooldown(data_dir):
    from services.scouting import scout_team
    from website import demo
    from website.demo_premier import PremierWorld
    from website.store import SiteStore

    now = datetime.now(timezone.utc)
    world = demo.DemoWorld(now)
    premier = PremierWorld(now, world.accounts)
    state = PremierState(data_dir / STATE_DB_NAME)
    sync = demo.demo_sync(world, SiteStore(data_dir / "site.sqlite3"), premier=premier, premier_state=state)
    calls = []

    def take():  # enough for the team and season lookups, then out of requests
        calls.append(1)
        return len(calls) <= 2

    sync.budget = SimpleNamespace(take=take)
    report = await scout_team(sync, "Atlas", "ATL", now)
    assert report["partial"] is True and report["team"]["name"] == "Atlas"
    assert report["sample"] == 0 and len(calls) == 4  # team, seasons, then two refused history lookups

    # Atlas was scouted by the demo's last sync: asking again within the cooldown reuses that report.
    state.request_scout("Atlas", "ATL", "1001")
    assert await demo.demo_sync(world, SiteStore(data_dir / "site.sqlite3"), premier=premier,
                                premier_state=state).run(now + timedelta(minutes=5))
    latest = state.scout_requests()[0]
    assert latest["status"] == "done" and "recently" in latest["message"]


async def test_the_queue_reminder_includes_website_availability(data_dir):
    from unittest.mock import AsyncMock, Mock

    from services import background_tasks
    window = "2030-01-05T21:00:00Z"
    state = PremierState(data_dir / STATE_DB_NAME)
    for uid, status in (("1", "available"), ("2", "available"), ("3", "maybe")):
        state.set_availability(window, uid, status)
    channel = Mock(send=AsyncMock())
    client = Mock(build_lineup_reminder=AsyncMock(return_value=(None, [], None)), get_guild=Mock())
    app = SimpleNamespace(settings=SimpleNamespace(site_guild_id="5", premier_state_file=data_dir / STATE_DB_NAME))
    worker = background_tasks.QueueReminderWorker(client, app)
    start = datetime(2030, 1, 5, 21, tzinfo=timezone.utc)
    background_tasks.get_or_fetch_channel = AsyncMock(return_value=channel)
    try:
        await worker.send_reminder("5", {"channel_id": 7}, start)
        assert "Website availability: 2 available, 1 maybe, 0 unavailable." in channel.send.await_args.kwargs["content"]
        await worker.send_reminder("6", {"channel_id": 7}, start)  # another server's reminder has no website line
        assert "Website availability" not in channel.send.await_args.kwargs["content"]
    finally:
        from services.discord_helpers import get_or_fetch_channel
        background_tasks.get_or_fetch_channel = get_or_fetch_channel


def test_demo_data_is_kept_out_of_the_repository():
    ignored = Path(".gitignore").read_text()
    assert ".demo" in ignored

"""The gambling page: odds, blackjack, the store's bookkeeping, settling, the API and the match feed's bet lines."""

import asyncio
import json
import shutil
import sqlite3
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import discord
import pytest
from aiohttp.test_utils import TestClient, TestServer
from test_matchfeed_cycle import make_cycle
from test_premier_site import MANAGER, ORIGIN, OUTSIDER, PLAYER, settings_for, visitor, with_odd_values

from services.bet_pings import MAX_BETS, ping_new_bets
from services.feed_bets import MAX_BETTORS, bets_text, settle_match_bets
from website import blackjack
from website import gambling_odds as odds
from website.demo import DemoWorld, publish_demo
from website.gambling_state import GAMBLING_DB_NAME, MAX_OPEN_BETS, MIGRATIONS, GamblingStore, NotEnoughCredits
from website.gambling_views import GamblingView
from website.premier_state import Conflict
from website.server import create_app
from website.store import open_reader

NOW = datetime.now(timezone.utc).replace(microsecond=0)


def iso(moment):
    return moment.isoformat().replace("+00:00", "Z")


@pytest.fixture(scope="module")
def built_demo(tmp_path_factory):
    folder = tmp_path_factory.mktemp("gambling") / "data"
    asyncio.run(publish_demo(folder, now=NOW))
    (folder / GAMBLING_DB_NAME).unlink()  # start without the demo's own bets
    return folder


@pytest.fixture
def data_dir(built_demo, tmp_path):
    folder = tmp_path / "data"
    shutil.copytree(built_demo, folder)
    return folder


@pytest.fixture
def static_dir(tmp_path):
    folder = tmp_path / "dist"
    folder.mkdir()
    (folder / "index.html").write_text("<!doctype html><title>app</title>")
    return folder


@pytest.fixture
def store(tmp_path):
    return GamblingStore(tmp_path / GAMBLING_DB_NAME)


def a_bet(market="win", line=None, odds=200, player="1002"):
    return {"player_id": player, "player_name": "Bramble", "market": market, "line": line, "odds": odds}


def credits(store, user="1001"):
    return store.standings()[user]["credits"]


def game(won=True, kills=15, deaths=15, tags=()):
    return odds.Facts(won, kills, deaths, None if tags is None else frozenset(tags))


# ---------- Odds ----------
def test_odds_follow_recent_form_and_keep_a_house_edge():
    strong = {offer["key"]: offer for offer in odds.offers([game(True, tags=("MVP",))] * 15 + [game(False)] * 5)}
    weak = {offer["key"]: offer for offer in odds.offers([game(False)] * 15 + [game(True, tags=("MVP",))] * 5)}
    assert strong["win"]["odds"] < weak["win"]["odds"] and strong["mvp"]["odds"] < weak["mvp"]["odds"]
    assert strong["win"]["hits"] == 15 and strong["win"]["sample"] == 20
    # Backing both sides always loses a little: the implied chances add up to more than one.
    for offers in (strong, weak):
        assert 100 / offers["win"]["odds"] + 100 / offers["loss"]["odds"] > 1
    assert odds.price(0.999) == odds.MIN_ODDS and odds.price(0.0001) == odds.MAX_ODDS


def test_short_records_get_no_odds_and_missing_scoreboards_only_drop_tag_bets():
    assert odds.offers([game()] * (odds.MIN_GAMES - 1)) == []
    keys = {offer["key"] for offer in odds.offers([game(tags=None)] * 10)}
    assert keys == {"win", "loss", "positive", "kills_over", "kills_under"}


def test_kills_can_be_bet_on_at_any_line_with_sensible_odds():
    games = [game(kills=kills) for kills in (18, 22, 9, 15, 17, 25, 12, 16, 20, 14, 19, 11, 23, 15, 17, 13, 21, 16, 18, 10)]
    markets = {offer["key"]: offer for offer in odds.offers(games)}
    over, under = ({item["line"]: item["odds"] for item in markets[key]["lines"]} for key in odds.LINE_MARKETS)
    assert markets["kills_over"]["line"] == 16.5 and over[16.5] == markets["kills_over"]["odds"]
    # Harder lines always pay more, within the usual limits, and backing both sides of one loses a little.
    assert list(over.values()) == sorted(over.values()) and list(under.values()) == sorted(under.values(), reverse=True)
    assert all(odds.MIN_ODDS <= each <= odds.MAX_ODDS for each in [*over.values(), *under.values()])
    assert all(100 / over[line] + 100 / under[line] > 1 for line in over.keys() & under.keys())
    # Near certainties aren't on offer, and a line they haven't reached lately isn't priced as if they never could.
    assert min(over) > 5 and max(under) < 30
    steady = next(offer for offer in odds.offers([game(kills=16)] * 20) if offer["key"] == "kills_over")
    assert next(item for item in steady["lines"] if item["line"] == 18.5)["hits"] == 0
    assert next(item["odds"] for item in steady["lines"] if item["line"] == 18.5) < 500
    assert odds.together_odds(games, [("kills_over", 60.5)]) == odds.MAX_ODDS


@pytest.mark.parametrize("market, line, facts, result", [
    ("win", None, game(True), "won"), ("win", None, game(False), "lost"), ("win", None, game(None), "void"),
    ("loss", None, game(False), "won"), ("loss", None, game(None), "void"),
    ("mvp", None, game(tags=("MVP",)), "won"), ("mvp", None, game(), "lost"), ("mvp", None, game(tags=None), "void"),
    ("lvp", None, game(tags=("LVP",)), "won"), ("ace", None, game(tags=("ACE",)), "won"),
    ("victim", None, game(tags=("GIGA VICTIM",)), "won"), ("positive", None, game(kills=15, deaths=15), "lost"),
    ("kills_over", 14.5, game(kills=15), "won"), ("kills_under", 14.5, game(kills=15), "lost"),
])
def test_grading(market, line, facts, result):
    assert odds.grade(market, line, facts) == result


def test_tags_lose_their_counts_and_need_a_scoreboard_that_has_them():
    document = {"teams": [{"players": [{"puuid": "a", "tags": ["4K x2", "CLUTCH x1"]}, {"puuid": "b", "tags": ["MVP"]}]},
                          {"players": [{"puuid": "c", "tags": []}]}]}
    assert odds.match_tags(document, "a") == {"4K", "CLUTCH"}
    assert odds.match_tags(document, "c") is None and odds.match_tags(None, "a") is None


# ---------- Blackjack ----------
@pytest.mark.parametrize("cards, total", [
    (["AS", "KH"], 21), (["AS", "AH"], 12), (["AS", "AH", "9C"], 21), (["10S", "9H", "5C"], 24), (["AS", "6H", "KC"], 17)])
def test_hand_totals(cards, total):
    assert blackjack.total(cards) == total


def test_results_and_payouts():
    assert blackjack.result(["AS", "KS"], ["10S", "9S"]) == "blackjack" and blackjack.payout("blackjack", 5) == 12
    assert blackjack.result(["AS", "KS"], ["AH", "KH"]) == "push"
    assert blackjack.result(["7S", "7H", "7C"], ["AH", "KH"]) == "loss"
    assert blackjack.result(["10S", "9S"], ["10H", "6H", "KH"]) == "win"
    assert blackjack.result(["10S", "9S", "5S"], ["10H", "6H"]) == "loss"


def test_the_shoe_runs_out_of_a_card():
    assert blackjack.draw(["AS"] * 6 + [rank + suit for rank in blackjack.RANKS for suit in blackjack.SUITS
                                        if rank + suit not in ("AS", "KD")] * 6 + ["KD"] * 5) == "KD"


def stack(monkeypatch, *cards):
    """Deal these cards: player, dealer, player, dealer, then as drawn."""
    left = list(cards)
    monkeypatch.setattr(blackjack, "draw", lambda dealt: left.pop(0))


def test_a_hand_from_deal_to_payout(store, monkeypatch):
    stack(monkeypatch, "10S", "9H", "5D", "7C", "6S", "10D")
    hand = store.deal("1001", "Ash", 40)
    assert hand["result"] is None and credits(store) == 60 and store.standings()["1001"]["in_play"] == 40
    with pytest.raises(Conflict):
        store.deal("1001", "Ash", 10)
    done = store.play("1001", hand["id"], "hit", 2)  # 21 stands by itself, and the dealer draws to 26
    assert done["result"] == "win" and credits(store) == 140 and store.active_hand("1001") is None
    with pytest.raises(Conflict):
        store.play("1001", hand["id"], "stand", 3)
    assert store.standings()["1001"]["hands_won"] == 1


def test_doubling_takes_a_second_stake_and_a_repeated_click_does_nothing(store, monkeypatch):
    stack(monkeypatch, "5S", "10H", "6D", "8C", "2S")
    hand = store.deal("1001", "Ash", 50)
    with pytest.raises(LookupError):
        store.play("1002", hand["id"], "hit", 2)
    with pytest.raises(Conflict):
        store.play("1001", hand["id"], "hit", 3)
    done = store.play("1001", hand["id"], "double", 2)
    assert done["result"] == "loss" and done["stake"] == 100 and credits(store) == 0

    stack(monkeypatch, "5S", "10H", "6D", "8C")
    hand = store.deal("1002", "Bramble", 60)
    with pytest.raises(NotEnoughCredits):
        store.play("1002", hand["id"], "double", 2)
    assert store.active_hand("1002")["stake"] == 60 and credits(store, "1002") == 40


def test_a_natural_ends_the_hand_at_once(store, monkeypatch):
    stack(monkeypatch, "AS", "9H", "KD", "7C")
    assert store.deal("1001", "Ash", 10)["result"] == "blackjack" and credits(store) == 115


# ---------- Bets ----------
def test_bets_take_the_stake_and_pay_out_once(store):
    won, lost, void = (store.place_bet("1001", "Ash", a_bet(odds=185), 25) for _ in range(3))
    assert credits(store) == 25
    with pytest.raises(NotEnoughCredits):
        store.place_bet("1001", "Ash", a_bet(), 26)
    for _ in range(2):
        store.settle([(won, "won", "m1"), (lost, "lost", "m1"), (void, "void", None)])
    row = store.standings()["1001"]
    assert row["credits"] == 25 + 46 + 25 and row["in_play"] == 0
    assert (row["bets"], row["bets_won"], row["bets_lost"], row["bets_open"]) == (3, 1, 1, 0)


def test_open_bets_are_limited(store):
    for _ in range(MAX_OPEN_BETS):
        store.place_bet("1001", "Ash", a_bet(), 1)
    with pytest.raises(Conflict):
        store.place_bet("1001", "Ash", a_bet(), 1)
    assert credits(store) == 100 - MAX_OPEN_BETS


# ---------- Settling against the site's matches ----------
def view_of(reader, store, user="1001"):
    return GamblingView(reader, store, viewer_id=user, viewer_name="Ash")


def resync(data_dir, at):
    with sqlite3.connect(data_dir / "site.sqlite3") as db:
        db.execute("UPDATE meta SET value = ? WHERE key = 'last_success_at'", (iso(at),))


def test_a_bet_is_on_the_first_game_started_after_it(data_dir):
    store = GamblingStore(data_dir / GAMBLING_DB_NAME)
    with open_reader(data_dir / "site.sqlite3") as reader:
        view = view_of(reader, store)
        rows = reader.player_rows(view.puuids["1002"])
        first, second = rows[-1], rows[-2]
        # Placed as the first game started, so it's about the second.
        bet = store.place_bet("1001", "Ash", a_bet(), 10, placed_at=first["started_at"])
        waiting = store.place_bet("1001", "Ash", a_bet(), 10, placed_at=iso(NOW))
        view.settle()
        bets = {row["id"]: row for row in store.user_bets("1001", 10)}
        assert bets[bet]["match_id"] == second["match_id"]
        assert bets[bet]["status"] == {True: "won", False: "lost", None: "void"}[second["row"]["won"]]
        assert bets[waiting]["status"] == "open"


def test_stale_bets_are_refunded(data_dir):
    store = GamblingStore(data_dir / GAMBLING_DB_NAME)
    store.place_bet("1001", "Ash", a_bet(), 30, placed_at=iso(NOW))
    for days, left in ((13, 70), (15, 100)):
        resync(data_dir, NOW + timedelta(days=days))
        with open_reader(data_dir / "site.sqlite3") as reader:
            view_of(reader, store).settle()
        assert credits(store) == left


def test_a_tag_bet_waits_for_its_scoreboard_then_is_refunded(data_dir):
    store = GamblingStore(data_dir / GAMBLING_DB_NAME)
    with open_reader(data_dir / "site.sqlite3") as reader:
        view = view_of(reader, store)
        latest = reader.player_rows(view.puuids["1002"], limit=1)[0]
    started = datetime.fromisoformat(latest["started_at"].replace("Z", "+00:00"))
    with sqlite3.connect(data_dir / "site.sqlite3") as db:
        db.execute("UPDATE matches SET detail = NULL WHERE match_id = ?", (latest["match_id"],))
    store.place_bet("1001", "Ash", a_bet("mvp"), 30, placed_at=iso(started - timedelta(seconds=1)))
    for wait, status in ((timedelta(hours=1), "open"), (timedelta(days=4), "void")):
        resync(data_dir, started + wait)
        with open_reader(data_dir / "site.sqlite3") as reader:
            view_of(reader, store).settle()
        assert store.user_bets("1001", 5)[0]["status"] == status


def test_each_game_won_pays_ten_credits_once_and_not_retroactively(data_dir):
    store = GamblingStore(data_dir / GAMBLING_DB_NAME)
    with open_reader(data_dir / "site.sqlite3") as reader:
        view = view_of(reader, store)
        view.settle()
        assert all(row["game_wins"] == 0 for row in view.page("t")["leaderboard"])  # nothing for games before now
        since = iso(NOW - timedelta(days=10))
        with sqlite3.connect(store.path) as db:
            db.execute("UPDATE reward_accounts SET since = ?", (since,))
        wins = sum(row["row"]["won"] is True and row["started_at"] > since for row in reader.player_rows(view.puuids["1002"]))
        assert wins
        for hour in (1, 2):
            store.settle_sync("again", [], view.new_wins(NOW + timedelta(hours=hour)))
        row = store.standings()["1002"]
        assert row["game_wins"] == wins and row["credits"] == 100 + 10 * wins


# ---------- The API ----------
async def test_the_page_needs_sign_in_and_hides_ids(data_dir, static_dir):
    settings = settings_for(data_dir, static_dir)
    anonymous = TestClient(TestServer(create_app(settings)))
    await anonymous.start_server()
    try:
        assert (await anonymous.get("/api/gambling")).status == 401
        for path in ("bets", "blackjack", "blackjack/1"):
            assert (await anonymous.post(f"/api/gambling/{path}", json={})).status == 401
    finally:
        await anonymous.close()
    ash, _ = await visitor(settings, MANAGER)
    try:
        page = await ash.get("/api/gambling")
        assert page["me"]["credits"] == 100 and page["me"]["display_name"] == "Ash" and page["hand"] is None
        assert any(player["markets"] for player in page["players"])
        assert len(page["leaderboard"]) >= 6 and all(row["place"] == 1 for row in page["leaderboard"])
        text = json.dumps(page)
        assert not any(f'"{discord_id}"' in text for discord_id in ("1001", "1002", "1003")) and "puuid" not in text
    finally:
        await ash.client.close()


async def test_placing_a_bet(data_dir, static_dir):
    ash, _ = await visitor(settings_for(data_dir, static_dir), MANAGER)
    try:
        page = await ash.get("/api/gambling")
        other = next(player for player in page["players"] if player["display_name"] == "Bramble")
        market = other["markets"][0]
        body = {"player": other["member"], "market": market["key"], "line": market["line"], "odds": market["odds"], "stake": 30}
        assert (await ash.post("/api/gambling/bets", body))["credits"] == 70
        assert (await ash.post("/api/gambling/bets", {**body, "odds": market["odds"] + 500}, 409))["error"] == "odds_changed"
        assert (await ash.post("/api/gambling/bets", {**body, "stake": 71}, 400))["error"] == "not_enough"
        for bad in ({"stake": 0}, {"stake": -5}, {"stake": 1.5}, {"player": "nobody"}, {"market": "jackpot"}):
            assert (await ash.post("/api/gambling/bets", {**body, **bad}, 400))["error"] == "invalid", bad
        assert (await ash.post("/api/gambling/bets", body, 403, **{"X-CSRF-Token": "guess"}))["error"] == "bad_csrf"

        me = next(player for player in page["players"] if player["member"] == page["me"]["member"])
        losing = next(item for item in me["markets"] if item["key"] == "loss")
        against = {"player": me["member"], "market": "loss", "line": None, "odds": losing["odds"], "stake": 1}
        assert (await ash.post("/api/gambling/bets", against, 403))["error"] == "forbidden"

        page = await ash.get("/api/gambling")
        assert page["bets"][0]["label"] == market["label"] and page["bets"][0]["status"] == "open"
        assert page["me"]["in_play"] == 30 and page["me"]["bets"] == 1
        for _, odd in with_odd_values(body):
            response = await ash.client.post("/api/gambling/bets", json=odd, headers={"Origin": ORIGIN, "X-CSRF-Token": ash.csrf})
            assert response.status < 500, odd
    finally:
        await ash.client.close()


async def test_a_kills_bet_is_placed_at_the_line_asked_for(data_dir, static_dir):
    ash, _ = await visitor(settings_for(data_dir, static_dir), MANAGER)
    try:
        page = await ash.get("/api/gambling")
        players = {player["display_name"]: player for player in page["players"]}

        def body(name, key, index):
            line = next(item for item in players[name]["markets"] if item["key"] == key)["lines"][index]
            return {"player": players[name]["member"], "market": key, "line": line["line"], "odds": line["odds"]}

        easy, hard = body("Bramble", "kills_over", 0), body("Bramble", "kills_over", -1)
        assert easy["odds"] < 150 < 1000 < hard["odds"]
        await ash.post("/api/gambling/bets", {**hard, "stake": 5})
        # An easy line's odds don't buy a hard one, nor the other way round.
        assert (await ash.post("/api/gambling/bets", {**easy, "odds": hard["odds"], "stake": 5}, 409))["error"] == "odds_changed"
        for line in (hard["line"] + 30, 15, -0.5, "15.5", None, True, [15.5]):
            assert (await ash.post("/api/gambling/bets", {**hard, "line": line, "stake": 5}, 400))["error"] == "invalid", line
        own = {**body("Ash", "kills_under", 3), "stake": 5}
        assert (await ash.post("/api/gambling/bets", own, 403))["error"] == "forbidden"
        picks = [easy, body("Cinder", "kills_under", 2)]
        quote = await ash.post("/api/gambling/accas/quote", {"picks": picks})
        await ash.post("/api/gambling/accas", {"picks": picks, "odds": quote["odds"], "stake": 5})
        both = {"picks": [easy, body("Bramble", "kills_under", -1)]}  # one kills bet per player
        assert (await ash.post("/api/gambling/accas/quote", both, 400))["error"] == "invalid"
        page = await ash.get("/api/gambling")
        assert page["bets"][0]["label"] == f"Over {hard['line']} kills"
        assert page["accas"][0]["picks"][0]["label"] == f"Over {easy['line']} kills"
    finally:
        await ash.client.close()


async def test_blackjack_over_the_api_keeps_the_dealers_card_hidden(data_dir, static_dir, monkeypatch):
    settings = settings_for(data_dir, static_dir)
    bramble, _ = await visitor(settings, PLAYER)
    drift, _ = await visitor(settings, OUTSIDER)
    try:
        stack(monkeypatch, "10S", "9H", "9D", "8C")
        dealt = await bramble.post("/api/gambling/blackjack", {"stake": 20})
        assert dealt["hand"]["dealer"] == ["9H"] and "8C" not in json.dumps(dealt) and dealt["credits"] == 80
        path = f"/api/gambling/blackjack/{dealt['hand']['id']}"
        assert "8C" not in json.dumps(await bramble.get("/api/gambling"))
        await drift.post(path, {"action": "stand", "cards": 2}, 404)
        await bramble.post(path, {"action": "split", "cards": 2}, 400)
        await bramble.post("/api/gambling/blackjack/x", {"action": "hit", "cards": 2}, 404)
        done = await bramble.post(path, {"action": "stand", "cards": 2})
        assert done["hand"]["result"] == "win" and done["hand"]["dealer"] == ["9H", "8C"] and done["credits"] == 120
        await bramble.post(path, {"action": "stand", "cards": 2}, 409)
        board = (await drift.get("/api/gambling"))["leaderboard"]
        assert board[0]["display_name"] == "Bramble" and board[0]["hands_won"] == 1 and board[1]["place"] == 2
    finally:
        await bramble.client.close()
        await drift.client.close()


# ---------- The match feed ----------
@pytest.fixture(scope="module")
def world():
    return DemoWorld(NOW)


def posted_match(world):
    detail = next(detail for detail in world.details.values())
    started = datetime.fromisoformat(detail["metadata"]["started_at"].replace("Z", "+00:00"))
    account = next(account for account in world.accounts.values()
                   if any(player["puuid"] == account["puuid"] for player in detail["players"]))
    player = next(player for player in detail["players"] if player["puuid"] == account["puuid"])
    won = next(team["won"] for team in detail["teams"] if team["team_id"] == player["team_id"])
    return detail, started, account, won


def test_the_feed_settles_and_lists_a_matchs_bets(world, store):
    detail, started, account, won = posted_match(world)
    match_id, owners = detail["metadata"]["match_id"], {account["puuid"]: {"1002"}}
    before, after = iso(started - timedelta(hours=1)), iso(started + timedelta(minutes=5))

    def lines(earlier=False):
        return settle_match_bets(store.path, match_id, started, detail, owners, lambda user, moment: earlier)

    assert lines() is None and not store.path.exists()  # nobody has ever gambled
    store.place_bet("1001", "*Ash* <@12345678901234567>", a_bet("win" if won else "loss"), 20, placed_at=before)
    store.place_bet("1003", "Cinder", a_bet("loss" if won else "win"), 10, placed_at=before)
    late = store.place_bet("1003", "Cinder", a_bet(), 10, placed_at=after)
    assert lines(earlier=True) is None  # they played another game first, which these bets are about
    text = lines()
    header, win, loss, collected = text.split("\n")
    assert header == "🎲 **Bets**" and win.startswith("✅ **Bramble** to ") and win.endswith("won **40** (20 at 2.00)")
    assert loss.startswith("❌ **Bramble** to ") and loss.endswith(": Cinder −10") and collected == "💰 **Bramble** gets **10**"
    assert "<@12345678901234567>" not in text and "\\*Ash\\*" in text
    assert text == lines() and credits(store) == 120  # a retried post lists them again without paying twice
    assert [bet["id"] for bet in store.open_bets()] == [late]


def settled_bet(bettor, status, stake, market="lvp", *, odds=249, player="Bramble", line=None):
    return {"discord_id": bettor, "bettor": bettor, "player_id": player, "player_name": player, "market": market,
            "line": line, "odds": odds, "stake": stake, "status": status,
            "payout": {"won": stake * odds // 100, "void": stake}.get(status, 0),
            "forfeit": stake if status == "lost" and bettor != player else 0}


def test_the_same_bet_from_several_people_shares_a_line():
    text = bets_text([
        settled_bet("Ash", "won", 10, "clutch", odds=649), settled_bet("Cinder", "lost", 50),
        settled_bet("Drift", "lost", 120, odds=230), settled_bet("Ash", "lost", 5), settled_bet("Ash", "lost", 5, odds=260),
        settled_bet("Bramble", "lost", 30, "win"), settled_bet("Cinder", "lost", 15, "kills_over", player="Ash", line=14.5),
    ])
    assert text.split("\n") == [
        "🎲 **Bets**",
        "✅ **Bramble** to win a clutch: Ash won **64** (10 at 6.49)",
        "❌ **Bramble** to get LVP: Drift −120, Cinder −50, Ash −10",
        "❌ **Bramble** to win: Bramble −30",  # their own stake, which they don't get back
        "❌ **Ash** to get over 14.5 kills: Cinder −15",
        "💰 **Bramble** gets **180**, **Ash** gets **15**",
    ]


def test_wins_at_different_odds_stay_apart_and_refunds_collect_nothing():
    text = bets_text([settled_bet("Ash", "void", 10, "win"), settled_bet("Ash", "won", 10, odds=200),
                      settled_bet("Ash", "won", 10, odds=300), settled_bet("Ash", "won", 10, odds=300)])
    assert text.split("\n")[1:] == ["✅ **Bramble** to get LVP: Ash won **60** (20 at 3.00), Ash won **20** (10 at 2.00)",
                                    "↩️ **Bramble** to win: Ash refunded 10"]


def test_a_long_list_of_bets_is_cut_short_but_still_says_who_collects():
    crowd = [settled_bet(f"{'x' * 28}{index}", "lost", 1) for index in range(MAX_BETTORS + 4)]
    assert ", 4 more\n💰 **Bramble** gets **12**" in bets_text(crowd)
    text = bets_text([{**bet, "market": "kills_over", "line": line + 0.5} for line in range(12) for bet in crowd])
    assert "more\n💰 **Bramble** gets **144**" in text and "\n…and " in text and len(text) < 1300
    few = bets_text([settled_bet("Ash", "won", 1, "kills_over", line=line + 0.5) for line in range(14)])
    assert few.endswith("\n…and 4 more")


async def test_the_feed_post_carries_the_bets_only_in_the_websites_server(world, store):
    detail, started, account, _ = posted_match(world)
    match_id = detail["metadata"]["match_id"]
    store.place_bet("1001", "Ash", a_bet(), 20, placed_at=iso(started - timedelta(hours=1)))
    accounts = {"1002": {"name": account["name"], "tag": account["tag"]}}

    async def post(site_guild):
        cycle = make_cycle(accounts=accounts, feeds={"1": {"channel_id": 2, "started_at": "2020-01-01T00:00:00Z"}})
        cycle.app.settings = SimpleNamespace(affinity="eu", gambling_file=store.path, site_guild_id=site_guild)
        cycle.app.cache.get.return_value = detail
        await cycle.process_match(match_id, {"started": started, "region": "eu"})
        return cycle.client.get_channel().send.await_args.kwargs["content"]

    assert "Bets" not in await post("99") and store.open_bets()
    content = await post("1")
    assert content.startswith("<@1002>") and "🎲 **Bets**\n" in content and " **Bramble** to win: Ash " in content
    assert not store.open_bets()


async def test_an_earlier_unposted_game_keeps_a_bet_open_in_the_feed(world, store):
    detail, started, account, _ = posted_match(world)
    store.place_bet("1001", "Ash", a_bet(), 20, placed_at=iso(started - timedelta(hours=2)))
    cycle = make_cycle(accounts={"1002": {"name": account["name"], "tag": account["tag"]}})
    cycle.app.settings = SimpleNamespace(affinity="eu", gambling_file=store.path, site_guild_id="1")
    cycle.histories = {next(iter(cycle.linked)): [{"meta": {"id": "x", "started_at": iso(started - timedelta(hours=1))}}]}
    assert await cycle.match_bets("1", detail["metadata"]["match_id"], started, detail) is None
    assert store.open_bets()


# ---------- Lost stakes and pings ----------
def test_a_lost_stake_goes_to_the_player_once_but_never_back_to_yourself(store):
    lost, won, void = (store.place_bet("1001", "Ash", a_bet(), 10) for _ in range(3))
    for _ in range(2):
        store.settle([(lost, "lost", "m1"), (won, "won", "m1"), (void, "void", None)])
    assert credits(store, "1002") == 110 and credits(store) == 100  # -10, +10, refunded
    own = store.place_bet("1001", "Ash", a_bet(player="1001"), 40)
    store.settle([(own, "lost", "m2")])
    assert credits(store) == 60


def test_a_lost_stake_keeps_an_existing_wallets_name_and_credits(store):
    store.settle([(store.place_bet("1002", "New name", a_bet(player="1003"), 30), "lost", "m")])
    store.settle([(store.place_bet("1001", "Ash", a_bet(), 10), "lost", "m")])
    assert store.standings()["1002"]["name"] == "New name" and credits(store, "1002") == 80


def test_an_existing_file_is_upgraded_without_pinging_about_old_bets(store):
    with sqlite3.connect(store.path) as db:
        db.executescript(MIGRATIONS[0] + "PRAGMA user_version = 1;")
        db.execute("INSERT INTO wallets VALUES ('1001', 'Ash', 90, ?)", (iso(NOW),))
        db.execute("INSERT INTO bets (discord_id, player_id, player_name, market, odds, stake, placed_at) "
                   "VALUES ('1001', '1002', 'Bramble', 'win', 200, 10, ?)", (iso(NOW),))
    assert store.unannounced_bets("2000", 10) == [] and len(store.open_bets()) == 1
    store.place_bet("1001", "Ash", a_bet(), 10)
    assert len(store.unannounced_bets("2000", 10)) == 1


def pinger(store, *, feeds=None, site_guild="1", error=None):
    channel = SimpleNamespace(send=AsyncMock(side_effect=error))
    app = SimpleNamespace(settings=SimpleNamespace(gambling_file=store.path, site_guild_id=site_guild),
                          state=SimpleNamespace(load_matchfeeds=lambda: {"1": {"channel_id": 2}} if feeds is None else feeds))
    return Mock(get_channel=Mock(return_value=channel)), app, channel.send


async def test_the_player_is_pinged_once_and_nobody_else_is(store):
    client, app, send = pinger(store)
    await ping_new_bets(client, app)
    assert not store.path.exists()
    store.place_bet("1001", "*Ash* <@12345678901234567>", a_bet(odds=185), 20)
    store.place_bet("1001", "*Ash* <@12345678901234567>", a_bet("mvp"), 5)
    store.place_bet("1002", "Bramble", a_bet(), 5)  # on themselves
    store.place_bet("1003", "Cinder", a_bet(player="1001"), 5, placed_at=iso(NOW - timedelta(hours=2)))  # old news
    await ping_new_bets(client, app)
    await ping_new_bets(client, app)
    send.assert_awaited_once()
    text, allowed = send.await_args.args[0], send.await_args.kwargs["allowed_mentions"]
    assert "bet 20 on <@1002> to win at 1.85" in text and text.count("<@1002>") == 2
    assert "<@12345678901234567>" not in text and "Cinder" not in text
    assert [user.id for user in allowed.users] == [1002] and allowed.everyone is False and allowed.roles is False


async def test_a_ping_is_retried_after_an_outage_but_not_when_the_channel_is_gone(store):
    store.place_bet("1001", "Ash", a_bet(), 20)
    response = SimpleNamespace(status=500, reason="down")
    client, app, _ = pinger(store, error=discord.HTTPException(response, "down"))
    await ping_new_bets(client, app)
    assert store.unannounced_bets("2000", 10)
    client, app, _ = pinger(store, error=discord.Forbidden(SimpleNamespace(status=403, reason="no"), "no"))
    await ping_new_bets(client, app)
    assert not store.unannounced_bets("2000", 10)


async def test_pings_need_the_websites_server_to_have_a_feed_and_come_in_batches(store):
    for _ in range(MAX_BETS + 2):
        store.place_bet("1001", "Ash", a_bet(), 1)
    for options in ({"feeds": {}}, {"feeds": {"9": {"channel_id": 2}}}, {"site_guild": None}):
        client, app, send = pinger(store, **options)
        await ping_new_bets(client, app)
        send.assert_not_awaited()
    client, app, send = pinger(store)
    for _ in range(3):
        await ping_new_bets(client, app)
    assert [call.args[0].count("<@1002>") for call in send.await_args_list] == [MAX_BETS, 2]

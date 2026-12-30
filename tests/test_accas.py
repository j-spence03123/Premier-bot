"""Accas: one bet on several picks. Their odds, settling, cashing out, the API and what the bot says about them."""
# ruff: noqa: F811 (the fixtures come from test_gambling)

import json
import sqlite3
from datetime import datetime, timedelta

import pytest
from test_gambling import (  # noqa: F401  (fixtures)
    NOW,
    built_demo,
    credits,
    data_dir,
    game,
    iso,
    pinger,
    posted_match,
    settled_bet,
    static_dir,
    store,
    view_of,
    world,
)
from test_premier_site import MANAGER, PLAYER, settings_for, visitor, with_odd_values

from services.bet_pings import ping_new_bets
from services.feed_bets import MAX_BETTORS, bets_text, settle_match_bets
from website import gambling_odds as odds
from website.demo import MEMBERS, _puuid
from website.gambling_state import GAMBLING_DB_NAME, MAX_OPEN_BETS, MIGRATIONS, GamblingStore, NotEnoughCredits
from website.premier_state import Conflict
from website.store import open_reader

PUUIDS = {member["id"]: [_puuid(name) for name, *_ in member["accounts"]] for member in MEMBERS}
NAMES = {"1001": "Ash", "1002": "Bramble", "1003": "Cinder", "1004": "Drift", "1005": "Echo"}


def pick(player="1002", market="win", price=200, group=None, line=None, status="open", match_id=None):
    return {"player_id": player, "player_name": NAMES[player], "market": market, "line": line, "odds": price,
            "group_odds": group or price, "accounts": PUUIDS[player], "status": status, "match_id": match_id}


def place(store, *picks, stake=10, user="1001", placed_at=None):
    return store.place_acca(user, NAMES[user], picks, odds.acca_odds(picks), stake, placed_at)


def the_acca(store, user="1001"):
    return store.user_accas(user, 10)[0]


def ids(store, user="1001"):
    return [item["id"] for item in the_acca(store, user)["picks"]]


# ---------- Odds ----------
def test_picks_on_different_players_multiply():
    assert odds.acca_odds([pick(price=185), pick("1003", price=210), pick("1004", "mvp", 420)]) == 1631
    assert odds.acca_odds([pick(player, "ace", 2000) for player in NAMES]) == odds.MAX_ACCA_ODDS
    assert [odds.acca_name(count) for count in (2, 3, 4, 8)] == ["double", "treble", "4-fold", "8-fold"]


def test_picks_on_one_player_are_priced_on_how_often_they_land_together():
    always = [game(True, 20, 10)] * 10 + [game(False, 10, 20)] * 10      # wins exactly when going positive
    never = [game(True, 10, 20)] * 10 + [game(False, 20, 10)] * 10
    picks = [("win", None), ("positive", None)]
    singles = [odds.together_odds(always, [each]) for each in picks]
    assert singles == [next(offer["odds"] for offer in odds.offers(always) if offer["key"] == key) for key, _ in picks]
    assert max(singles) <= odds.together_odds(always, picks) < odds.multiplied(singles)
    # Never having landed together doesn't make them pay more.
    assert odds.together_odds(never, picks) < odds.multiplied(odds.together_odds(never, [each]) for each in picks)


@pytest.mark.parametrize("games", [[], [game()], [game(tags=None)] * 20, [game(None, 0, 0, None)] * 6])
def test_any_history_gets_sane_odds_for_every_mix_of_picks(games):
    picks = [("win", None), ("mvp", None), ("ace", None), ("kills_over", 14.5), ("positive", None)]
    for count in range(1, len(picks) + 1):
        assert odds.MIN_ODDS <= odds.together_odds(games, picks[:count]) <= odds.MAX_ODDS ** count


def test_a_void_pick_is_taken_out():
    others = [pick(price=200, status="won", match_id="a"), pick("1003", price=300, status="won", match_id="b")]
    assert odds.acca_odds([*others, pick("1004", price=500, status="void")]) == 600
    # From a pair on one player: what's left is worth at least its own odds, and no more than the pair was.
    pair = [pick(price=190, group=290, status="void"), pick(market="positive", price=200, group=290, status="won")]
    assert odds.acca_odds(pair) == 200
    assert odds.acca_odds([{**each, "status": "void"} for each in pair]) == 100


def test_wins_in_the_same_game_count_once():
    shared = [pick(price=190, status="won", match_id="m"), pick("1003", price=210, status="won", match_id="m")]
    assert odds.acca_odds(shared) == 210
    assert odds.acca_odds([shared[0], {**shared[1], "match_id": "n"}]) == 399
    # Only the win is shared: the other player's MVP still multiplies.
    with_mvp = [shared[0], {**shared[1], "group_odds": 700}, pick("1003", "mvp", 400, 700, status="won", match_id="m")]
    assert odds.acca_odds(with_mvp) == 700
    placed = [pick(price=190), pick("1003", price=210), pick("1004", "loss", 150), pick("1005", "ace", 1000)]
    assert odds.acca_odds(placed) == 5985 and odds.same_game_odds(placed) == 1470  # 2.10 x 10.00, less for the second


def test_players_in_the_same_game_pay_less_than_multiplied():
    """Their results go together, so multiplying them would hand out credits."""
    team = [pick(price=150, status="won", match_id="m"),
            *(pick(player, "positive", 200, status="won", match_id="m") for player in ("1003", "1004", "1005"))]
    assert [odds.acca_odds(team[:count]) for count in (1, 2, 3, 4)] == [150, 210, 294, 411]
    assert odds.acca_odds([*team[:3], {**team[3], "match_id": "n"}]) == 588  # one of them played separately
    assert odds.acca_odds([pick(price=110, status="won", match_id="m"), team[1]]) == 200  # never less than one alone
    for picks in (team, team[1:], [pick(price=150), pick(market="positive", price=200, group=220), pick("1003", "loss")]):
        assert max(item["odds"] for item in picks) <= odds.same_game_odds(picks) <= odds.acca_odds(
            [{**item, "status": "open", "match_id": None} for item in picks])


# ---------- Settling ----------
def test_every_pick_has_to_land(store):
    place(store, pick(), pick("1003", price=300), stake=10)
    first, second = ids(store)
    assert credits(store) == 90 and store.standings()["1001"]["in_play"] == 10
    store.settle([], [(first, "won", "m1")])
    assert the_acca(store)["status"] == "open" and credits(store) == 90
    for _ in range(2):  # the bot and the website may both settle it
        store.settle([], [(second, "won", "m2")])
    row = store.standings()["1001"]
    assert the_acca(store)["status"] == "won" and the_acca(store)["match_id"] == "m2" and row["credits"] == 150
    assert (row["bets"], row["bets_won"], row["bets_open"], row["in_play"]) == (1, 1, 0, 0)


def test_the_first_pick_to_lose_loses_it_and_its_player_gets_the_stake(store):
    place(store, pick(), pick("1003"), pick("1004"), stake=30)
    first, second, third = ids(store)
    store.settle([], [(second, "lost", "m1"), (first, "won", "m2"), (third, "lost", "m2")])
    store.settle([], [(third, "won", "m3")])
    acca = the_acca(store)
    assert (acca["status"], acca["match_id"], acca["lost_pick"], acca["payout"]) == ("lost", "m1", second, 0)
    assert credits(store) == 70 and credits(store, "1003") == 130 and "1004" not in store.standings()
    # Letting yourself down doesn't pay you back.
    place(store, pick("1001"), pick("1002"), stake=10)
    store.settle([], [(ids(store)[0], "lost", "m4")])
    assert credits(store) == 60


def test_void_picks_shorten_an_acca_and_a_fully_void_one_is_refunded(store):
    for results, left in ((("won", "void"), 110), (("void", "void"), 110)):
        place(store, pick(), pick("1003", price=300), stake=10)
        store.settle([], list(zip(ids(store), results, ("m1", None))))
        assert credits(store) == left
    assert {acca["status"] for acca in store.user_accas("1001", 5)} == {"won", "void"}


def test_an_acca_takes_its_stake_once_and_counts_as_one_open_bet(store):
    with pytest.raises(NotEnoughCredits):
        place(store, pick(), pick("1003"), stake=101)
    assert store.live_accas() == []
    for _ in range(MAX_OPEN_BETS):
        place(store, pick(), pick("1003"), stake=1)
    with pytest.raises(Conflict):
        place(store, pick(), pick("1003"), stake=1)
    with pytest.raises(Conflict):
        store.place_bet("1001", "Ash", pick(), 1)
    assert credits(store) == 100 - MAX_OPEN_BETS


def test_an_older_file_gains_accas(store):
    with sqlite3.connect(store.path) as db:
        db.executescript("".join(MIGRATIONS[:2]) + "PRAGMA user_version = 2;")
    store.place_bet("1001", "Ash", pick(), 5)
    place(store, pick(), pick("1003"))
    assert len(store.live_accas()) == 1 and len(store.open_bets()) == 1


# ---------- Settling and cashing out against the site's matches ----------
def games_of(reader, view, user):
    """(started, won, match ID) for a member's stored games, oldest first."""
    return [(datetime.fromisoformat(row["started_at"].replace("Z", "+00:00")), row["row"]["won"], row["match_id"])
            for row in reversed(reader.player_rows(view.puuids[user]))]


def sync(data_dir, at, *unheard):
    """A site sync at this time, which couldn't get the match history of the accounts in ``unheard``."""
    with sqlite3.connect(data_dir / "site.sqlite3") as db:
        checked = json.loads(db.execute("SELECT value FROM meta WHERE key = 'history_checked'").fetchone()[0])
        fresh = {puuid: old if puuid in unheard else iso(at) for puuid, old in checked.items()}
        db.executemany("UPDATE meta SET value = ? WHERE key = ?",
                       ((iso(at), "last_success_at"), (json.dumps(fresh), "history_checked")))


def unlink(data_dir, puuid):
    with sqlite3.connect(data_dir / "site.sqlite3") as db:
        db.execute("DELETE FROM accounts WHERE puuid = ?", (puuid,))
        db.execute("DELETE FROM match_players WHERE puuid = ?", (puuid,))
        checked = json.loads(db.execute("SELECT value FROM meta WHERE key = 'history_checked'").fetchone()[0])
        checked.pop(puuid, None)
        db.execute("UPDATE meta SET value = ? WHERE key = 'history_checked'", (json.dumps(checked),))


def settle_at(data_dir, store, at, *unheard):
    sync(data_dir, at, *unheard)
    with open_reader(data_dir / "site.sqlite3") as reader:
        view_of(reader, store).settle()


def test_each_pick_is_on_that_players_first_game_after_the_acca(data_dir):
    store = GamblingStore(data_dir / GAMBLING_DB_NAME)
    with open_reader(data_dir / "site.sqlite3") as reader:
        view = view_of(reader, store)
        placed = max(games_of(reader, view, user)[-3][0] for user in ("1002", "1003")) - timedelta(seconds=1)
        expected = {user: next(each for each in games_of(reader, view, user) if each[0] > placed) for user in ("1002", "1003")}
        place(store, *(pick(user, "win" if expected[user][1] else "loss") for user in expected), placed_at=iso(placed))
        view.settle()
    acca = the_acca(store)
    assert acca["status"] == "won" and [each["match_id"] for each in acca["picks"]] == [expected[user][2] for user in expected]
    shared = expected["1002"][2] == expected["1003"][2] and expected["1002"][1] is not None
    assert acca["payout"] == (20 if shared else 40)


@pytest.fixture
def half_landed(data_dir):
    """An acca from an hour ago with Bramble's pick landed and Cinder still to play."""
    store = GamblingStore(data_dir / GAMBLING_DB_NAME)
    place(store, pick(), pick("1003", price=300), stake=10, placed_at=iso(NOW - timedelta(minutes=1)))
    store.settle([], [(ids(store)[0], "won", "m1")])
    return store


def add_game(data_dir, user, started, won):
    """A new stored game for a member's account, copied from their latest."""
    with open_reader(data_dir / "site.sqlite3") as reader:
        store = GamblingStore(data_dir / "unused.sqlite3")
        latest = reader.player_rows(view_of(reader, store).puuids[user], limit=1)[0]
    with sqlite3.connect(data_dir / "site.sqlite3") as db:
        for table in ("matches", "match_players"):
            columns = [row[1] for row in db.execute(f"PRAGMA table_info({table})")]
            row = dict(zip(columns, db.execute(f"SELECT * FROM {table} WHERE match_id = ?" +
                                               (" AND puuid = ?" if table == "match_players" else ""),
                                               (latest["match_id"], latest["puuid"])[:1 + (table == "match_players")]).fetchone()))
            row["match_id"] = f"new-{started.timestamp()}"
            if "started_at" in row:
                row["started_at"] = iso(started)
            if "row" in row:
                row["row"] = json.dumps({**latest["row"], "won": won})
            db.execute(f"INSERT INTO {table} ({', '.join(row)}) VALUES ({', '.join('?' * len(row))})", tuple(row.values()))


def value_now(data_dir, store):
    with open_reader(data_dir / "site.sqlite3") as reader:
        return view_of(reader, store).cash_out(the_acca(store))


def test_cash_out_needs_a_landed_pick_and_is_worth_less_than_the_full_return(data_dir):
    store = GamblingStore(data_dir / GAMBLING_DB_NAME)
    place(store, pick(), pick("1003", price=300), stake=10, placed_at=iso(NOW - timedelta(minutes=1)))
    assert value_now(data_dir, store)[0] is None
    store.settle([], [(ids(store)[0], "won", "m1")])
    value, _ = value_now(data_dir, store)
    with open_reader(data_dir / "site.sqlite3") as reader:
        now = odds.together_odds(view_of(reader, store).recent("1003")[0], [("win", None)])
    assert now < 300 and value == 18  # 90% of the 20 the first pick has made; Cinder looking likelier adds nothing
    # When what's left looks less likely than it did, it's worth less.
    with sqlite3.connect(store.path) as db:
        db.execute("UPDATE acca_picks SET group_odds = 110, odds = 110 WHERE player_id = '1003'")
    assert value_now(data_dir, store)[0] == int(22 * 100 / now * 0.9) < 18


def test_unlinking_an_account_cant_raise_or_free_a_cash_out(data_dir, half_landed):
    """Its games go with it, so its odds would start again and a lost game would never be seen."""
    before, _ = value_now(data_dir, half_landed)
    half_landed.cash_out("1001", the_acca(half_landed)["id"], before, 1)
    asked = datetime.fromisoformat(the_acca(half_landed)["cash_at"].replace("Z", "+00:00"))
    unlink(data_dir, PUUIDS["1003"][0])
    settle_at(data_dir, half_landed, asked + timedelta(days=2))
    assert the_acca(half_landed)["status"] == "cashing"
    settle_at(data_dir, half_landed, asked + timedelta(days=15))  # nor does it wait for ever
    assert the_acca(half_landed)["status"] == "cashed" and credits(half_landed) == 90 + before
    with sqlite3.connect(half_landed.path) as db:
        db.execute("UPDATE accas SET status = 'open', cash_at = NULL")
    value, reason = value_now(data_dir, half_landed)
    assert value is None and "Cinder has unlinked" in reason


def test_a_cash_out_is_paid_after_an_hour_if_no_game_was_under_way(data_dir, half_landed):
    value, _ = value_now(data_dir, half_landed)
    half_landed.cash_out("1001", the_acca(half_landed)["id"], value, 1)
    acca = the_acca(half_landed)
    asked = datetime.fromisoformat(acca["cash_at"].replace("Z", "+00:00"))
    assert acca["status"] == "cashing" and credits(half_landed) == 90 and value_now(data_dir, half_landed)[0] is None
    # A game started since doesn't count, even a lost one.
    add_game(data_dir, "1003", asked + timedelta(minutes=5), False)
    settle_at(data_dir, half_landed, asked + timedelta(minutes=50))
    assert the_acca(half_landed)["status"] == "cashing"
    for minutes in (61, 70):
        settle_at(data_dir, half_landed, asked + timedelta(minutes=minutes))
        assert the_acca(half_landed)["status"] == "cashed" and credits(half_landed) == 90 + value
    row = half_landed.standings()["1001"]
    assert (row["bets"], row["bets_won"], row["bets_lost"], row["in_play"]) == (1, 0, 0, 0)


def test_a_cash_out_waits_until_the_match_history_has_really_been_checked(data_dir, half_landed):
    """A sync goes through even when the API is down, so on its own it doesn't mean there was no game."""
    half_landed.cash_out("1001", the_acca(half_landed)["id"], 15, 1)
    asked = datetime.fromisoformat(the_acca(half_landed)["cash_at"].replace("Z", "+00:00"))
    sync(data_dir, asked)
    settle_at(data_dir, half_landed, asked + timedelta(hours=5), PUUIDS["1003"][0])
    assert the_acca(half_landed)["status"] == "cashing"
    settle_at(data_dir, half_landed, asked + timedelta(hours=6), PUUIDS["1002"][0])  # already landed: nothing to check
    assert the_acca(half_landed)["status"] == "cashed" and credits(half_landed) == 105


def test_a_cash_out_asked_for_again_starts_its_hour_again(half_landed):
    half_landed.cash_out("1001", the_acca(half_landed)["id"], 15, 1)
    asked = the_acca(half_landed)["cash_at"]
    half_landed.settle_sync("one", [], [], [], [(the_acca(half_landed)["id"], iso(NOW - timedelta(days=1)))])
    assert the_acca(half_landed)["status"] == "cashing"
    half_landed.settle_sync("two", [], [], [], [(the_acca(half_landed)["id"], asked)])
    assert the_acca(half_landed)["status"] == "cashed"


@pytest.mark.parametrize("won, status, left", [(False, "lost", 90), (True, "won", 150)])
def test_a_game_already_under_way_beats_a_cash_out(data_dir, half_landed, won, status, left):
    """Nobody can cash out because they've seen how a game is going before the site has."""
    half_landed.cash_out("1001", the_acca(half_landed)["id"], 30, 1)
    asked = datetime.fromisoformat(the_acca(half_landed)["cash_at"].replace("Z", "+00:00"))
    with sqlite3.connect(half_landed.path) as db:
        db.execute("UPDATE accas SET placed_at = ?", (iso(asked - timedelta(minutes=40)),))
    add_game(data_dir, "1003", asked - timedelta(minutes=30), won)
    settle_at(data_dir, half_landed, asked + timedelta(minutes=61))
    acca = the_acca(half_landed)
    assert (acca["status"], acca["cash_value"], credits(half_landed)) == (status, None, left)


def test_no_cash_out_while_a_played_game_waits_for_its_scoreboard(data_dir):
    store = GamblingStore(data_dir / GAMBLING_DB_NAME)
    placed = NOW + timedelta(minutes=1)
    place(store, pick(), pick("1003", "mvp", 400), stake=10, placed_at=iso(placed))
    store.settle([], [(ids(store)[0], "won", "m1")])
    store.cash_out("1001", the_acca(store)["id"], 15, 1)
    asked = datetime.fromisoformat(the_acca(store)["cash_at"].replace("Z", "+00:00"))
    with sqlite3.connect(store.path) as db:
        db.execute("UPDATE accas SET cash_at = ?", (iso(asked + timedelta(minutes=30)),))
    add_game(data_dir, "1003", placed + timedelta(minutes=5), True)
    with sqlite3.connect(data_dir / "site.sqlite3") as db:
        db.execute("UPDATE matches SET detail = NULL WHERE match_id LIKE 'new-%'")
    settle_at(data_dir, store, asked + timedelta(hours=3))
    assert the_acca(store)["status"] == "cashing" and credits(store) == 90  # neither paid nor settled yet
    with sqlite3.connect(store.path) as db:
        db.execute("UPDATE accas SET status = 'open', cash_at = NULL")
    value, reason = value_now(data_dir, store)
    assert value is None and "scoreboard" in reason


def test_a_cash_out_needs_the_acca_it_was_worked_out_for(half_landed):
    acca_id = the_acca(half_landed)["id"]
    with pytest.raises(LookupError):
        half_landed.cash_out("1002", acca_id, 30, 1)
    with pytest.raises(Conflict):
        half_landed.cash_out("1001", acca_id, 30, 0)  # a result has come in since
    half_landed.cash_out("1001", acca_id, 30, 1)
    with pytest.raises(Conflict):
        half_landed.cash_out("1001", acca_id, 30, 1)


# ---------- The API ----------
def wire(player, *keys):
    markets = {market["key"]: market for market in player["markets"]}
    return [{"player": player["member"], "market": key, "line": markets[key]["line"], "odds": markets[key]["odds"]}
            for key in keys]


async def test_quoting_placing_and_cashing_out_an_acca(data_dir, static_dir):
    ash, _ = await visitor(settings_for(data_dir, static_dir), MANAGER)
    bramble, _ = await visitor(settings_for(data_dir, static_dir), PLAYER)
    try:
        page = await ash.get("/api/gambling")
        players = {player["display_name"]: player for player in page["players"]}
        picks = wire(players["Bramble"], "win", "positive") + wire(players["Cinder"], "win")
        quote = await ash.post("/api/gambling/accas/quote", {"picks": picks})
        assert quote["name"] == "treble" and quote["same_game_odds"] < quote["odds"]
        assert quote["odds"] <= odds.multiplied(item["odds"] for item in picks) and set(quote["tied"]) <= {"Bramble"}
        body = {"picks": picks, "odds": quote["odds"], "stake": 30}
        assert (await ash.post("/api/gambling/accas", {**body, "odds": quote["odds"] + 1}, 409))["error"] == "odds_changed"
        stale = [{**picks[0], "odds": picks[0]["odds"] + 1}, *picks[1:]]
        assert (await ash.post("/api/gambling/accas", {**body, "picks": stale}, 409))["error"] == "odds_changed"
        assert (await ash.post("/api/gambling/accas", {**body, "stake": 101}, 400))["error"] == "not_enough"
        for bad in (picks[:1], picks[:1] * 2, picks * 3, "win", [1, 2], None,
                    wire(players["Bramble"], "win", "loss"), wire(players["Bramble"], "kills_over", "kills_under")):
            assert (await ash.post("/api/gambling/accas", {**body, "picks": bad}, 400))["error"] == "invalid", bad
        own = wire(players["Ash"], "loss") + picks[:1]
        assert (await ash.post("/api/gambling/accas/quote", {"picks": own}, 403))["error"] == "forbidden"
        placed = await ash.post("/api/gambling/accas", body)
        assert placed["credits"] == 70

        page = await ash.get("/api/gambling")
        acca = page["accas"][0]
        assert (acca["name"], acca["status"], acca["odds"], acca["cash_out"]) == ("treble", "open", quote["odds"], None)
        assert acca["returns"] == 30 * quote["odds"] // 100 and page["me"]["in_play"] == 30 and page["me"]["bets"] == 1
        path = f"/api/gambling/accas/{acca['id']}/cashout"
        assert (await ash.post(path, {"value": 1}, 409))["error"] == "conflict"  # nothing has landed

        store = GamblingStore(data_dir / GAMBLING_DB_NAME)
        store.settle([], [(ids(store)[2], "won", "m1")])
        value = (await ash.get("/api/gambling"))["accas"][0]["cash_out"]
        assert (await ash.post(path, {"value": value + 1}, 409))["error"] == "value_changed"
        await bramble.post(path, {"value": value}, 404)
        await ash.post("/api/gambling/accas/x/cashout", {"value": value}, 404)
        assert (await ash.post(path, {"value": value}))["value"] == value
        await ash.post(path, {"value": value}, 409)
        page = await ash.get("/api/gambling")
        assert page["accas"][0]["cashing"]["value"] == value and page["me"]["credits"] == 70
        assert "1002" not in str(page["accas"])
        for _, odd in with_odd_values(body):
            response = await ash.client.post("/api/gambling/accas", json=odd, headers={
                "Origin": "http://127.0.0.1:8090", "X-CSRF-Token": ash.csrf})
            assert response.status < 500, odd
    finally:
        await ash.client.close()
        await bramble.client.close()


# ---------- The bot ----------
def feed(store, detail, started, account):
    return settle_match_bets(store.path, detail["metadata"]["match_id"], started, detail, {account["puuid"]: {"1002"}},
                             lambda user, moment: False)


def test_the_feed_says_what_a_match_did_to_an_acca(world, store):
    detail, started, account, won = posted_match(world)
    before = iso(started - timedelta(hours=1))
    right, wrong = ("win", "loss") if won else ("loss", "win")
    place(store, pick(market=right), pick("1003"), pick("1004"), placed_at=before)                 # goes on
    place(store, pick(market=wrong), pick("1003"), stake=20, user="1004", placed_at=before)         # lost
    place(store, pick(market=right, price=150), pick("1004"), user="1003", placed_at=before)        # wins with this
    store.settle([], [(ids(store, "1003")[1], "won", "earlier")])
    text = feed(store, detail, started, account)
    phrase = odds.phrase(wrong, None)
    assert text.split("\n") == ["🎲 **Bets**", "🎉 Cinder's double won **30** (10 at 3.00)",
                                f"💔 Drift's double −20: needed **Bramble** {phrase}",
                                "🎟️ Still on: Ash's treble (2 to go)", "💰 **Bramble** gets **20**"]
    assert feed(store, detail, started, account) == text and credits(store, "1002") == 120  # a retried post pays nothing more


def an_acca(status, *picks, bettor="Ash", **changes):
    """An acca as the feed gets it, last touched by match "m"."""
    picks = [{**each, "id": number} for number, each in enumerate(picks)]
    return {"bettor": bettor, "status": status, "stake": 10, "payout": 0, "forfeit": 0, "match_id": "m", "lost_pick": None,
            "picks": picks, **changes}


def test_finished_accas_survive_a_long_list_of_bets():
    singles = [settled_bet("Drift", "won", 1, "kills_over", line=line + 0.5) for line in range(10)]
    singles += [{**settled_bet("Echo", "lost", 5), "player_id": "1002"}] * 2
    won = an_acca("won", pick(price=200, status="won", match_id="m"), pick("1003", price=310, status="won", match_id="n"),
                  payout=62)
    lost = an_acca("lost", pick(status="lost", match_id="m"), pick("1003"), bettor="Drift", stake=40, forfeit=40, lost_pick=0)
    elsewhere = [{**lost, "match_id": "n"}, {**won, "status": "cashed"}]
    lines = bets_text(singles, [lost, *elsewhere, won], "m").split("\n")
    assert lines[1:3] == ["🎉 Ash's double won **62** (10 at 6.20)", "💔 Drift's double −40: needed **Bramble** to win"]
    # Two of the winning bets didn't fit, nor did the two lost ones.
    assert lines[-2:] == ["…and 4 more", "💰 **Bramble** gets **50**"] and len(lines) == 13
    assert bets_text([], elsewhere, "m") is None


def test_accas_still_on_share_a_line_that_is_never_cut():
    picks = pick(status="won", match_id="m"), pick("1003"), pick("1004")
    text = bets_text([], [an_acca("open", *picks), an_acca("cashing", *picks[:2], bettor="Echo")], "m")
    assert text == "🎲 **Bets**\n🎟️ Still on: Ash's treble (2 to go), Echo's double (1 to go)"
    crowd = [an_acca("open", *picks, bettor=f"P{number}") for number in range(MAX_BETTORS + 3)]
    singles = [settled_bet("Drift", "lost", 1, "kills_over", line=line + 0.5) for line in range(30)]
    text = bets_text(singles, crowd, "m")
    assert f"P{MAX_BETTORS - 1}'s treble (2 to go), 3 more\n💰 **Bramble** gets **30**" in text and "…and 20 more" in text
    longest = bets_text([{**bet, "bettor": "_" * 32, "player_name": "*" * 32, "player_id": str(index)} for index, bet in enumerate(singles[:10])],
                        [{**acca, "bettor": "_" * 32} for acca in crowd], "m")
    assert " more\n💰 " in longest and len(longest) < 1300


def test_a_refunded_pick_shortens_what_the_feed_says_an_acca_paid():
    void = pick(price=300, status="void", match_id="m")
    text = bets_text([], [an_acca("won", pick("1003", status="won", match_id="n"), void, payout=20),
                          an_acca("open", void, pick("1003"), bettor="Drift"),
                          an_acca("void", void, void, bettor="Echo")], "m")
    assert text.split("\n")[1:] == ["🎉 Ash's double won **20** (10 at 2.00)", "↩️ Echo's double refunded 10",
                                    "🎟️ Still on: Drift's double (1 to go)"]


def test_the_feed_leaves_a_waiting_cash_out_alone_unless_the_game_had_started(world, store):
    detail, started, account, won = posted_match(world)
    wrong = "loss" if won else "win"
    for user, asked in (("1001", started - timedelta(minutes=5)), ("1003", started + timedelta(minutes=5))):
        place(store, pick("1004"), pick(market=wrong), user=user, placed_at=iso(started - timedelta(hours=1)))
        store.settle([], [(ids(store, user)[0], "won", "earlier")])
        store.cash_out(user, the_acca(store, user)["id"], 12, 1)
        with sqlite3.connect(store.path) as db:
            db.execute("UPDATE accas SET cash_at = ? WHERE discord_id = ?", (iso(asked), user))
    text = feed(store, detail, started, account)
    assert the_acca(store, "1001")["status"] == "cashing" and the_acca(store, "1003")["status"] == "lost"
    assert "Ash" not in text and "Cinder's double" in text


async def test_an_acca_pings_everyone_picked_but_whoever_placed_it(store):
    client, app, send = pinger(store)
    place(store, pick(price=185), pick(market="mvp", price=400), pick("1003", "kills_over", 190, line=14.5), pick("1001"))
    place(store, pick("1001"), pick("1001", "mvp", 400))  # all on themselves
    await ping_new_bets(client, app)
    await ping_new_bets(client, app)
    send.assert_awaited_once()
    text = send.await_args.args[0]
    assert "🎟️ **Ash** bet 10 on a 4-fold at" in text and "<@1002> to win and to get MVP" in text
    assert "<@1003> to get over 14.5 kills, **Ash** to win" in text and text.count("🎟️") == 1
    assert [user.id for user in send.await_args.kwargs["allowed_mentions"].users] == [1002, 1003]


async def test_a_first_ping_too_long_to_send_is_shortened(store):
    client, app, send = pinger(store)
    store.place_acca("1001", "Ash " * 600, [pick(), pick("1003")], 400, 10)
    store.place_bet("1001", "Ash " * 600, pick(), 5)
    place(store, pick(), pick("1003"), user="1004")
    for _ in range(4):
        await ping_new_bets(client, app)
    first, second, third = (call.args[0] for call in send.await_args_list)
    assert all(1800 < len(text) < 2000 and text.endswith(" Ash…") for text in (first, second)) and "Drift" in third


async def test_pings_too_long_for_one_message_carry_on_in_the_next(store):
    client, app, send = pinger(store)
    markets = ("win", "mvp", "ace", "quad", "clutch", "victim", "positive", "kills_over")
    for _ in range(12):
        place(store, *(pick(market=market, line=14.5) for market in markets), stake=1)
    for _ in range(4):
        await ping_new_bets(client, app)
    messages = [call.args[0] for call in send.await_args_list]
    assert 1 < len(messages) < 4 and sum(text.count("🎟️") for text in messages) == 12
    assert all(len(text) <= 2000 and "on an 8-fold at" in text for text in messages)

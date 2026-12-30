"""Credits, bets and blackjack hands for the gambling page. The credits are play money: they can't be bought or
cashed out.

They live in their own SQLite file, ``DATA_DIR/gambling.sqlite3``, apart from the site store the bot replaces on every
sync. The website writes it, and so does the bot when it settles the bets on a match it posts or announces new ones. Every
change to someone's credits happens in the same transaction as the bet, hand or reward behind it, so credits can't be
spent twice or paid out twice. People are stored by Discord ID, which is never sent to a browser.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from website import blackjack
from website.gambling_odds import acca_odds
from website.premier_state import Conflict, now_iso

GAMBLING_DB_NAME = "gambling.sqlite3"
STARTING_CREDITS = 100
WIN_REWARD = 10  # for each competitive game a member wins
MAX_OPEN_BETS = 25

MIGRATIONS = (
    """
    CREATE TABLE IF NOT EXISTS wallets (
        discord_id TEXT PRIMARY KEY, name TEXT NOT NULL, credits INTEGER NOT NULL CHECK (credits >= 0),
        created_at TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS bets (
        id INTEGER PRIMARY KEY AUTOINCREMENT, discord_id TEXT NOT NULL, player_id TEXT NOT NULL,
        player_name TEXT NOT NULL, market TEXT NOT NULL, line REAL, odds INTEGER NOT NULL,
        stake INTEGER NOT NULL CHECK (stake > 0), placed_at TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'open',
        payout INTEGER NOT NULL DEFAULT 0, match_id TEXT, settled_at TEXT);
    CREATE INDEX IF NOT EXISTS bets_user ON bets (discord_id, id);
    CREATE INDEX IF NOT EXISTS bets_player ON bets (player_id, status);
    CREATE TABLE IF NOT EXISTS hands (
        id INTEGER PRIMARY KEY AUTOINCREMENT, discord_id TEXT NOT NULL, stake INTEGER NOT NULL CHECK (stake > 0),
        doubled INTEGER NOT NULL DEFAULT 0, player TEXT NOT NULL, dealer TEXT NOT NULL, result TEXT,
        payout INTEGER NOT NULL DEFAULT 0, dealt_at TEXT NOT NULL, finished_at TEXT);
    CREATE UNIQUE INDEX IF NOT EXISTS hands_active ON hands (discord_id) WHERE result IS NULL;
    CREATE INDEX IF NOT EXISTS hands_user ON hands (discord_id, id);
    CREATE TABLE IF NOT EXISTS reward_accounts (puuid TEXT PRIMARY KEY, since TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS rewards (
        match_id TEXT NOT NULL, puuid TEXT NOT NULL, discord_id TEXT NOT NULL, credits INTEGER NOT NULL,
        paid_at TEXT NOT NULL, PRIMARY KEY (match_id, puuid));
    CREATE INDEX IF NOT EXISTS rewards_user ON rewards (discord_id);
    CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
    """,
    # announced: the player has been told about the bet. forfeit: credits a lost bet paid to the player it was on.
    """
    ALTER TABLE bets ADD COLUMN announced INTEGER NOT NULL DEFAULT 0;
    ALTER TABLE bets ADD COLUMN forfeit INTEGER NOT NULL DEFAULT 0;
    UPDATE bets SET announced = 1;
    """,
    # One bet on several picks. odds: what it was placed at. match_id: the match that finished it. lost_pick: the pick
    # that lost it. cash_value and cash_at: a cash out waiting to be paid, and when it was asked for.
    # group_odds: the odds of everything the acca has on that player.
    """
    CREATE TABLE IF NOT EXISTS accas (
        id INTEGER PRIMARY KEY AUTOINCREMENT, discord_id TEXT NOT NULL, stake INTEGER NOT NULL CHECK (stake > 0),
        odds INTEGER NOT NULL, placed_at TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'open',
        payout INTEGER NOT NULL DEFAULT 0, match_id TEXT, lost_pick INTEGER, forfeit INTEGER NOT NULL DEFAULT 0,
        cash_value INTEGER, cash_at TEXT, settled_at TEXT, announced INTEGER NOT NULL DEFAULT 0);
    CREATE INDEX IF NOT EXISTS accas_user ON accas (discord_id, id);
    CREATE TABLE IF NOT EXISTS acca_picks (
        id INTEGER PRIMARY KEY AUTOINCREMENT, acca_id INTEGER NOT NULL, player_id TEXT NOT NULL,
        player_name TEXT NOT NULL, market TEXT NOT NULL, line REAL, odds INTEGER NOT NULL, group_odds INTEGER NOT NULL,
        accounts TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'open', match_id TEXT);
    CREATE INDEX IF NOT EXISTS acca_picks_acca ON acca_picks (acca_id);
    CREATE INDEX IF NOT EXISTS acca_picks_player ON acca_picks (player_id, status);
    CREATE INDEX IF NOT EXISTS acca_picks_match ON acca_picks (match_id);
    """,
)
_BET_COLUMNS = ("id", "discord_id", "player_id", "player_name", "market", "line", "odds", "stake", "placed_at",
                "status", "payout", "match_id", "settled_at", "forfeit")
_ACCA_COLUMNS = ("id", "discord_id", "stake", "odds", "placed_at", "status", "payout", "match_id", "lost_pick", "forfeit",
                 "cash_value", "cash_at", "settled_at")
_PICK_COLUMNS = ("id", "acca_id", "player_id", "player_name", "market", "line", "odds", "group_odds", "accounts", "status",
                 "match_id")
_HAND_COLUMNS = ("id", "discord_id", "stake", "doubled", "player", "dealer", "result", "payout")


class NotEnoughCredits(ValueError):
    """The stake is more than the member has."""


def _hand(row: Any) -> dict[str, Any] | None:
    if row is None:
        return None
    hand = dict(zip(_HAND_COLUMNS, row))
    return {**hand, "doubled": bool(hand["doubled"]), "player": json.loads(hand["player"]),
            "dealer": json.loads(hand["dealer"])}


class GamblingStore:
    def __init__(self, path: str | Path):
        self.path = Path(path)

    @contextmanager
    def _db(self) -> Iterator[sqlite3.Connection]:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(self.path, isolation_level=None, timeout=10)
        try:
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("PRAGMA busy_timeout=10000")
            self._migrate(db)
            db.execute("BEGIN IMMEDIATE")
            try:
                yield db
            except BaseException:
                db.execute("ROLLBACK")
                raise
            db.execute("COMMIT")
        finally:
            db.close()

    @staticmethod
    def _migrate(db: sqlite3.Connection) -> None:
        version = db.execute("PRAGMA user_version").fetchone()[0]
        if version >= len(MIGRATIONS):
            return
        db.execute("BEGIN IMMEDIATE")
        try:
            version = db.execute("PRAGMA user_version").fetchone()[0]  # another process may have just migrated
            for number, script in enumerate(MIGRATIONS[version:], start=version + 1):
                for statement in filter(str.strip, script.split(";")):
                    db.execute(statement)
                db.execute(f"PRAGMA user_version = {number}")
        except BaseException:
            db.execute("ROLLBACK")
            raise
        db.execute("COMMIT")

    # ---------- Credits ----------
    @staticmethod
    def _open_wallet(db: sqlite3.Connection, user: str, name: str) -> None:
        db.execute("INSERT INTO wallets (discord_id, name, credits, created_at) VALUES (?, ?, ?, ?) "
                   "ON CONFLICT (discord_id) DO UPDATE SET name = excluded.name",
                   (user, name, STARTING_CREDITS, now_iso()))

    @staticmethod
    def _take(db: sqlite3.Connection, user: str, amount: int) -> None:
        if not db.execute("UPDATE wallets SET credits = credits - ? WHERE discord_id = ? AND credits >= ?",
                          (amount, user, amount)).rowcount:
            raise NotEnoughCredits("You don't have that many credits.")

    @staticmethod
    def _give(db: sqlite3.Connection, user: str, amount: int) -> None:
        db.execute("UPDATE wallets SET credits = credits + ? WHERE discord_id = ?", (amount, user))

    def standings(self) -> dict[str, dict[str, Any]]:
        """Everyone with a wallet, by Discord ID: credits, credits riding on open bets and hands, and their record."""
        with self._db() as db:
            people = {user: {"name": name, "credits": credits, "in_play": 0, "game_wins": 0, "bets": 0,
                             "bets_open": 0, "bets_won": 0, "bets_lost": 0, "hands_won": 0, "hands_lost": 0}
                      for user, name, credits in db.execute("SELECT discord_id, name, credits FROM wallets")}
            for user, status, count, staked in db.execute(
                    "SELECT discord_id, status, COUNT(*), SUM(stake) FROM bets GROUP BY discord_id, status"):
                people[user]["bets"] += count
                if status in ("open", "won", "lost"):
                    people[user][f"bets_{status}"] = count
                if status == "open":
                    people[user]["in_play"] += staked
            # A cashed out acca counts as placed, but as neither won nor lost.
            for user, status, count, staked in db.execute(
                    "SELECT discord_id, status, COUNT(*), SUM(stake) FROM accas GROUP BY discord_id, status"):
                people[user]["bets"] += count
                if status in ("open", "cashing"):
                    people[user]["bets_open"] += count
                    people[user]["in_play"] += staked
                elif status in ("won", "lost"):
                    people[user][f"bets_{status}"] += count
            for user, result, count, staked in db.execute(
                    "SELECT discord_id, result, COUNT(*), SUM(stake) FROM hands GROUP BY discord_id, result"):
                if result is None:
                    people[user]["in_play"] += staked
                elif result != "push":
                    people[user]["hands_lost" if result == "loss" else "hands_won"] += count
            for user, count in db.execute("SELECT discord_id, COUNT(*) FROM rewards GROUP BY discord_id"):
                people[user]["game_wins"] = count
        return people

    # ---------- Bets ----------
    def _stake_bet(self, db: sqlite3.Connection, user: str, name: str, stake: int) -> None:
        self._open_wallet(db, user, name)
        count = db.execute("SELECT (SELECT COUNT(*) FROM bets WHERE discord_id = ? AND status = 'open') + "
                           "(SELECT COUNT(*) FROM accas WHERE discord_id = ? AND status IN ('open', 'cashing'))",
                           (user, user)).fetchone()[0]
        if count >= MAX_OPEN_BETS:
            raise Conflict(f"You already have {MAX_OPEN_BETS} open bets, the most you can have at once.")
        self._take(db, user, stake)

    def place_bet(self, user: str, name: str, bet: dict[str, Any], stake: int, placed_at: str | None = None) -> int:
        """Take the stake and record the bet: ``player_id``, ``player_name``, ``market``, ``line`` and ``odds``."""
        with self._db() as db:
            self._stake_bet(db, user, name, stake)
            cursor = db.execute(
                "INSERT INTO bets (discord_id, player_id, player_name, market, line, odds, stake, placed_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (user, bet["player_id"], bet["player_name"], bet["market"], bet["line"], bet["odds"], stake,
                 placed_at or now_iso()))
            return int(cursor.lastrowid or 0)

    def _bets(self, where: str, args: Iterable[Any]) -> list[dict[str, Any]]:
        with self._db() as db:
            rows = db.execute(f"SELECT {', '.join(_BET_COLUMNS)} FROM bets WHERE {where}", tuple(args)).fetchall()
        return [dict(zip(_BET_COLUMNS, row)) for row in rows]

    def open_bets(self) -> list[dict[str, Any]]:
        return self._bets("status = 'open' ORDER BY id", ())

    def user_bets(self, user: str, settled: int) -> list[dict[str, Any]]:
        """A member's open bets, then their last ``settled`` finished ones, newest first."""
        return (self._bets("discord_id = ? AND status = 'open' ORDER BY id DESC", (user,))
                + self._bets("discord_id = ? AND status != 'open' ORDER BY settled_at DESC, id DESC LIMIT ?",
                             (user, settled)))

    def match_bets(self, match_id: str, players: Iterable[str]) -> list[dict[str, Any]]:
        """Bets settled by this match, and open ones on these players, in the order they were placed."""
        ids = tuple(players)
        return self._bets(f"match_id = ? OR (status = 'open' AND player_id IN ({','.join('?' * len(ids))})) ORDER BY id",
                          (match_id, *ids))

    def unannounced_bets(self, since: str, limit: int) -> list[dict[str, Any]]:
        """Open bets on someone else, placed after ``since``, that the player hasn't been told about, oldest first.
        ``bettor`` is the name of whoever placed it."""
        bets = self._bets("announced = 0 AND status = 'open' AND discord_id != player_id AND placed_at > ? "
                          "ORDER BY id LIMIT ?", (since, limit))
        names = {user: person["name"] for user, person in self.standings().items()} if bets else {}
        return [{**bet, "bettor": names.get(bet["discord_id"], "Someone")} for bet in bets]

    def mark_announced(self, bet_ids: Iterable[int], acca_ids: Iterable[int] = ()) -> None:
        with self._db() as db:
            db.executemany("UPDATE bets SET announced = 1 WHERE id = ?", [(bet_id,) for bet_id in bet_ids])
            db.executemany("UPDATE accas SET announced = 1 WHERE id = ?", [(acca_id,) for acca_id in acca_ids])

    def _settle(self, db: sqlite3.Connection, results: Iterable[tuple[int, str, str | None]]) -> None:
        for bet_id, status, match_id in results:
            row = db.execute("SELECT discord_id, player_id, player_name, stake, odds FROM bets "
                             "WHERE id = ? AND status = 'open'", (bet_id,)).fetchone()
            if row is None:
                continue  # the bot or another request got there first
            user, player, player_name, stake, odds = row
            payout = stake * odds // 100 if status == "won" else stake if status == "void" else 0
            # A lost stake goes to the player it was on, but not back to someone who bet on themselves.
            forfeit = stake if status == "lost" and player != user else 0
            db.execute("UPDATE bets SET status = ?, payout = ?, forfeit = ?, match_id = ?, settled_at = ? WHERE id = ?",
                       (status, payout, forfeit, match_id, now_iso(), bet_id))
            self._give(db, user, payout)
            if forfeit:
                self._give_forfeit(db, player, player_name, forfeit)

    def _give_forfeit(self, db: sqlite3.Connection, player: str, name: str, amount: int) -> None:
        db.execute("INSERT OR IGNORE INTO wallets (discord_id, name, credits, created_at) VALUES (?, ?, ?, ?)",
                   (player, name, STARTING_CREDITS, now_iso()))
        self._give(db, player, amount)

    def settle(self, results: Iterable[tuple[int, str, str | None]],
               picks: Iterable[tuple[int, str, str | None]] = ()) -> None:
        """Finish bets, and picks in accas: (ID, "won", "lost" or "void", match ID). One already finished is left as it
        was."""
        with self._db() as db:
            self._settle(db, results)
            self._settle_picks(db, picks)

    # ---------- Accas ----------
    def place_acca(self, user: str, name: str, picks: Iterable[dict[str, Any]], odds: int, stake: int,
                   placed_at: str | None = None) -> int:
        """Take the stake and record one bet on all the picks: each is a bet as for ``place_bet``, with ``group_odds``
        and ``accounts``, the PUUIDs its player had linked."""
        with self._db() as db:
            self._stake_bet(db, user, name, stake)
            cursor = db.execute("INSERT INTO accas (discord_id, stake, odds, placed_at) VALUES (?, ?, ?, ?)",
                                (user, stake, odds, placed_at or now_iso()))
            acca_id = int(cursor.lastrowid or 0)
            db.executemany(
                "INSERT INTO acca_picks (acca_id, player_id, player_name, market, line, odds, group_odds, accounts) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                [(acca_id, pick["player_id"], pick["player_name"], pick["market"], pick["line"], pick["odds"],
                  pick["group_odds"], " ".join(pick["accounts"])) for pick in picks])
            return acca_id

    @staticmethod
    def _select_accas(db: sqlite3.Connection, where: str, args: Iterable[Any]) -> list[dict[str, Any]]:
        """Accas with their ``picks``, in the order they were picked."""
        accas = [{**dict(zip(_ACCA_COLUMNS, row)), "picks": []} for row in
                 db.execute(f"SELECT {', '.join(_ACCA_COLUMNS)} FROM accas WHERE {where}", tuple(args)).fetchall()]
        by_id = {acca["id"]: acca for acca in accas}
        for row in db.execute(f"SELECT {', '.join(_PICK_COLUMNS)} FROM acca_picks "
                              f"WHERE acca_id IN ({','.join('?' * len(by_id))}) ORDER BY id", tuple(by_id)).fetchall():
            pick = dict(zip(_PICK_COLUMNS, row))
            pick["accounts"] = pick["accounts"].split()
            by_id[pick["acca_id"]]["picks"].append(pick)
        return accas

    def _accas(self, where: str, args: Iterable[Any]) -> list[dict[str, Any]]:
        with self._db() as db:
            return self._select_accas(db, where, args)

    def live_accas(self) -> list[dict[str, Any]]:
        return self._accas("status IN ('open', 'cashing') ORDER BY id", ())

    def user_accas(self, user: str, settled: int) -> list[dict[str, Any]]:
        """A member's live accas, then their last ``settled`` finished ones, newest first."""
        return (self._accas("discord_id = ? AND status IN ('open', 'cashing') ORDER BY id DESC", (user,))
                + self._accas("discord_id = ? AND status NOT IN ('open', 'cashing') "
                              "ORDER BY settled_at DESC, id DESC LIMIT ?", (user, settled)))

    def match_accas(self, match_id: str) -> list[dict[str, Any]]:
        """Accas with a pick this match settled, in the order they were placed."""
        return self._accas("id IN (SELECT acca_id FROM acca_picks WHERE match_id = ?) ORDER BY id", (match_id,))

    def unannounced_accas(self, since: str, limit: int) -> list[dict[str, Any]]:
        """As ``unannounced_bets``, for accas with a pick on someone else."""
        accas = self._accas("announced = 0 AND status = 'open' AND placed_at > ? AND id IN (SELECT acca_id FROM acca_picks "
                            "WHERE player_id != accas.discord_id) ORDER BY id LIMIT ?", (since, limit))
        names = {user: person["name"] for user, person in self.standings().items()} if accas else {}
        return [{**acca, "bettor": names.get(acca["discord_id"], "Someone")} for acca in accas]

    def cash_out(self, user: str, acca_id: int, value: int, settled_picks: int) -> None:
        """Lock in a cash out, to be paid by ``settle_sync``. ``settled_picks`` is how many of the acca's picks were
        settled when ``value`` was worked out, so a result that has just come in isn't missed."""
        with self._db() as db:
            found = self._select_accas(db, "id = ? AND discord_id = ?", (acca_id, user))
            if not found:
                raise LookupError("That bet doesn't exist.")
            if found[0]["status"] != "open" or sum(pick["status"] != "open" for pick in found[0]["picks"]) != settled_picks:
                raise Conflict("That bet has moved on since you last saw it.")
            db.execute("UPDATE accas SET status = 'cashing', cash_value = ?, cash_at = ? WHERE id = ?",
                       (value, now_iso(), acca_id))

    def _settle_picks(self, db: sqlite3.Connection, results: Iterable[tuple[int, str, str | None]]) -> None:
        """Record picks' results, earliest game first, then finish the accas they decide: one lost pick loses it, and
        it's won once every pick has landed or been taken out. A result also calls off a cash out that was waiting."""
        touched: dict[int, None] = {}
        for pick_id, status, match_id in results:
            row = db.execute("SELECT acca_id FROM acca_picks JOIN accas ON accas.id = acca_id WHERE acca_picks.id = ? "
                             "AND acca_picks.status = 'open' AND accas.status IN ('open', 'cashing')", (pick_id,)).fetchone()
            if row is None:
                continue  # the bot or another request got there first
            db.execute("UPDATE acca_picks SET status = ?, match_id = ? WHERE id = ?", (status, match_id, pick_id))
            if status == "lost":
                db.execute("UPDATE accas SET lost_pick = COALESCE(lost_pick, ?) WHERE id = ?", (pick_id, row[0]))
            # The last match with a say in it; for a lost acca, the one that lost it.
            db.execute("UPDATE accas SET status = 'open', cash_value = NULL, cash_at = NULL, match_id = ? "
                       "WHERE id = ? AND (lost_pick IS NULL OR lost_pick = ?)", (match_id, row[0], pick_id))
            touched[row[0]] = None
        for acca_id in touched:
            acca = self._select_accas(db, "id = ?", (acca_id,))[0]
            statuses = {pick["status"] for pick in acca["picks"]}
            payout = forfeit = 0
            if acca["lost_pick"] is not None:
                status = "lost"
                pick = next(pick for pick in acca["picks"] if pick["id"] == acca["lost_pick"])
                # As with a single bet, the stake goes to the player who lost it, unless that's who placed it.
                if pick["player_id"] != acca["discord_id"]:
                    forfeit = acca["stake"]
                    self._give_forfeit(db, pick["player_id"], pick["player_name"], forfeit)
            elif "open" in statuses:
                continue
            elif "won" in statuses:
                status, payout = "won", acca["stake"] * acca_odds(acca["picks"]) // 100
            else:
                status, payout = "void", acca["stake"]
            self._finish_acca(db, acca, status, payout, forfeit)

    def _finish_acca(self, db: sqlite3.Connection, acca: dict[str, Any], status: str, payout: int, forfeit: int = 0) -> None:
        db.execute("UPDATE accas SET status = ?, payout = ?, forfeit = ?, settled_at = ? WHERE id = ?",
                   (status, payout, forfeit, now_iso(), acca["id"]))
        self._give(db, acca["discord_id"], payout)

    def _pay_cash_outs(self, db: sqlite3.Connection, cash_outs: Iterable[tuple[int, str]]) -> None:
        for acca_id, asked in cash_outs:  # one called off and asked for again starts its wait again
            for acca in self._select_accas(db, "id = ? AND status = 'cashing' AND cash_at = ?", (acca_id, asked)):
                self._finish_acca(db, acca, "cashed", acca["cash_value"])

    # ---------- Settling against a site sync ----------
    def settled_sync(self) -> str | None:
        """When the last site sync that bets and rewards were settled against was published."""
        with self._db() as db:
            row = db.execute("SELECT value FROM meta WHERE key = 'settled_sync'").fetchone()
        return str(row[0]) if row else None

    def reward_since(self) -> dict[str, str]:
        """PUUID -> when its wins started to count, for every account seen so far."""
        with self._db() as db:
            return {puuid: since for puuid, since in db.execute("SELECT puuid, since FROM reward_accounts")}

    def add_reward_accounts(self, puuids: Iterable[str], since: str) -> None:
        """Start counting these accounts' wins, so nobody is paid for games from before they were seen."""
        with self._db() as db:
            db.executemany("INSERT OR IGNORE INTO reward_accounts VALUES (?, ?)", [(puuid, since) for puuid in puuids])

    def settle_sync(self, synced_at: str, results: Iterable[tuple[int, str, str | None]],
                    wins: Iterable[tuple[str, str, str, str]], picks: Iterable[tuple[int, str, str | None]] = (),
                    cash_outs: Iterable[tuple[int, str]] = ()) -> None:
        """Finish bets and picks, pay the ``cash_outs`` (acca ID, when it was asked for) that are still waiting, and pay
        for game wins (match ID, PUUID, Discord ID, name), each win once, in one go."""
        with self._db() as db:
            self._settle(db, results)
            self._settle_picks(db, picks)
            self._pay_cash_outs(db, cash_outs)
            for match_id, puuid, user, name in wins:
                if db.execute("INSERT OR IGNORE INTO rewards VALUES (?, ?, ?, ?, ?)",
                              (match_id, puuid, user, WIN_REWARD, now_iso())).rowcount:
                    self._open_wallet(db, user, name)
                    self._give(db, user, WIN_REWARD)
            db.execute("INSERT INTO meta VALUES ('settled_sync', ?) ON CONFLICT (key) DO UPDATE SET value = excluded.value",
                       (synced_at,))

    # ---------- Blackjack ----------
    @staticmethod
    def _select_hand(db: sqlite3.Connection, where: str, args: tuple[Any, ...]) -> dict[str, Any] | None:
        return _hand(db.execute(f"SELECT {', '.join(_HAND_COLUMNS)} FROM hands WHERE {where}", args).fetchone())

    def active_hand(self, user: str) -> dict[str, Any] | None:
        with self._db() as db:
            return self._select_hand(db, "discord_id = ? AND result IS NULL", (user,))

    def _save_hand(self, db: sqlite3.Connection, hand: dict[str, Any], finished: bool) -> dict[str, Any]:
        """Store the cards and, once the hand is over, its result, and pay it out."""
        if finished:
            hand["result"] = blackjack.result(hand["player"], hand["dealer"])
            hand["payout"] = blackjack.payout(hand["result"], hand["stake"])
            self._give(db, hand["discord_id"], hand["payout"])
        db.execute("UPDATE hands SET stake = ?, doubled = ?, player = ?, dealer = ?, result = ?, payout = ?, "
                   "finished_at = ? WHERE id = ?",
                   (hand["stake"], int(hand["doubled"]), json.dumps(hand["player"]), json.dumps(hand["dealer"]),
                    hand["result"], hand["payout"], now_iso() if finished else None, hand["id"]))
        return hand

    def deal(self, user: str, name: str, stake: int) -> dict[str, Any]:
        """Take the stake and deal a hand; a blackjack on either side ends it at once."""
        with self._db() as db:
            self._open_wallet(db, user, name)
            if self._select_hand(db, "discord_id = ? AND result IS NULL", (user,)):
                raise Conflict("You already have a hand in play. Finish it first.")
            self._take(db, user, stake)
            cards: list[str] = []
            for _ in range(4):
                cards.append(blackjack.draw(cards))
            player, dealer = [cards[0], cards[2]], [cards[1], cards[3]]
            cursor = db.execute("INSERT INTO hands (discord_id, stake, player, dealer, dealt_at) VALUES (?, ?, ?, ?, ?)",
                                (user, stake, json.dumps(player), json.dumps(dealer), now_iso()))
            hand = self._select_hand(db, "id = ?", (cursor.lastrowid,))
            assert hand is not None
            return self._save_hand(db, hand, blackjack.is_blackjack(player) or blackjack.is_blackjack(dealer))

    def play(self, user: str, hand_id: int, action: str, cards: int) -> dict[str, Any]:
        """Hit, stand or double. ``cards`` is how many the player saw in their hand, so a double click can't act twice."""
        with self._db() as db:
            hand = self._select_hand(db, "id = ? AND discord_id = ?", (hand_id, user))
            if hand is None:
                raise LookupError("That hand doesn't exist.")
            if hand["result"] is not None or len(hand["player"]) != cards:
                raise Conflict("That hand has moved on since you last saw it.")
            if action == "double":
                if len(hand["player"]) != 2:
                    raise Conflict("You can only double on your first two cards.")
                self._take(db, user, hand["stake"])
                hand.update(stake=2 * hand["stake"], doubled=True)
            if action != "stand":
                hand["player"].append(blackjack.draw([*hand["player"], *hand["dealer"]]))
            points = blackjack.total(hand["player"])
            finished = action != "hit" or points >= 21
            if finished and points <= 21:
                hand["dealer"] = blackjack.play_dealer(hand["player"], hand["dealer"])
            return self._save_hand(db, hand, finished)

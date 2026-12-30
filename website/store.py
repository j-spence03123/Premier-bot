"""The website's data store: one SQLite file the bot writes and the web server only reads.

The bot publishes each sync in a single transaction, so a sync that fails part-way leaves the last good data
exactly as it was. History is kept across syncs, so matches stay on the site after they drop out of the API's
recent window. Accounts and members are rebuilt every sync from the registry, so an unlink takes effect at the
next successful sync, and that account's history is removed with it.

Discord IDs and PUUIDs are stored here, server-side, but never served: the web server shows the random
profile slugs this store assigns instead. A slug is assigned once per Discord member or Riot PUUID and kept,
so profile links survive Riot ID changes and re-links.
"""

from __future__ import annotations

import json
import secrets
import sqlite3
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

SCHEMA_VERSION = "2"
SITE_DB_NAME = "site.sqlite3"  # in DATA_DIR, next to the bot's other state

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS member_slugs (discord_id TEXT PRIMARY KEY, slug TEXT NOT NULL UNIQUE);
CREATE TABLE IF NOT EXISTS account_slugs (slug TEXT PRIMARY KEY, puuid TEXT UNIQUE, riot_key TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS members (
    slug TEXT PRIMARY KEY, display_name TEXT NOT NULL, position INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS accounts (
    slug TEXT PRIMARY KEY, member_slug TEXT NOT NULL, puuid TEXT UNIQUE, riot_key TEXT NOT NULL,
    name TEXT NOT NULL, tag TEXT NOT NULL, region TEXT, slot TEXT NOT NULL, position INTEGER NOT NULL, rank TEXT);
CREATE TABLE IF NOT EXISTS matches (
    match_id TEXT PRIMARY KEY, started_at TEXT NOT NULL, map_id TEXT, map_name TEXT, mode TEXT, region TEXT,
    red INTEGER, blue INTEGER, detail TEXT);
CREATE INDEX IF NOT EXISTS matches_started ON matches (started_at);
CREATE TABLE IF NOT EXISTS match_players (
    match_id TEXT NOT NULL, puuid TEXT NOT NULL, source TEXT NOT NULL, row TEXT NOT NULL,
    PRIMARY KEY (match_id, puuid));
CREATE INDEX IF NOT EXISTS match_players_puuid ON match_players (puuid);
CREATE TABLE IF NOT EXISTS rank_history (
    puuid TEXT NOT NULL, match_id TEXT NOT NULL, date TEXT NOT NULL, tier INTEGER, tier_name TEXT, rr INTEGER,
    elo INTEGER, change INTEGER, PRIMARY KEY (puuid, match_id));
CREATE TABLE IF NOT EXISTS recaps (
    match_id TEXT PRIMARY KEY, headline TEXT NOT NULL, body TEXT NOT NULL, ai INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS history_pages (
    puuid TEXT PRIMARY KEY, matches_page INTEGER, rr_page INTEGER, updated_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS premier_matches (
    match_id TEXT PRIMARY KEY, started_at TEXT NOT NULL, map_name TEXT, kind TEXT, points INTEGER,
    version INTEGER NOT NULL, doc TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS premier_matches_started ON premier_matches (started_at);
CREATE TABLE IF NOT EXISTS premier_stages (
    id TEXT PRIMARY KEY, label TEXT, start_at TEXT NOT NULL, end_at TEXT NOT NULL, points_required INTEGER,
    division INTEGER, division_name TEXT, conference TEXT, updated_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS scout_reports (team_key TEXT PRIMARY KEY, report TEXT NOT NULL, fetched_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS insights (
    key TEXT PRIMARY KEY, facts_hash TEXT NOT NULL, body TEXT NOT NULL, source TEXT NOT NULL, generated_at TEXT NOT NULL);
"""
# Backfill progress before history_pages: an account listed here had the first two pages of each history.
LEGACY_BACKFILLS = "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'backfills'"


class StoreUnavailable(RuntimeError):
    """The site store hasn't been created yet (the bot has never finished a sync) or can't be opened."""


def _dumps(value: Any) -> str:
    return json.dumps(value, separators=(",", ":"))


def _loads(value: str | None) -> Any:
    return json.loads(value) if value else None


class SiteStore:
    """Writes for the bot's sync. The web server reads through :func:`open_reader` instead."""

    def __init__(self, path: str | Path):
        self.path = Path(path)

    def _connect(self) -> sqlite3.Connection:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(self.path, isolation_level=None)  # transactions are explicit below
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("PRAGMA synchronous=NORMAL")
        db.execute("PRAGMA busy_timeout=5000")
        db.executescript(SCHEMA)
        self._migrate(db)
        return db

    @staticmethod
    def _migrate(db: sqlite3.Connection) -> None:
        """Carry the old once-only backfill over to paged progress: those accounts go on from page 3."""
        if not db.execute(LEGACY_BACKFILLS).fetchone():
            return
        db.execute("BEGIN IMMEDIATE")
        try:
            if db.execute(LEGACY_BACKFILLS).fetchone():  # another connection may have just done it
                db.execute("INSERT OR IGNORE INTO history_pages (puuid, matches_page, rr_page, updated_at) "
                           "SELECT puuid, 3, 3, done_at FROM backfills")
                db.execute("DROP TABLE backfills")
        except BaseException:
            db.execute("ROLLBACK")
            raise
        db.execute("COMMIT")

    @contextmanager
    def _transaction(self) -> Iterator[sqlite3.Connection]:
        db = self._connect()
        try:
            db.execute("BEGIN IMMEDIATE")
            try:
                yield db
            except BaseException:
                db.execute("ROLLBACK")
                raise
            db.execute("COMMIT")
        finally:
            db.close()

    # ---------- What the sync needs to know before fetching ----------
    def sync_state(self, detail_version: int = 0) -> dict[str, Any]:
        """What's already stored, so a sync only fetches what's missing.

        ``known``: PUUID -> stored match IDs; ``detailed``: match IDs with a scoreboard; ``missing_detail``: matches
        without one, newest first; ``outdated_detail``: match IDs whose scoreboard predates ``detail_version``;
        ``ranked``: PUUID -> match IDs with an RR entry; ``pages``: PUUID -> the next page of its stored ``matches``
        and ``rr`` history to backfill, None once that history is complete (an account not listed starts at 1).
        """
        db = self._connect()
        try:
            known: dict[str, set[str]] = {}
            for match_id, puuid in db.execute("SELECT match_id, puuid FROM match_players"):
                known.setdefault(puuid, set()).add(match_id)
            detailed = {match_id for (match_id,) in db.execute("SELECT match_id FROM matches WHERE detail IS NOT NULL")}
            missing = [
                {"match_id": match_id, "started_at": started_at, "region": region}
                for match_id, started_at, region in db.execute(
                    "SELECT match_id, started_at, region FROM matches WHERE detail IS NULL ORDER BY started_at DESC")
            ]
            ranked: dict[str, set[str]] = {}
            for puuid, match_id in db.execute("SELECT puuid, match_id FROM rank_history"):
                ranked.setdefault(puuid, set()).add(match_id)
            pages = {puuid: {"matches": matches_page, "rr": rr_page} for puuid, matches_page, rr_page in
                     db.execute("SELECT puuid, matches_page, rr_page FROM history_pages")}
            outdated = [match_id for (match_id,) in db.execute(
                "SELECT match_id FROM matches WHERE detail IS NOT NULL AND detail NOT LIKE ? ORDER BY started_at DESC",
                (f'{{"version":{detail_version},%',))] if detail_version else []
            premier = {match_id: version for match_id, version in
                       db.execute("SELECT match_id, version FROM premier_matches")}
            team = db.execute("SELECT value FROM meta WHERE key = 'premier_team'").fetchone()
            scouts = {key: fetched for key, fetched in db.execute("SELECT team_key, fetched_at FROM scout_reports")}
            return {"known": known, "detailed": detailed, "missing_detail": missing, "outdated_detail": outdated,
                    "ranked": ranked, "pages": pages,
                    "premier": {"matches": premier, "team": _loads(team[0]) if team else None, "scouts": scouts}}
        finally:
            db.close()

    # ---------- Publishing ----------
    def publish(self, snapshot: dict[str, Any]) -> None:
        """Replace the members and accounts and merge in new history, all in one transaction.

        ``snapshot`` keys: ``synced_at``, ``guild_name``, ``members`` (``discord_id``, ``display_name``, in display
        order), ``accounts`` (``discord_id``, ``slot``, ``position``, ``puuid``, ``riot_key``, ``name``, ``tag``,
        ``region``, ``rank`` or None to keep the saved rank, ``pages``: backfill progress as in
        :meth:`sync_state`, or None to keep it), ``matches``, ``rows``
        (``match_id``, ``puuid``, ``row``), ``details`` (match ID -> scoreboard), ``rank_points`` (each with a
        ``puuid``), ``recaps`` (match ID -> the match feed's ``headline``, ``body`` and ``ai``; kept for matches
        that are stored) and ``catalog`` (None keeps the saved one).
        """
        with self._transaction() as db:
            self._publish(db, snapshot)

    def _member_slug(self, db: sqlite3.Connection, discord_id: str) -> str:
        row = db.execute("SELECT slug FROM member_slugs WHERE discord_id = ?", (discord_id,)).fetchone()
        if row:
            return str(row[0])
        slug = self._new_slug(db, "member_slugs")
        db.execute("INSERT INTO member_slugs (discord_id, slug) VALUES (?, ?)", (discord_id, slug))
        return slug

    def _account_slug(self, db: sqlite3.Connection, puuid: str | None, riot_key: str) -> str:
        """The account's slug: by PUUID, else by Riot ID for an older registration saved without one."""
        if puuid:
            row = db.execute("SELECT slug FROM account_slugs WHERE puuid = ?", (puuid,)).fetchone()
            if row:
                db.execute("UPDATE account_slugs SET riot_key = ? WHERE slug = ?", (riot_key, row[0]))
                return str(row[0])
            row = db.execute("SELECT slug FROM account_slugs WHERE puuid IS NULL AND riot_key = ?",
                             (riot_key,)).fetchone()
            if row:  # first seen without a PUUID: keep its link now that the PUUID is known
                db.execute("UPDATE account_slugs SET puuid = ? WHERE slug = ?", (puuid, row[0]))
                return str(row[0])
        else:
            row = db.execute("SELECT slug FROM account_slugs WHERE riot_key = ? ORDER BY puuid IS NOT NULL",
                             (riot_key,)).fetchone()
            if row:
                return str(row[0])
        slug = self._new_slug(db, "account_slugs")
        db.execute("INSERT INTO account_slugs (slug, puuid, riot_key) VALUES (?, ?, ?)", (slug, puuid, riot_key))
        return slug

    @staticmethod
    def _new_slug(db: sqlite3.Connection, table: str) -> str:
        while True:
            slug = secrets.token_hex(5)
            if not db.execute(f"SELECT 1 FROM {table} WHERE slug = ?", (slug,)).fetchone():
                return slug

    def _publish(self, db: sqlite3.Connection, snapshot: dict[str, Any]) -> None:
        old_ranks = {}
        for puuid, riot_key, rank in db.execute("SELECT puuid, riot_key, rank FROM accounts"):
            old_ranks[puuid or f"rid:{riot_key}"] = rank
        db.execute("DELETE FROM members")
        db.execute("DELETE FROM accounts")
        member_slugs = {}
        for position, member in enumerate(snapshot["members"]):
            slug = self._member_slug(db, str(member["discord_id"]))
            member_slugs[str(member["discord_id"])] = slug
            db.execute("INSERT INTO members (slug, display_name, position) VALUES (?, ?, ?)",
                       (slug, member["display_name"], position))
        current_puuids = set()
        for account in snapshot["accounts"]:
            member_slug = member_slugs.get(str(account["discord_id"]))
            puuid = account.get("puuid") or None
            if member_slug is None or (puuid and puuid in current_puuids):
                continue  # not a server member, or the same Riot account linked twice
            slug = self._account_slug(db, puuid, account["riot_key"])
            if db.execute("SELECT 1 FROM accounts WHERE slug = ?", (slug,)).fetchone():
                continue
            rank = _dumps(account["rank"]) if account.get("rank") else old_ranks.get(puuid or f"rid:{account['riot_key']}")
            db.execute(
                "INSERT INTO accounts (slug, member_slug, puuid, riot_key, name, tag, region, slot, position, rank) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (slug, member_slug, puuid, account["riot_key"], account["name"], account["tag"],
                 account.get("region"), account["slot"], account["position"], rank))
            if puuid:
                current_puuids.add(puuid)
                pages = account.get("pages")
                if pages:
                    db.execute(
                        "INSERT INTO history_pages (puuid, matches_page, rr_page, updated_at) VALUES (?, ?, ?, ?) "
                        "ON CONFLICT (puuid) DO UPDATE SET matches_page = excluded.matches_page, "
                        "rr_page = excluded.rr_page, updated_at = excluded.updated_at",
                        (puuid, pages.get("matches"), pages.get("rr"), snapshot["synced_at"]))

        details = snapshot.get("details") or {}
        listed = {match["match_id"] for match in snapshot.get("matches") or []}
        for match_id, detail in details.items():
            if match_id not in listed and detail:  # a stored scoreboard rebuilt in a newer format
                db.execute("UPDATE matches SET detail = ? WHERE match_id = ?", (_dumps(detail), match_id))
        for match in snapshot.get("matches") or []:
            detail = details.get(match["match_id"])
            db.execute(
                "INSERT INTO matches (match_id, started_at, map_id, map_name, mode, region, red, blue, detail) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT (match_id) DO UPDATE SET "
                "map_id = COALESCE(excluded.map_id, map_id), map_name = COALESCE(excluded.map_name, map_name), "
                "mode = COALESCE(excluded.mode, mode), region = COALESCE(excluded.region, region), "
                "red = COALESCE(excluded.red, red), blue = COALESCE(excluded.blue, blue), "
                "detail = COALESCE(excluded.detail, detail)",
                (match["match_id"], match["started_at"], match.get("map_id"), match.get("map_name"), match.get("mode"),
                 match.get("region"), match.get("red"), match.get("blue"), _dumps(detail) if detail else None))
        for item in snapshot.get("rows") or []:
            if item["puuid"] not in current_puuids:
                continue
            row = item["row"]
            db.execute(
                "INSERT INTO match_players (match_id, puuid, source, row) VALUES (?, ?, ?, ?) "
                "ON CONFLICT (match_id, puuid) DO UPDATE SET source = excluded.source, row = excluded.row "
                "WHERE excluded.source = 'detail' OR match_players.source = 'history'",
                (item["match_id"], item["puuid"], row.get("source", "history"), _dumps(row)))
        for match_id, recap in (snapshot.get("recaps") or {}).items():
            db.execute(
                "INSERT INTO recaps (match_id, headline, body, ai) SELECT ?, ?, ?, ? "
                "WHERE EXISTS (SELECT 1 FROM matches WHERE match_id = ?) ON CONFLICT (match_id) DO UPDATE SET "
                "headline = excluded.headline, body = excluded.body, ai = excluded.ai",
                (match_id, recap.get("headline") or "", recap.get("body") or "", int(bool(recap.get("ai"))), match_id))
        for point in snapshot.get("rank_points") or []:
            if point["puuid"] not in current_puuids:
                continue
            db.execute(
                "INSERT INTO rank_history (puuid, match_id, date, tier, tier_name, rr, elo, change) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT (puuid, match_id) DO UPDATE SET "
                "date = excluded.date, tier = COALESCE(excluded.tier, tier), "
                "tier_name = COALESCE(excluded.tier_name, tier_name), rr = COALESCE(excluded.rr, rr), "
                "elo = COALESCE(excluded.elo, elo), change = COALESCE(excluded.change, change)",
                (point["puuid"], point["match_id"], point["date"], point.get("tier"), point.get("tier_name"),
                 point.get("rr"), point.get("elo"), point.get("change")))

        # An unlinked account, or a member who left the server, takes their history with them.
        placeholders = ",".join("?" * len(current_puuids))
        keep = tuple(current_puuids)
        for table in ("match_players", "rank_history", "history_pages"):
            db.execute(f"DELETE FROM {table} WHERE puuid NOT IN ({placeholders})", keep)
        db.execute("DELETE FROM matches WHERE match_id NOT IN (SELECT match_id FROM match_players)")
        db.execute("DELETE FROM recaps WHERE match_id NOT IN (SELECT match_id FROM matches)")

        if snapshot.get("premier") is not None:
            self._publish_premier(db, snapshot["premier"], snapshot["synced_at"])
        if snapshot.get("managers") is not None:
            self._set_meta(db, {"managers": _dumps(sorted(snapshot["managers"]))})

        meta = {"schema": SCHEMA_VERSION, "last_success_at": snapshot["synced_at"],
                "last_attempt_at": snapshot["synced_at"], "last_error": "", "guild_name": snapshot.get("guild_name") or ""}
        if snapshot.get("catalog"):
            meta["catalog"] = _dumps(snapshot["catalog"])
        self._set_meta(db, meta)
        old = db.execute("SELECT value FROM meta WHERE key = 'history_checked'").fetchone()
        checked = {**(_loads(old[0]) if old else {}), **{account["puuid"]: account["history_checked"]
                                                         for account in snapshot["accounts"] if account.get("history_checked")}}
        self._set_meta(db, {"history_checked": _dumps({puuid: checked[puuid] for puuid in current_puuids & checked.keys()})})

    def _publish_premier(self, db: sqlite3.Connection, premier: dict[str, Any], synced_at: str) -> None:
        """Merge the Premier part of a sync. Documents and stages are kept for good; the team, seasons and match
        list replace the saved ones only when this sync managed to fetch them."""
        for doc in premier.get("matches") or []:
            db.execute(
                "INSERT INTO premier_matches (match_id, started_at, map_name, kind, points, version, doc) "
                "VALUES (?, ?, ?, ?, ?, ?, ?) ON CONFLICT (match_id) DO UPDATE SET started_at = excluded.started_at, "
                "map_name = excluded.map_name, kind = excluded.kind, points = COALESCE(excluded.points, points), "
                "version = excluded.version, doc = excluded.doc",
                (doc["match_id"], doc["started_at"], doc["map_name"], doc["kind"], doc.get("points"), doc["version"],
                 _dumps(doc)))
        for match_id, change in (premier.get("points") or {}).items():
            db.execute("UPDATE premier_matches SET points = COALESCE(?, points), kind = COALESCE(?, kind) "
                       "WHERE match_id = ?", (change.get("points"), change.get("kind"), match_id))
        team = premier.get("team")
        meta = {"premier_configured": _dumps(bool(premier.get("configured"))),
                "premier_schedule": _dumps(premier.get("schedule")), "premier_synced_at": synced_at}
        if team:
            meta["premier_team"] = _dumps(team)
        if premier.get("history") is not None:
            meta["premier_history"] = _dumps(premier["history"])
        self._set_meta(db, meta)
        if not team:
            row = db.execute("SELECT value FROM meta WHERE key = 'premier_team'").fetchone()
            team = _loads(row[0]) if row else None
        season = ((premier.get("schedule") or {}).get("season") or {})
        for item in premier.get("seasons") or []:
            current = item["start"] <= synced_at < item["end"]
            db.execute(
                "INSERT INTO premier_stages (id, label, start_at, end_at, points_required, division, division_name, "
                "conference, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT (id) DO UPDATE SET "
                "label = COALESCE(excluded.label, label), start_at = excluded.start_at, end_at = excluded.end_at, "
                "points_required = COALESCE(excluded.points_required, points_required), "
                "division = COALESCE(excluded.division, division), "
                "division_name = COALESCE(excluded.division_name, division_name), "
                "conference = COALESCE(excluded.conference, conference), updated_at = excluded.updated_at",
                (item["id"], (season.get("stage") or None) if current else None, item["start"], item["end"],
                 item.get("points_required"), (team or {}).get("division") if current else None,
                 (team or {}).get("division_name") if current else None,
                 (team or {}).get("conference") if current else None, synced_at))
            conference = (team or {}).get("conference")
            if current and conference:
                windows = [window for window in item.get("windows") or [] if window.get("conference") == conference]
                self._set_meta(db, {"premier_windows": _dumps(windows)})
        for key, report in (premier.get("scouts") or {}).items():
            db.execute("INSERT INTO scout_reports VALUES (?, ?, ?) ON CONFLICT (team_key) DO UPDATE SET "
                       "report = excluded.report, fetched_at = excluded.fetched_at",
                       (key, _dumps(report), report.get("fetched_at") or synced_at))

    def save_insight(self, key: str, facts_hash: str, body: str, source: str, generated_at: str) -> None:
        """An AI insight for ``key``, valid while the facts it was written from hash to ``facts_hash``."""
        with self._transaction() as db:
            db.execute("INSERT INTO insights VALUES (?, ?, ?, ?, ?) ON CONFLICT (key) DO UPDATE SET "
                       "facts_hash = excluded.facts_hash, body = excluded.body, source = excluded.source, "
                       "generated_at = excluded.generated_at", (key, facts_hash, body, source, generated_at))

    def insight_hashes(self) -> dict[str, str]:
        db = self._connect()
        try:
            return {key: value for key, value in db.execute("SELECT key, facts_hash FROM insights")}
        finally:
            db.close()

    @staticmethod
    def _set_meta(db: sqlite3.Connection, values: dict[str, str]) -> None:
        db.executemany("INSERT INTO meta (key, value) VALUES (?, ?) ON CONFLICT (key) DO UPDATE SET value = excluded.value",
                       list(values.items()))

    def record_failure(self, attempted_at: str, error: str) -> None:
        """Note a failed sync for the site's status line; the published data is untouched."""
        with self._transaction() as db:
            self._set_meta(db, {"last_attempt_at": attempted_at, "last_error": error[:300] or "Sync failed"})


# ---------- Reading (web server) ----------
class SiteReader:
    """Read-only queries over one consistent snapshot of the store."""

    def __init__(self, db: sqlite3.Connection):
        self.db = db

    def meta(self) -> dict[str, str]:
        return {key: value for key, value in self.db.execute("SELECT key, value FROM meta")}

    def catalog(self) -> dict[str, Any]:
        row = self.db.execute("SELECT value FROM meta WHERE key = 'catalog'").fetchone()
        return _loads(row[0]) if row else {}

    def member_of(self, discord_id: str) -> str | None:
        """The slug of the member with this Discord ID, while they're on the site with a linked account."""
        row = self.db.execute(
            "SELECT ms.slug FROM member_slugs ms JOIN members m ON m.slug = ms.slug WHERE ms.discord_id = ? "
            "AND EXISTS (SELECT 1 FROM accounts a WHERE a.member_slug = ms.slug)", (discord_id,)).fetchone()
        return str(row[0]) if row else None

    def members(self) -> list[dict[str, Any]]:
        return [{"slug": slug, "display_name": name, "position": position}
                for slug, name, position in self.db.execute(
                    "SELECT slug, display_name, position FROM members ORDER BY position")]

    def accounts(self) -> list[dict[str, Any]]:
        columns = ("slug", "member_slug", "puuid", "riot_key", "name", "tag", "region", "slot", "position", "rank")
        rows = []
        for values in self.db.execute(f"SELECT {', '.join(columns)} FROM accounts ORDER BY member_slug, position"):
            row = dict(zip(columns, values))
            row["rank"] = _loads(row["rank"])
            rows.append(row)
        return rows

    def history_complete(self, puuid: str) -> bool | None:
        """Whether this account's stored match history has been backfilled to the end (None: not known yet)."""
        try:
            row = self.db.execute("SELECT matches_page FROM history_pages WHERE puuid = ?", (puuid,)).fetchone()
        except sqlite3.OperationalError:  # a store the bot hasn't migrated yet
            return None
        return None if row is None else row[0] is None

    def last_played(self) -> dict[str, str]:
        """Each squad PUUID's latest stored match start time."""
        return {puuid: started for puuid, started in self.db.execute(
            "SELECT mp.puuid, MAX(m.started_at) FROM match_players mp JOIN matches m USING (match_id) GROUP BY mp.puuid")}

    def player_rows(self, puuids: Iterable[str], *, since: str | None = None,
                    limit: int | None = None) -> list[dict[str, Any]]:
        """Stored matches for these PUUIDs, newest first, each with the player's row and RR change."""
        keys = tuple(puuids)
        if not keys:
            return []
        sql = (
            "SELECT mp.puuid, m.match_id, m.started_at, m.map_id, m.map_name, m.mode, m.red, m.blue, "
            "m.detail IS NOT NULL, mp.row, rh.change, rh.tier "
            "FROM match_players mp JOIN matches m USING (match_id) "
            "LEFT JOIN rank_history rh ON rh.puuid = mp.puuid AND rh.match_id = mp.match_id "
            f"WHERE mp.puuid IN ({','.join('?' * len(keys))})"
        )
        params: list[Any] = list(keys)
        if since:
            sql += " AND m.started_at >= ?"
            params.append(since)
        sql += " ORDER BY m.started_at DESC, m.match_id"
        if limit:
            sql += " LIMIT ?"
            params.append(limit)
        rows = []
        for puuid, match_id, started, map_id, map_name, mode, red, blue, has_detail, row, rr, tier_after in \
                self.db.execute(sql, params):
            rows.append({"puuid": puuid, "match_id": match_id, "started_at": started, "map_id": map_id,
                         "map_name": map_name, "mode": mode, "red": red, "blue": blue, "has_detail": bool(has_detail),
                         "row": _loads(row), "rr_change": rr, "tier_after": tier_after})
        return rows

    def recent_match_ids(self, limit: int) -> list[str]:
        """The newest matches with at least one current squad account in them."""
        return [match_id for (match_id,) in self.db.execute(
            "SELECT m.match_id FROM matches m WHERE EXISTS (SELECT 1 FROM match_players mp JOIN accounts a "
            "ON a.puuid = mp.puuid WHERE mp.match_id = m.match_id) ORDER BY m.started_at DESC LIMIT ?", (limit,))]

    def match(self, match_id: str) -> dict[str, Any] | None:
        row = self.db.execute(
            "SELECT match_id, started_at, map_id, map_name, mode, region, red, blue, detail FROM matches "
            "WHERE match_id = ?", (match_id,)).fetchone()
        if not row:
            return None
        keys = ("match_id", "started_at", "map_id", "map_name", "mode", "region", "red", "blue", "detail")
        match = dict(zip(keys, row))
        match["detail"] = _loads(match["detail"])
        return match

    def recaps(self, match_ids: Iterable[str]) -> dict[str, dict[str, Any]]:
        """The match feed's recap of each of these matches that has one."""
        keys = tuple(match_ids)
        if not keys:
            return {}
        try:
            rows = self.db.execute(f"SELECT match_id, headline, body, ai FROM recaps WHERE match_id IN "
                                   f"({','.join('?' * len(keys))})", keys).fetchall()
        except sqlite3.OperationalError:  # a store the bot hasn't updated yet
            return {}
        return {match_id: {"headline": headline, "body": body, "ai": bool(ai)} for match_id, headline, body, ai in rows}

    def match_rows(self, match_ids: Iterable[str]) -> list[dict[str, Any]]:
        """Squad rows (with RR change) for these matches, for accounts that are currently linked."""
        keys = tuple(match_ids)
        if not keys:
            return []
        return [{"match_id": match_id, "puuid": puuid, "row": _loads(row), "rr_change": rr}
                for match_id, puuid, row, rr in self.db.execute(
                    "SELECT mp.match_id, mp.puuid, mp.row, rh.change FROM match_players mp "
                    "JOIN accounts a ON a.puuid = mp.puuid "
                    "LEFT JOIN rank_history rh ON rh.puuid = mp.puuid AND rh.match_id = mp.match_id "
                    f"WHERE mp.match_id IN ({','.join('?' * len(keys))})", keys)]

    def rank_history(self, puuids: Iterable[str]) -> list[dict[str, Any]]:
        keys = tuple(puuids)
        if not keys:
            return []
        columns = ("puuid", "match_id", "date", "tier", "tier_name", "rr", "elo", "change")
        return [dict(zip(columns, values)) for values in self.db.execute(
            f"SELECT {', '.join(columns)} FROM rank_history WHERE puuid IN ({','.join('?' * len(keys))}) "
            "ORDER BY date, match_id", keys)]

    # ---------- Premier ----------
    def meta_json(self, key: str) -> Any:
        row = self.db.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
        try:
            return _loads(row[0]) if row else None
        except ValueError:
            return None

    def history_checked(self) -> dict[str, str]:
        """Each squad PUUID's match history is known to be complete up to this time."""
        return self.meta_json("history_checked") or {}

    def premier_docs(self) -> list[dict[str, Any]]:
        """Every stored Premier match document, newest first, with the points from the latest match list."""
        try:
            rows = self.db.execute("SELECT doc, points, kind FROM premier_matches ORDER BY started_at DESC").fetchall()
        except sqlite3.OperationalError:  # a store from before Premier pages
            return []
        docs = []
        for doc, points, kind in rows:
            item = _loads(doc)
            item["points"] = points
            item["kind"] = kind or item.get("kind")
            docs.append(item)
        return docs

    def premier_stages(self) -> list[dict[str, Any]]:
        columns = ("id", "label", "start", "end", "points_required", "division", "division_name", "conference")
        try:
            return [dict(zip(columns, row)) for row in self.db.execute(
                "SELECT id, label, start_at, end_at, points_required, division, division_name, conference "
                "FROM premier_stages ORDER BY start_at")]
        except sqlite3.OperationalError:
            return []

    def scout_reports(self) -> dict[str, dict[str, Any]]:
        try:
            return {key: _loads(report) for key, report in self.db.execute("SELECT team_key, report FROM scout_reports")}
        except sqlite3.OperationalError:
            return {}

    def insights(self) -> dict[str, dict[str, Any]]:
        try:
            return {key: {"hash": hash_, "body": body, "source": source, "generated_at": at}
                    for key, hash_, body, source, at in self.db.execute(
                        "SELECT key, facts_hash, body, source, generated_at FROM insights")}
        except sqlite3.OperationalError:
            return {}

    def member_ids(self) -> dict[str, str]:
        """Member slug -> Discord ID, for the web server's own checks; never sent to a browser."""
        return {slug: discord_id for discord_id, slug in self.db.execute(
            "SELECT ms.discord_id, ms.slug FROM member_slugs ms JOIN members m ON m.slug = ms.slug")}


@contextmanager
def open_reader(path: str | Path) -> Iterator[SiteReader]:
    """A read-only view of the store; raises StoreUnavailable when the bot hasn't created it yet."""
    path = Path(path)
    if not path.exists():
        raise StoreUnavailable("The bot hasn't published any website data yet")
    try:
        db = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True, isolation_level=None)
    except sqlite3.Error as exc:
        raise StoreUnavailable(f"Could not open the website data: {exc}") from exc
    try:
        db.execute("PRAGMA busy_timeout=5000")
        db.execute("BEGIN")  # every query in this block sees the same published sync
        yield SiteReader(db)
    except sqlite3.OperationalError as exc:
        raise StoreUnavailable(f"Could not read the website data: {exc}") from exc
    finally:
        try:
            db.execute("ROLLBACK")
        except sqlite3.Error:
            pass
        db.close()

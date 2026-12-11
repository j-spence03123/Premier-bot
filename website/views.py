"""JSON for the website's pages, built from one read of the site store.

Nothing here leaves the server with a PUUID or a Discord ID in it: squad players are referred to by their
member and account slugs, and everyone else only by the Riot ID the match itself shows.
"""

from __future__ import annotations

from bisect import bisect_right
from collections import Counter
from collections.abc import Sequence
from datetime import datetime
from typing import Any

from website.store import SiteReader

RANK_GROUPS = ("Iron", "Bronze", "Silver", "Gold", "Platinum", "Diamond", "Ascendant", "Immortal", "Radiant")
OVERVIEW_MATCHES = 20
FORM_SAMPLE = 10
HISTORY_LIMIT = 5000  # a safety cap: the whole backfilled history fits well within it
RANK_CHANGES = 3
TOP_PERFORMER_MIN_GAMES = 3
RECENT_RESULTS = 5


class NotFound(LookupError):
    """The page asked for doesn't exist, or isn't part of the squad's data."""


def tier_name(tier: Any) -> str | None:
    if type(tier) is not int:
        return None
    if tier < 3:
        return "Unrated"
    if tier >= 27:
        return "Radiant"
    group = (tier - 3) // 3
    return f"{RANK_GROUPS[group]} {(tier - 3) % 3 + 1}" if group < len(RANK_GROUPS) else None


def _ratio(top: float, bottom: float) -> float | None:
    return round(top / bottom, 2) if bottom else None


def _mean(values: Sequence[float]) -> float | None:
    return round(sum(values) / len(values)) if values else None


def _when(iso: Any) -> datetime | None:
    try:
        return datetime.fromisoformat(str(iso).replace("Z", "+00:00"))
    except ValueError:
        return None


def _rank_order(player: dict[str, Any]) -> tuple[int, int, str]:
    """Highest rank first, by each member's main account: tier, then RR; unranked last, then by name."""
    main = next((account for account in player["accounts"] if account["slot"] == "main"), player["accounts"][0])
    tier = ((main["rank"] or {}).get("tier") or {}).get("id")
    rr = (main["rank"] or {}).get("rr")
    if not isinstance(tier, int) or tier < 3:
        tier, rr = 0, 0
    return (-tier, -(rr if isinstance(rr, int) else 0), player["display_name"].casefold())


def _result(won: Any) -> str | None:
    return "win" if won is True else "loss" if won is False else None


class SiteView:
    """Page builders over one consistent snapshot of the store."""

    def __init__(self, reader: SiteReader):
        self.reader = reader
        self.catalog = reader.catalog() or {}
        self.members = {member["slug"]: member for member in reader.members()}
        self.accounts = [account for account in reader.accounts() if account["member_slug"] in self.members]
        self.by_puuid = {account["puuid"]: account for account in self.accounts if account["puuid"]}
        self.acts: list[dict[str, Any]] = []
        self._act_spans: list[tuple[datetime, datetime]] = []
        for act in self.catalog.get("acts") or []:
            start, end = _when(act.get("start")), _when(act.get("end"))
            if start and end:
                self.acts.append(act)
                self._act_spans.append((start, end))

    # ---------- Small pieces ----------
    def tier(self, tier: Any, name: str | None = None) -> dict[str, Any] | None:
        if type(tier) is not int:
            return None
        # Ranked tiers and Unrated (0) have icons; 1 and 2 are unused numbers.
        icon = (self.catalog.get("tiers") or {}).get(str(tier)) if tier >= 3 or tier == 0 else None
        return {"id": tier, "name": tier_name(tier) or name, "icon": icon}

    def act_tier(self, tier: Any, name: Any) -> dict[str, Any] | None:
        """A tier from an act's summary. Acts before Ascendant numbered the ranks differently (Immortal 1 was 21),
        so where the name disagrees with the number, the tier with that name today is used."""
        if type(tier) is int and isinstance(name, str) and tier_name(tier) != name:
            tier = next((number for number in range(3, 28) if tier_name(number) == name), tier)
        return self.tier(tier, name)

    def act_peaks(self, rank: dict[str, Any] | None, points: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Each act the account played, newest first, with its peak: the higher of the best rank a game was won at
        (from the account's act summaries) and the best rank held after a game in the stored RR history."""
        calendar = {str(act["id"]): position for position, act in enumerate(self.acts)}
        names = {str(act["id"]): act["name"] for act in self.acts}
        found: dict[str, dict[str, Any]] = {}
        for position, item in enumerate((rank or {}).get("acts") or []):
            key = item.get("id") or item.get("short")
            if not key or not (item.get("games") or item.get("win_tier") or (item.get("end_tier") or 0) >= 3):
                continue
            won = self.act_tier(item.get("win_tier"), item.get("win_tier_name"))
            final = self.act_tier(item.get("end_tier"), item.get("end_tier_name"))
            found[key] = {
                "id": key, "name": names.get(key), "short": item.get("short"), "games": item.get("games"),
                "wins": item.get("wins"), "final": {**final, "rr": item.get("end_rr")} if final and final["id"] >= 3 else None,
                "peak": {**won, "rr": None, "date": None} if won and won["id"] >= 3 else None, "order": position,
            }
        for point in points:
            act = self.act_of(point["date"])
            if not act or type(point["tier"]) is not int or point["tier"] < 3:
                continue
            entry = found.setdefault(act, {"id": act, "name": names.get(act), "short": None, "games": None,
                                           "wins": None, "final": None, "peak": None, "order": -1})
            peak = entry["peak"]
            held = (point["tier"], point["rr"] if type(point["rr"]) is int else -1)
            if peak is None or held > (peak["id"], peak["rr"] if type(peak["rr"]) is int else -1):
                tier = self.tier(point["tier"], point["tier_name"]) or {}
                entry["peak"] = {**tier, "rr": point["rr"], "date": point["date"]}
        # Acts in the calendar by their dates; any older ones it doesn't know after them, in HenrikDev's order.
        ordered = sorted(found.values(), key=lambda entry: (calendar.get(entry["id"], -1), entry["order"]), reverse=True)
        return [{key: value for key, value in entry.items() if key != "order"} for entry in ordered if entry["peak"]]

    def agent(self, agent_id: Any, name: Any) -> dict[str, Any] | None:
        known = (self.catalog.get("agents") or {}).get(str(agent_id or "").lower()) or {}
        label = name or known.get("name")
        icon = known.get("icon") or (f"https://media.valorant-api.com/agents/{agent_id}/displayicon.png"
                                     if agent_id else None)
        return {"name": label, "icon": icon} if label or icon else None

    def map(self, map_id: Any, name: Any) -> dict[str, Any]:
        art = (self.catalog.get("maps") or {}).get(str(map_id or "").lower()) or {}
        return {"name": name or art.get("name") or "Unknown map", "splash": art.get("splash"), "list": art.get("list")}

    def player_ref(self, account: dict[str, Any]) -> dict[str, Any]:
        member = self.members[account["member_slug"]]
        return {"member": account["member_slug"], "account": account["slug"], "display_name": member["display_name"],
                "riot_id": f"{account['name']}#{account['tag']}", "slot": account["slot"]}

    def rank(self, rank: dict[str, Any] | None) -> dict[str, Any] | None:
        if not rank:
            return None
        peak = self.tier(rank.get("peak_tier"), rank.get("peak_tier_name"))
        return {
            "tier": self.tier(rank.get("tier"), rank.get("tier_name")), "rr": rank.get("rr"), "elo": rank.get("elo"),
            "last_change": rank.get("last_change"), "games_needed": rank.get("games_needed"),
            "peak": {**peak, "rr": rank.get("peak_rr"), "season": rank.get("peak_season")} if peak else None,
            "updated_at": rank.get("updated_at"),
        }

    def squad_line(self, item: dict[str, Any]) -> dict[str, Any]:
        """One squad player's line in a match, for feeds and match pages."""
        row = item["row"]
        return {
            "player": self.player_ref(self.by_puuid[item["puuid"]]), "agent": self.agent(row.get("agent_id"), row.get("agent")),
            "k": row.get("k"), "d": row.get("d"), "a": row.get("a"), "acs": row.get("acs"), "adr": row.get("adr"),
            "hs": row.get("hs"), "result": _result(row.get("won")), "team": row.get("team"),
            "rr_change": item.get("rr_change"), "fb": None, "fd": None, "tags": [], "lobby": None,
        }

    @staticmethod
    def _squad_side(lines: list[dict[str, Any]]) -> str | None:
        """The team most of the squad played on (the winners on a tie), which the match is told from."""
        teams = Counter(line["team"] for line in lines if line["team"])
        if not teams:
            return None
        return max(teams, key=lambda team: (teams[team], any(
            line["team"] == team and line["result"] == "win" for line in lines)))

    @staticmethod
    def _lobby(detail: dict[str, Any] | None) -> dict[str, dict[str, Any]]:
        """Each scoreboard player by PUUID, with their ACS place in the whole lobby (1 = highest)."""
        players = [player for team in (detail or {}).get("teams") or [] for player in team.get("players") or []]
        scores = [player.get("acs") or 0 for player in players]
        return {player["puuid"]: {**player, "lobby": 1 + sum(score > (player.get("acs") or 0) for score in scores)}
                for player in players if player.get("puuid")}

    @staticmethod
    def _rounds(detail: dict[str, Any] | None, side: str | None) -> list[dict[str, Any]]:
        return [{"n": item["n"], "winner": item["winner"], "squad_won": item["winner"] == side if side else None,
                 "end": item.get("end")} for item in (detail or {}).get("rounds") or []]

    def match_summary(self, match: dict[str, Any], lines: list[dict[str, Any]],
                      puuids: Sequence[str] = (), recap: dict[str, Any] | None = None) -> dict[str, Any]:
        """A match as the feed shows it. ``puuids`` (one per line) let the lines pick up scoreboard-only stats."""
        detail = match.get("detail") if isinstance(match.get("detail"), dict) else None
        lobby = self._lobby(detail)
        for line, puuid in zip(lines, puuids):
            player = lobby.get(puuid)
            if player:
                line.update(fb=player.get("fb"), fd=player.get("fd"), tags=player.get("tags") or [],
                            lobby=player["lobby"])
        side = self._squad_side(lines)
        ours = [line for line in lines if line["team"] == side] or lines
        lead = ours[0] if ours else {}
        us = match.get("red") if side == "Red" else match.get("blue") if side == "Blue" else None
        them = match.get("blue") if side == "Red" else match.get("red") if side == "Blue" else None
        return {
            "id": match["match_id"], "started_at": match["started_at"], "map": self.map(match.get("map_id"), match.get("map_name")),
            "mode": match.get("mode"), "has_detail": bool(match.get("has_detail", match.get("detail"))),
            "result": lead.get("result"),
            "score": {"us": us, "them": them} if type(us) is int and type(them) is int else None,
            "squad": sorted(lines, key=lambda line: (line["team"] != side, -(line["acs"] or 0))),
            "split": len({line["team"] for line in lines if line["team"]}) > 1,
            "duration_ms": detail.get("duration_ms") if detail else None, "rounds": self._rounds(detail, side),
            "top_acs": max((player.get("acs") or 0 for player in lobby.values()), default=None) or None,
            "recap": {"headline": recap["headline"], "body": recap["body"]} if recap else None,
        }

    def act_of(self, iso: Any) -> str | None:
        """The ID of the act a moment fell in, or None when the act calendar doesn't cover it."""
        moment = _when(iso)
        if moment is None:
            return None
        index = bisect_right([start for start, _ in self._act_spans], moment) - 1
        if index < 0 or moment >= self._act_spans[index][1]:
            return None
        return str(self.acts[index]["id"])

    # ---------- Pages ----------
    def status(self) -> dict[str, Any]:
        meta = self.reader.meta()
        return {
            "guild": meta.get("guild_name") or None,
            "last_success_at": meta.get("last_success_at") or None,
            "last_attempt_at": meta.get("last_attempt_at") or None,
            "last_sync_failed": bool(meta.get("last_error")),
        }

    def overview(self) -> dict[str, Any]:
        match_ids = self.reader.recent_match_ids(OVERVIEW_MATCHES)
        lines: dict[str, list[dict[str, Any]]] = {}
        puuids: dict[str, list[str]] = {}
        for item in self.reader.match_rows(match_ids):
            if item["puuid"] in self.by_puuid:
                lines.setdefault(item["match_id"], []).append(self.squad_line(item))
                puuids.setdefault(item["match_id"], []).append(item["puuid"])
        matches = []
        recaps = self.reader.recaps(match_ids)
        for match_id in match_ids:
            match = self.reader.match(match_id)
            if match and lines.get(match_id):
                matches.append(self.match_summary(match, lines[match_id], puuids[match_id], recaps.get(match_id)))
        return {"matches": matches, "form": self.squad_form(matches), "rank_changes": self.rank_changes()}

    def squad_form(self, matches: list[dict[str, Any]]) -> dict[str, Any] | None:
        """W-L, streak, average ACS and top performer over the matches shown, with their date range."""
        if not matches:
            return None
        results = [match["result"] for match in matches]
        streak_kind, streak = results[0], 0
        for result in results:
            if result != streak_kind or result is None:
                break
            streak += 1
        acs_by_player: dict[str, list[int]] = {}
        agents: dict[str, Counter[str]] = {}
        icons: dict[str, dict[str, Any]] = {}
        refs = {}
        kills = deaths = 0
        adr: list[int] = []
        for match in matches:
            for line in match["squad"]:
                kills += line["k"] or 0
                deaths += line["d"] or 0
                if line["adr"] is not None:
                    adr.append(line["adr"])
                if line["acs"] is not None:
                    acs_by_player.setdefault(line["player"]["account"], []).append(line["acs"])
                    refs[line["player"]["account"]] = line["player"]
                if line["agent"] and line["agent"]["name"]:
                    agents.setdefault(line["player"]["account"], Counter())[line["agent"]["name"]] += 1
                    icons[line["agent"]["name"]] = line["agent"]
        qualified = {key: values for key, values in acs_by_player.items() if len(values) >= TOP_PERFORMER_MIN_GAMES}
        top = max(qualified, key=lambda key: sum(qualified[key]) / len(qualified[key])) if qualified else None
        return {
            "sample": len(matches), "from": matches[-1]["started_at"], "to": matches[0]["started_at"],
            "wins": results.count("win"), "losses": results.count("loss"),
            "other": len(results) - results.count("win") - results.count("loss"),
            "streak": {"result": streak_kind, "count": streak} if streak_kind else None,
            "results": results,
            "kd": _ratio(kills, deaths), "avg_adr": _mean(adr),
            "avg_acs": _mean([value for values in acs_by_player.values() for value in values]),
            "top": {"player": refs[top], "acs": _mean(qualified[top]), "games": len(qualified[top]),
                    "agent": icons[agents[top].most_common(1)[0][0]] if agents.get(top) else None} if top else None,
        }

    def tier_moves(self, points: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Each point in one account's RR history (oldest first) where the tier changed."""
        moves = []
        previous = None
        for point in points:
            if type(point["tier"]) is int and previous is not None and point["tier"] != previous["tier"] \
                    and point["tier"] >= 3:
                moves.append({
                    "date": point["date"], "match_id": point["match_id"],
                    "from": self.tier(previous["tier"], previous["tier_name"]),
                    "to": self.tier(point["tier"], point["tier_name"]),
                    "direction": "up" if point["tier"] > previous["tier"] else "down",
                })
            if type(point["tier"]) is int:
                previous = point
        return moves

    def rank_changes(self) -> list[dict[str, Any]]:
        """The latest tier change of each member's main account in the stored RR history, newest first, with the
        match each came from: one per member, and no smurfs."""
        mains = {puuid: account for puuid, account in self.by_puuid.items() if account["slot"] == "main"}
        by_player: dict[str, list[dict[str, Any]]] = {}
        for point in self.reader.rank_history(mains):
            by_player.setdefault(point["puuid"], []).append(point)
        latest: dict[str, dict[str, Any]] = {}
        for puuid, points in by_player.items():
            account = mains[puuid]
            for move in self.tier_moves(points):
                if (move["date"] or "") > (latest.get(account["member_slug"], {}).get("date") or ""):
                    latest[account["member_slug"]] = {"player": self.player_ref(account), **move}
        changes = sorted(latest.values(), key=lambda change: change["date"], reverse=True)[:RANK_CHANGES]
        for change in changes:
            match = self.reader.match(change["match_id"])
            row = next((item for item in self.reader.match_rows([change["match_id"]])
                        if self.by_puuid.get(item["puuid"], {}).get("slug") == change["player"]["account"]), None)
            change["match"] = {
                "map": match["map_name"] or "Unknown map", "result": _result(row["row"].get("won")),
                "score": {"us": row["row"].get("rounds_won"), "them": row["row"].get("rounds_lost")}
                if type(row["row"].get("rounds_won")) is int and type(row["row"].get("rounds_lost")) is int else None,
            } if match and row else None
        return changes

    def players(self) -> list[dict[str, Any]]:
        last_played = self.reader.last_played()
        grouped: dict[str, list[dict[str, Any]]] = {}
        for account in self.accounts:
            rows = self.reader.player_rows([account["puuid"]], limit=RECENT_RESULTS) if account["puuid"] else []
            summary = self.account_summary(account, last_played)
            summary["recent"] = [_result(item["row"].get("won")) for item in rows]
            grouped.setdefault(account["member_slug"], []).append(summary)
        players = [{"member": slug, "display_name": member["display_name"], "accounts": grouped[slug]}
                   for slug, member in self.members.items() if slug in grouped]
        return sorted(players, key=_rank_order)

    def account_summary(self, account: dict[str, Any], last_played: dict[str, str]) -> dict[str, Any]:
        return {"account": account["slug"], "slot": account["slot"], "riot_id": f"{account['name']}#{account['tag']}",
                "region": account.get("region"), "rank": self.rank(account["rank"]),
                "last_played": last_played.get(account["puuid"]) if account["puuid"] else None}

    def profile(self, member_slug: str, account_slug: str | None = None) -> dict[str, Any]:
        member = self.members.get(member_slug)
        accounts = [account for account in self.accounts if account["member_slug"] == member_slug]
        if not member or not accounts:
            raise NotFound("No such squad member")
        account = next((item for item in accounts if item["slug"] == account_slug), None) if account_slug else accounts[0]
        if account is None:
            raise NotFound("That account isn't linked to this member")
        last_played = self.reader.last_played()
        rows = self.reader.player_rows([account["puuid"]], limit=HISTORY_LIMIT) if account["puuid"] else []
        history = []
        for item in rows:
            row = item["row"]
            history.append({
                "id": item["match_id"], "started_at": item["started_at"],
                "map": self.map(item["map_id"], item["map_name"]), "mode": item["mode"],
                "agent": self.agent(row.get("agent_id"), row.get("agent")), "result": _result(row.get("won")),
                "score": {"us": row.get("rounds_won"), "them": row.get("rounds_lost")}
                if type(row.get("rounds_won")) is int and type(row.get("rounds_lost")) is int else None,
                "k": row.get("k"), "d": row.get("d"), "a": row.get("a"), "acs": row.get("acs"), "adr": row.get("adr"),
                "hs": row.get("hs"), "rr_change": item["rr_change"], "tier": self.tier(item["tier_after"] or row.get("tier")),
                "has_detail": item["has_detail"],
            })
        points = self.reader.rank_history([account["puuid"]]) if account["puuid"] else []
        moves = {move["match_id"]: move for move in self.tier_moves(points)}
        for match in history:
            move = moves.get(match["id"])
            match["rank_move"] = {"direction": move["direction"], "to": move["to"]} if move else None
            match["act"] = self.act_of(match["started_at"])
        games = Counter(match["act"] for match in history if match["act"])
        latest = self.acts[-1]["id"] if self.acts else None
        acts = [{"id": act["id"], "name": act["name"], "episode": act.get("episode"), "act": act.get("act"),
                 "start": act["start"], "end": act["end"], "games": games[act["id"]], "current": act["id"] == latest}
                for act in reversed(self.acts)]
        return {
            "member": {"slug": member_slug, "display_name": member["display_name"]},
            "accounts": [self.account_summary(item, last_played) for item in accounts],
            "selected": account["slug"],
            "rank": self.rank(account["rank"]),
            "form": self.player_form(history[:FORM_SAMPLE]),
            "totals": {"matches": len(history), "from": history[-1]["started_at"] if history else None,
                       "to": history[0]["started_at"] if history else None, "limit": HISTORY_LIMIT,
                       "complete": self.reader.history_complete(account["puuid"]) if account["puuid"] else None},
            "acts": acts,
            "act_peaks": self.act_peaks(account["rank"], points),
            "rank_history": [{"date": point["date"], "match_id": point["match_id"],
                              "tier": self.tier(point["tier"], point["tier_name"]), "rr": point["rr"],
                              "elo": point["elo"], "change": point["change"], "act": self.act_of(point["date"])}
                             for point in points],
            "matches": history,
        }

    @staticmethod
    def player_form(matches: list[dict[str, Any]]) -> dict[str, Any] | None:
        if not matches:
            return None
        kills = sum(match["k"] or 0 for match in matches)
        deaths = sum(match["d"] or 0 for match in matches)
        rr = [match["rr_change"] for match in matches if type(match["rr_change"]) is int]
        return {
            "sample": len(matches), "from": matches[-1]["started_at"], "to": matches[0]["started_at"],
            "results": [match["result"] for match in matches],
            "wins": sum(match["result"] == "win" for match in matches),
            "losses": sum(match["result"] == "loss" for match in matches),
            "kd": _ratio(kills, deaths), "kills": kills, "deaths": deaths,
            "assists": sum(match["a"] or 0 for match in matches),
            "acs": _mean([match["acs"] for match in matches if match["acs"] is not None]),
            "adr": _mean([match["adr"] for match in matches if match["adr"] is not None]),
            "hs": _mean([match["hs"] for match in matches if match["hs"] is not None]),
            "rr_net": sum(rr) if rr else None, "rr_games": len(rr),
        }

    def match(self, match_id: str) -> dict[str, Any]:
        match = self.reader.match(match_id)
        items = [item for item in self.reader.match_rows([match_id]) if item["puuid"] in self.by_puuid]
        if not match or not items:
            raise NotFound("No such squad match")
        lines = [self.squad_line(item) for item in items]
        summary = self.match_summary(match, lines, [item["puuid"] for item in items],
                                     self.reader.recaps([match_id]).get(match_id))
        side = self._squad_side(lines)
        squad_by_puuid = {item["puuid"]: line for item, line in zip(items, lines)}
        detail = match.get("detail")
        lobby = self._lobby(detail)
        teams = []
        if detail:
            for team in sorted(detail.get("teams") or [], key=lambda team: team["team"] != side):
                players = []
                for player in team["players"]:
                    squad = squad_by_puuid.get(player.get("puuid"))
                    players.append({
                        "name": player["name"], "tag": player["tag"], "agent": self.agent(player.get("agent_id"), player.get("agent")),
                        "tier": self.tier(player.get("tier"), player.get("tier_name")),
                        **{key: player.get(key) for key in ("k", "d", "a", "acs", "adr", "hs", "fb", "fd", "prs", "ps")},
                        "periods": player.get("periods") or {},
                        "tags": player.get("tags") or [], "lobby": lobby.get(player.get("puuid"), {}).get("lobby"),
                        "squad": squad["player"] if squad else None, "rr_change": squad["rr_change"] if squad else None,
                    })
                teams.append({"team": team["team"], "won": team.get("won"), "rounds_won": team.get("rounds_won"),
                              "rounds_lost": team.get("rounds_lost"), "squad_side": team["team"] == side,
                              "players": players})
        periods = [period for period in (detail or {}).get("periods") or [] if period in ("first", "second", "overtime")]
        return {**summary, "region": match.get("region"), "teams": teams, "periods": periods if teams else []}


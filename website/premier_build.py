"""Turn HenrikDev's Premier responses into the website's Premier documents. Pure functions: no I/O, no API calls.

Premier matches are stored as one document each, built from the v4 match detail the bot already caches. A document
keeps both teams' players (with PUUIDs: the site store is server-side, and the web server swaps squad PUUIDs for
profile slugs) and every round with the side the squad played, so the website can split anything by attack and
defence without the raw detail.

Sides: in VALORANT the team that plants the spike is attacking. The first half's attackers are read from the
round's plants; with no plant in the first half the API's convention applies (Red attacks first). Sides swap
after round 12, and every round in overtime.
"""

from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any

from utils.formatting import parse_time
from utils.rounds import round_ends

PREMIER_DOC_VERSION = 1
DIVISION_GROUPS = ("Open", "Intermediate", "Advanced", "Elite")
# A traded death: the killer died to the victim's team within this long.
TRADE_MS = 5000
ICON_HOSTS = ("https://cdn.henrikdev.xyz/", "https://media.valorant-api.com/")
_HEX = re.compile(r"^#?[0-9a-fA-F]{6}$")


def _dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _int(value: Any) -> int | None:
    return value if type(value) is int else None


def _iso(moment: datetime | None) -> str | None:
    return moment.astimezone(timezone.utc).isoformat().replace("+00:00", "Z") if moment else None


def _team_id(value: Any) -> str:
    text = str(value or "").strip().casefold()
    return text.capitalize() if text in ("red", "blue") else ""


def _puuid(value: Any) -> str:
    return str(value or "").strip().lower()


def division_name(division: Any) -> str | None:
    """Riot's division number as its name: 1-5 Open, 6-10 Intermediate, 11-15 Advanced, 16-20 Elite, then
    Contender and Invite."""
    number = _int(division)
    if number is None or number < 1:
        return None
    if number <= 20:
        return f"{DIVISION_GROUPS[(number - 1) // 5]} {(number - 1) % 5 + 1}"
    return "Contender" if number == 21 else "Invite"


def conference_label(conference: Any) -> str | None:
    """"EU_CENTRAL_EAST" -> "EU Central East"; "EU_DACH_SUPER" -> "EU DACH Super"."""
    text = str(conference or "").strip()
    if not text:
        return None
    words = []
    for word in text.split("_"):
        words.append(word if len(word) <= 4 and word.isupper() and word not in ("WEST", "EAST", "NORTH", "SOUTH")
                     else word.capitalize())
    return " ".join(words)


def _icon(customization: Any) -> dict[str, Any] | None:
    """A team's emblem: an image URL from a host the site allows, and its colours for the fallback badge."""
    if not isinstance(customization, dict):
        return None
    image = customization.get("image")
    url = image if isinstance(image, str) and image.startswith(ICON_HOSTS) else None
    colours = [value if value.startswith("#") else f"#{value}" for value in
               (customization.get(key) for key in ("primary", "secondary", "tertiary"))
               if isinstance(value, str) and _HEX.match(value)]
    if not url and not colours:
        return None
    return {"url": url, "colours": colours}


def parse_team(data: Any) -> dict[str, Any] | None:
    """The configured Premier team from /v1/premier/{team} or /v2/premier/teams/..., or None when unusable."""
    if not isinstance(data, dict) or not (data.get("name") or data.get("id")):
        return None
    season = _dict(data.get("current_season"))  # v2 nests this season's placement and record here
    placement = _dict(data.get("placement")) or _dict(season.get("placement"))
    stats = _dict(data.get("stats")) or _dict(season.get("stats"))
    members = []
    for member in data.get("member") or data.get("members") or []:
        if isinstance(member, dict) and (member.get("puuid") or member.get("name")):
            members.append({"puuid": _puuid(member.get("puuid")) or None, "name": member.get("name") or None,
                            "tag": member.get("tag") or None})
    division = _int(placement.get("division")) or _int(data.get("division"))
    conference = placement.get("conference") or data.get("conference")
    return {
        "id": str(data.get("id") or "") or None, "name": str(data.get("name") or ""), "tag": str(data.get("tag") or ""),
        "division": division, "division_name": division_name(division), "conference": conference or None,
        "region": conference_label(conference), "points": _int(placement.get("points")),
        "place": _int(placement.get("place")),
        "wins": _int(stats.get("wins")) if stats else _int(data.get("wins")),
        "losses": _int(stats.get("losses")) if stats else _int(data.get("losses")),
        "icon": _icon(data.get("customization")), "members": members,
        "enrolled": bool(data.get("enrolled", season.get("enrolled", True))),
    }


def parse_history(data: Any) -> list[dict[str, Any]]:
    """League and playoff matches from /v1/premier/{team}/history, newest first, with the points each was worth."""
    groups: list[tuple[str, Any]] = []
    if isinstance(data, dict):
        groups = [("league", data.get("league_matches")), ("tournament", data.get("tournament_matches"))]
    elif isinstance(data, list):
        groups = [("league", data)]
    found: dict[str, dict[str, Any]] = {}
    for kind, items in groups:
        for item in items if isinstance(items, list) else []:
            if not isinstance(item, dict):
                continue
            match_id = str(item.get("id") or item.get("match_id") or "").lower()
            started = parse_time(item.get("started_at"))
            if not match_id or not started:
                continue
            before, after = _int(item.get("points_before")), _int(item.get("points_after"))
            found.setdefault(match_id, {"match_id": match_id, "started_at": _iso(started), "kind": kind,
                                        "points": after - before if before is not None and after is not None else None})
    return sorted(found.values(), key=lambda item: item["started_at"], reverse=True)


def parse_seasons(data: Any) -> list[dict[str, Any]]:
    """Premier seasons from /v1/premier/seasons/{region}, oldest first: dates, the playoff points needed, the queue
    windows per conference and the league maps in order. Seasons without dates are left out."""
    seasons = []
    for item in data if isinstance(data, list) else []:
        if not isinstance(item, dict):
            continue
        start, end = parse_time(item.get("starts_at")), parse_time(item.get("ends_at"))
        if not item.get("id") or not start or not end or start.year < 2000:
            continue
        windows = []
        for event in item.get("scheduled_events") or []:
            if not isinstance(event, dict):
                continue
            begin, finish = parse_time(event.get("starts_at")), parse_time(event.get("ends_at"))
            if begin and finish:
                windows.append({"start": _iso(begin), "end": _iso(finish), "conference": event.get("conference")})
        maps = []
        for event in item.get("events") or []:
            if not isinstance(event, dict) or event.get("type") not in ("LEAGUE", "TOURNAMENT"):
                continue
            names = [str(entry.get("name")) for entry in (event.get("map_selection") or {}).get("maps") or []
                     if isinstance(entry, dict) and entry.get("name")]
            maps.append({"type": event["type"].lower(), "maps": names})
        unique = {(window["start"], window["conference"]): window for window in windows}
        seasons.append({"id": str(item["id"]), "start": _iso(start), "end": _iso(end),
                        "points_required": _int(item.get("championship_points_required")),
                        "windows": sorted(unique.values(), key=lambda window: str(window["start"])), "events": maps})
    return sorted(seasons, key=lambda season: season["start"])


# ---------- Match documents ----------
def _our_team(detail: dict[str, Any], team: dict[str, Any] | None, squad: set[str]) -> str | None:
    """Which side the configured team played: its Premier roster ID, then its name and tag, then the squad."""
    teams = [item for item in detail.get("teams") or [] if isinstance(item, dict)]
    team = team or {}
    for entry in teams:
        roster = _dict(entry.get("premier_roster"))
        if team.get("id") and str(roster.get("id") or "").lower() == str(team["id"]).lower():
            return _team_id(entry.get("team_id"))
    for entry in teams:
        roster = _dict(entry.get("premier_roster"))
        if team.get("name") and str(roster.get("name") or "").casefold() == team["name"].casefold() and (
                not team.get("tag") or str(roster.get("tag") or "").casefold() == team["tag"].casefold()):
            return _team_id(entry.get("team_id"))
    counts: dict[str, int] = {}
    for player in detail.get("players") or []:
        if isinstance(player, dict) and _puuid(player.get("puuid")) in squad:
            side = _team_id(player.get("team_id"))
            if side:
                counts[side] = counts.get(side, 0) + 1
    return max(counts, key=lambda side: counts[side]) if counts else None


def _ordered_rounds(detail: dict[str, Any]) -> list[dict[str, Any]]:
    rows = [row for row in detail.get("rounds") or [] if isinstance(row, dict)]
    return [row for _, row in sorted(enumerate(rows), key=lambda item: item[1]["id"]
                                     if isinstance(item[1].get("id"), int) else item[0])]


def _first_attackers(rounds: list[dict[str, Any]]) -> str:
    """The team that attacked in the first half: whoever planted in rounds 1-12 (or, flipped, 13-24), else Red."""
    votes = {"Red": 0, "Blue": 0}
    for index, row in enumerate(rounds[:24]):
        plant = _dict(row.get("plant"))
        planter = _team_id(((plant.get("player") or {}) if isinstance(plant.get("player"), dict) else {}).get("team"))
        if planter:
            first = planter if index < 12 else ("Blue" if planter == "Red" else "Red")
            votes[first] += 1
    return "Blue" if votes["Blue"] > votes["Red"] else "Red"


def attacking_team(index: int, first_attackers: str) -> str:
    """The attacking team in round ``index`` (0-based): swapped after 12 rounds, and every overtime round."""
    other = "Blue" if first_attackers == "Red" else "Red"
    if index < 12:
        return first_attackers
    if index < 24:
        return other
    return first_attackers if (index - 24) % 2 == 0 else other


def _buy(loadout: int | None) -> str | None:
    """The team's buy from its total loadout value, in the bands trackers use."""
    if loadout is None:
        return None
    if loadout < 5000:
        return "eco"
    if loadout < 10000:
        return "semi-eco"
    if loadout < 20000:
        return "semi-buy"
    return "full"


def _blank_line() -> dict[str, Any]:
    return {"k": 0, "d": 0, "a": 0, "score": 0, "damage": 0, "rounds": 0, "kast": 0, "fk": 0, "fd": 0}


def parse_premier_detail(detail: Any, *, team: dict[str, Any] | None = None, squad: set[str] | frozenset[str] = frozenset(),
                         kind: str = "league", points: int | None = None) -> dict[str, Any] | None:
    """A Premier match document from a v4 match detail, told from the configured team's side, or None if unusable.

    ``team`` is the parsed configured team (its roster ID, name and tag find our side); ``squad`` holds linked
    PUUIDs, the fallback when the detail has no Premier roster. ``kind`` is "league" or "tournament" (playoffs).
    """
    if not isinstance(detail, dict):
        return None
    meta = _dict(detail.get("metadata"))
    match_id, started = meta.get("match_id"), parse_time(meta.get("started_at"))
    ours = _our_team(detail, team, set(squad))
    if not match_id or not started or not ours:
        return None
    theirs = "Blue" if ours == "Red" else "Red"
    teams = {_team_id(entry.get("team_id")): entry for entry in detail.get("teams") or [] if isinstance(entry, dict)}
    rounds_raw = _ordered_rounds(detail)
    first_attackers = _first_attackers(rounds_raw)
    ends = round_ends(detail) or []

    players: dict[str, dict[str, Any]] = {}
    for player in detail.get("players") or []:
        if not isinstance(player, dict) or not _puuid(player.get("puuid")):
            continue
        side = _team_id(player.get("team_id"))
        if side not in (ours, theirs):
            continue
        stats = _dict(player.get("stats"))
        agent = _dict(player.get("agent"))
        shots = [_int(stats.get(key)) or 0 for key in ("headshots", "bodyshots", "legshots")]
        damage = _dict(stats.get("damage"))
        players[_puuid(player["puuid"])] = {
            "puuid": _puuid(player["puuid"]), "name": str(player.get("name") or "Unknown"),
            "tag": str(player.get("tag") or ""), "team": "us" if side == ours else "them",
            "agent": agent.get("name") or None, "agent_id": str(agent.get("id") or "").lower() or None,
            "tier": _int((player.get("tier") or {}).get("id")) if isinstance(player.get("tier"), dict) else None,
            "k": _int(stats.get("kills")) or 0, "d": _int(stats.get("deaths")) or 0, "a": _int(stats.get("assists")) or 0,
            "score": _int(stats.get("score")) or 0, "damage": _int(damage.get("dealt")) or 0,
            "hs": round(100 * shots[0] / sum(shots)) if sum(shots) else None,
            "fk": 0, "fd": 0, "kast_rounds": 0, "clutches": 0, "clutches_played": 0, "multi": {"3k": 0, "4k": 0, "5k": 0},
            "sides": {"attack": _blank_line(), "defence": _blank_line()},
        }

    kills_by_round: dict[int, list[dict[str, Any]]] = {}
    for kill in detail.get("kills") or []:
        if isinstance(kill, dict) and isinstance(kill.get("round"), int):
            kills_by_round.setdefault(kill["round"], []).append(kill)

    rounds = []
    won_total = lost_total = 0
    for index, row in enumerate(rounds_raw):
        winner = _team_id(row.get("winning_team"))
        attackers = attacking_team(index, first_attackers)
        our_side = "attack" if attackers == ours else "defence"
        round_id = row["id"] if isinstance(row.get("id"), int) else index
        kills = sorted(kills_by_round.get(round_id, []), key=lambda kill: _int(kill.get("time_in_round_in_ms")) or 0)
        team_of = {puuid: ("us" if line["team"] == "us" else "them") for puuid, line in players.items()}
        alive = {"us": {p for p, t in team_of.items() if t == "us"}, "them": {p for p, t in team_of.items() if t == "them"}}
        contributed: set[str] = set()
        died_at: dict[str, tuple[int, str]] = {}
        kills_this_round: dict[str, int] = {}
        clutcher: str | None = None
        clutch_against = 0
        first_kill_team: str | None = None
        for kill in kills:
            killer = _puuid((kill.get("killer") or {}).get("puuid") if isinstance(kill.get("killer"), dict) else None)
            victim = _puuid((kill.get("victim") or {}).get("puuid") if isinstance(kill.get("victim"), dict) else None)
            when = _int(kill.get("time_in_round_in_ms")) or 0
            if first_kill_team is None and killer in players and victim in players:
                first_kill_team = players[killer]["team"]
                players[killer]["fk"] += 1
                players[victim]["fd"] += 1
                players[killer]["sides"][_side_for(players[killer], our_side)]["fk"] += 1
                players[victim]["sides"][_side_for(players[victim], our_side)]["fd"] += 1
            if killer in players:
                contributed.add(killer)
                kills_this_round[killer] = kills_this_round.get(killer, 0) + 1
            for assistant in kill.get("assistants") or []:
                helper = _puuid(assistant.get("puuid") if isinstance(assistant, dict) else None)
                if helper in players:
                    contributed.add(helper)
            if victim in players:
                died_at[victim] = (when, killer)
                alive[team_of[victim]].discard(victim)
            # A trade: this kill avenges a teammate who died to the victim moments ago.
            for dead, (time, by) in list(died_at.items()):
                if by == victim and dead in players and killer in players and players[dead]["team"] == players[killer]["team"] \
                        and 0 <= when - time <= TRADE_MS:
                    contributed.add(dead)
            for side_name in ("us", "them"):
                other = "them" if side_name == "us" else "us"
                if clutcher is None and len(alive[side_name]) == 1 and alive[other]:
                    clutcher, clutch_against = next(iter(alive[side_name])), len(alive[other])
        for puuid, line in players.items():
            if puuid not in died_at:
                contributed.add(puuid)
            side_line = line["sides"][_side_for(line, our_side)]
            side_line["rounds"] += 1
            side_line["k"] += kills_this_round.get(puuid, 0)
            side_line["d"] += 1 if puuid in died_at else 0
            if puuid in contributed:
                line["kast_rounds"] += 1
                side_line["kast"] += 1
            count = kills_this_round.get(puuid, 0)
            if count >= 3:
                line["multi"]["5k" if count >= 5 else "4k" if count == 4 else "3k"] += 1
        for kill in kills:
            for assistant in kill.get("assistants") or []:
                helper = _puuid(assistant.get("puuid") if isinstance(assistant, dict) else None)
                if helper in players:
                    players[helper]["sides"][_side_for(players[helper], our_side)]["a"] += 1
        loadouts = {"us": 0, "them": 0}
        known_economy = False
        for entry in row.get("stats") or []:
            if not isinstance(entry, dict):
                continue
            puuid = _puuid((entry.get("player") or {}).get("puuid") if isinstance(entry.get("player"), dict) else None)
            if puuid not in players:
                continue
            numbers = _dict(entry.get("stats"))
            side_line = players[puuid]["sides"][_side_for(players[puuid], our_side)]
            side_line["score"] += _int(numbers.get("score")) or 0
            side_line["damage"] += sum(_int(event.get("damage")) or 0 for event in entry.get("damage_events") or []
                                       if isinstance(event, dict))
            economy = _dict(entry.get("economy"))
            if _int(economy.get("loadout_value")) is not None:
                known_economy = True
                loadouts[players[puuid]["team"]] += economy["loadout_value"]
        if clutcher:
            players[clutcher]["clutches_played"] += 1
            if winner and (winner == ours) == (players[clutcher]["team"] == "us"):
                players[clutcher]["clutches"] += 1
        plant = _dict(row.get("plant"))
        squad_won = winner == ours if winner else None
        won_total += squad_won is True
        lost_total += squad_won is False
        rounds.append({
            "n": index + 1, "won": squad_won, "side": our_side, "end": ends[index] if index < len(ends) else None,
            "site": plant.get("site") or None, "first_kill": first_kill_team,
            "buy": _buy(loadouts["us"]) if known_economy else None, "their_buy": _buy(loadouts["them"]) if known_economy else None,
            "loadout": loadouts["us"] if known_economy else None,
            "their_loadout": loadouts["them"] if known_economy else None,
            "clutch": {"player": clutcher, "team": players[clutcher]["team"], "against": clutch_against,
                       "won": bool(winner) and (winner == ours) == (players[clutcher]["team"] == "us")}
            if clutcher and clutch_against else None,
        })

    our_record = teams.get(ours, {})
    their_record = teams.get(theirs, {})
    us_score = _int((our_record.get("rounds") or {}).get("won")) if isinstance(our_record.get("rounds"), dict) else None
    them_score = _int((our_record.get("rounds") or {}).get("lost")) if isinstance(our_record.get("rounds"), dict) else None
    if us_score is None or them_score is None:
        us_score, them_score = won_total, lost_total
    result = "draw" if us_score == them_score else "win" if us_score > them_score else "loss"
    total_rounds = max(us_score + them_score, len(rounds), 1)
    lines = []
    for line in players.values():
        rounds_played = max(sum(side["rounds"] for side in line["sides"].values()), 1) if rounds else total_rounds
        line["acs"] = round(line["score"] / rounds_played)
        line["adr"] = round(line["damage"] / rounds_played)
        line["kast"] = round(100 * line["kast_rounds"] / rounds_played) if rounds else None
        line["rounds"] = rounds_played
        for side in line["sides"].values():
            side["acs"] = round(side["score"] / side["rounds"]) if side["rounds"] else None
            side["adr"] = round(side["damage"] / side["rounds"]) if side["rounds"] else None
            side["kast"] = round(100 * side["kast"] / side["rounds"]) if side["rounds"] else None
        lines.append(line)
    lines.sort(key=lambda line: (line["team"] != "us", -line["acs"]))
    map_data: dict[str, Any] = _dict(meta.get("map")) or {"name": meta.get("map")}

    def roster(record: dict[str, Any], fallback: str) -> dict[str, Any]:
        info = _dict(record.get("premier_roster"))
        return {"id": str(info.get("id") or "") or None, "name": str(info.get("name") or fallback),
                "tag": str(info.get("tag") or "") or None, "icon": _icon(info.get("customization"))}

    us = roster(our_record, (team or {}).get("name") or "Our team")
    if team is not None and not us.get("icon"):
        us["icon"] = team.get("icon")
    return {
        "version": PREMIER_DOC_VERSION, "match_id": str(match_id).lower(), "started_at": _iso(started),
        "map_id": str(map_data.get("id") or "").lower() or None, "map_name": map_data.get("name") or "Unknown map",
        "duration_ms": _int(meta.get("game_length_in_ms")), "kind": kind, "points": points, "our_team": ours,
        "result": result, "score": {"us": us_score, "them": them_score}, "us": us,
        "opponent": roster(their_record, "Unknown team"), "rounds": rounds if len(rounds) == us_score + them_score else [],
        "players": lines,
    }


def _side_for(line: dict[str, Any], our_side: str) -> str:
    """The side this player was on in a round where the squad was on ``our_side``."""
    if line["team"] == "us":
        return our_side
    return "defence" if our_side == "attack" else "attack"

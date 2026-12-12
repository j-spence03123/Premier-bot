"""Turn HenrikDev responses into the website's rows. Pure functions: no I/O, no API calls.

Every row keeps only what the website shows. PUUIDs stay in the rows because the site store is server-side;
the web server replaces them with opaque profile links before anything reaches a browser.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any

from graphics.match_card import play_tags
from utils.formatting import parse_time
from utils.performance_score import performance_scores, riot_performance, score_tier
from utils.recent_scoreboard import build_scoreboard, has_half_data, has_overtime
from utils.rounds import round_ends
from utils.statistics import _first_blood_counts, _first_death_counts, build_row
from utils.stored_matches import parse_stored

Row = dict[str, Any]
# Bumped when the scoreboard document gains fields; stored documents below it are rebuilt from the bot's cache.
DETAIL_VERSION = 4

logger = logging.getLogger(__name__)


def _team(value: Any) -> str:
    """"Red" or "Blue" whatever the case the API used, or "" when unknown."""
    text = str(value or "").strip().casefold()
    return text.capitalize() if text in ("red", "blue") else ""


def _iso(moment: datetime | None) -> str | None:
    return moment.astimezone(timezone.utc).isoformat().replace("+00:00", "Z") if moment else None


def _int(value: Any) -> int | None:
    return value if type(value) is int else None


def stored_match(item: dict[str, Any]) -> tuple[dict[str, Any], Row, str | None] | None:
    """(match, the player's row, their PUUID) from one stored-matches entry, or None when it has no ID or time."""
    meta = item.get("meta") or {}
    stats = item.get("stats") or {}
    teams = item.get("teams") or {}
    match_id, started = meta.get("id"), parse_time(meta.get("started_at"))
    if not match_id or not started:
        return None
    parsed = parse_stored(item)
    team = _team(stats.get("team"))
    red, blue = _int(teams.get("red")), _int(teams.get("blue"))
    own, other = (red, blue) if team == "Red" else (blue, red) if team == "Blue" else (None, None)
    map_data = meta.get("map") or {}
    match = {
        "match_id": str(match_id), "started_at": _iso(started), "map_id": str(map_data.get("id") or "").lower() or None,
        "map_name": map_data.get("name") or None, "mode": meta.get("mode") or None, "region": meta.get("region") or None,
        "red": red, "blue": blue,
    }
    row = {
        "agent": parsed["agent"] if parsed["agent"] != "?" else None, "agent_id": parsed["agent_id"] or None,
        "tier": parsed["tier"], "k": parsed["k"], "d": parsed["d"], "a": parsed["a"],
        "acs": parsed["acs"], "adr": parsed["adr"], "hs": parsed["hs"] if sum((stats.get("shots") or {}).values()) else None,
        "won": parsed["won"], "rounds_won": own, "rounds_lost": other, "team": team or None, "source": "history",
    }
    puuid = str(stats.get("puuid") or "").strip().lower() or None
    return match, row, puuid


def _team_tags(detail: dict[str, Any], team_id: str) -> dict[str, list[str]]:
    """The bot's play tags for one team; none at all rather than a failed sync if the detail is unusual."""
    try:
        return play_tags(detail, team_id)
    except Exception:
        logger.warning("Couldn't work out play tags for a match", exc_info=True)
        return {}


def _scores(rating: int | None, riot: tuple[int, str] | None) -> dict[str, Any]:
    """The /recent card's two scores: the bot's performance score (PRS) with its tier, and Riot's (PS) with its grade."""
    return {"prs": {"score": rating, "tier": score_tier(rating)} if rating is not None else None,
            "ps": {"score": riot[0], "grade": riot[1]} if riot else None}


def period_stats(detail: dict[str, Any]) -> dict[str, dict[str, Row]]:
    """Each player's stats (and PRS) for the first half, the second half and overtime, by period then PUUID, from
    the same code as the /recent scoreboard. Empty when the detail has no round-by-round stats; no overtime entry
    when the match had none. Riot's Performance Score only covers the whole match, so it isn't here."""
    if not has_half_data(detail):
        return {}
    periods: dict[str, dict[str, Row]] = {}
    for period in ("first", "second", "overtime"):
        if period == "overtime" and not has_overtime(detail):
            continue
        ratings = performance_scores(detail, period)
        periods[period] = {
            str(row["player"]["puuid"]).lower(): {
                **{key: row[key] for key in ("k", "d", "a", "acs", "adr", "fb", "fd")},
                "hs": row["hs"] if row["head"] + row["body"] + row["leg"] else None,
                "prs": _scores(ratings.get(row["player"]["puuid"]), None)["prs"],
            }
            for row in build_scoreboard(detail, period) if row["player"].get("puuid")
        }
    return periods


def parse_detail(detail: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any], dict[str, Row]] | None:
    """(match, scoreboard document, squad-format rows by PUUID) from a v4 match detail, or None if unusable.

    The scoreboard document has both teams, every player's row and the round results when the detail has them.
    """
    meta = detail.get("metadata") or {}
    match_id, started = meta.get("match_id"), parse_time(meta.get("started_at"))
    if not match_id or not started:
        return None
    team_records = {_team(team.get("team_id")): team for team in detail.get("teams") or [] if _team(team.get("team_id"))}
    rounds_total = sum(int((team.get("rounds") or {}).get("won") or 0) for team in team_records.values())
    first_bloods = _first_blood_counts(detail.get("kills"))
    first_deaths = _first_death_counts(detail.get("kills"))
    ratings = performance_scores(detail)
    periods = period_stats(detail)
    teams = []
    rows: dict[str, Row] = {}
    for team_id in ("Red", "Blue"):
        tags = _team_tags(detail, team_id)
        record = team_records.get(team_id) or {}
        won_rounds = _int((record.get("rounds") or {}).get("won"))
        lost_rounds = _int((record.get("rounds") or {}).get("lost"))
        players = []
        for player in detail.get("players") or []:
            if _team(player.get("team_id")) != team_id:
                continue
            row = build_row(player, max(rounds_total, 1), first_bloods.get(player.get("puuid"), 0))
            shots = sum(int((player.get("stats") or {}).get(key) or 0) for key in ("headshots", "bodyshots", "legshots"))
            puuid = str(row["puuid"] or "").lower() or None
            players.append({
                "puuid": puuid, "name": row["name"], "tag": row["tag"], "agent": row["agent"] if row["agent"] != "?" else None,
                "agent_id": row["agent_id"] or None, "tier": row["tier"] or None, "tier_name": row["tier_name"] or None,
                "k": row["k"], "d": row["d"], "a": row["a"], "acs": row["acs"], "adr": row["adr"],
                "hs": row["hs"] if shots else None, "fb": row["fb"], "fd": first_deaths.get(player.get("puuid"), 0),
                "tags": tags.get(puuid or "", []),
                **_scores(ratings.get(player.get("puuid")), riot_performance(player)),
                "periods": {period: stats[puuid] for period, stats in periods.items() if puuid in stats},
            })
            if puuid:
                won = record.get("won") if isinstance(record.get("won"), bool) else None
                if won_rounds is not None and won_rounds == lost_rounds:
                    won = None
                rows[puuid] = {
                    "agent": players[-1]["agent"], "agent_id": players[-1]["agent_id"], "tier": row["tier"] or None,
                    "k": row["k"], "d": row["d"], "a": row["a"], "acs": row["acs"], "adr": row["adr"],
                    "hs": players[-1]["hs"], "won": won, "rounds_won": won_rounds, "rounds_lost": lost_rounds,
                    "team": team_id, "source": "detail",
                }
        players.sort(key=lambda row: row["acs"], reverse=True)
        teams.append({"team": team_id, "won": record.get("won") if isinstance(record.get("won"), bool) else None,
                      "rounds_won": won_rounds, "rounds_lost": lost_rounds, "players": players})
    if not any(team["players"] for team in teams):
        return None
    ordered = sorted(enumerate(detail.get("rounds") or []),
                     key=lambda item: item[1].get("id") if isinstance(item[1].get("id"), int) else item[0])
    ends = round_ends(detail) or []
    rounds = []
    for index, (_, row) in enumerate(ordered):
        winner = _team(row.get("winning_team"))
        rounds.append({"n": index + 1, "winner": winner or None, "end": ends[index] if index < len(ends) else None})
    if any(item["winner"] is None for item in rounds):
        rounds = []
    map_data = meta.get("map") or {}
    if not isinstance(map_data, dict):
        map_data = {"name": str(map_data)}
    queue = meta.get("queue") or {}
    red = next((team for team in teams if team["team"] == "Red"), {})
    blue = next((team for team in teams if team["team"] == "Blue"), {})
    match = {
        "match_id": str(match_id), "started_at": _iso(started),
        "map_id": str(map_data.get("id") or "").lower() or None, "map_name": map_data.get("name") or None,
        "mode": queue.get("name") if isinstance(queue, dict) else None, "region": meta.get("region") or None,
        "red": red.get("rounds_won"), "blue": blue.get("rounds_won"),
    }
    document = {"version": DETAIL_VERSION, "duration_ms": _int(meta.get("game_length_in_ms")), "teams": teams, "rounds": rounds,
                "periods": list(periods)}
    return match, document, rows


def rank_points_v1(history: Any) -> list[dict[str, Any]]:
    """Rank history points from /v1/mmr-history (the endpoint the match feed and /player use)."""
    points = []
    for entry in history if isinstance(history, list) else []:
        if not isinstance(entry, dict) or not entry.get("match_id") or type(entry.get("date_raw")) is not int:
            continue
        points.append({
            "match_id": str(entry["match_id"]), "date": _iso(datetime.fromtimestamp(entry["date_raw"], timezone.utc)),
            "tier": _int(entry.get("currenttier")), "tier_name": entry.get("currenttierpatched") or None,
            "rr": _int(entry.get("ranking_in_tier")), "elo": _int(entry.get("elo")),
            "change": _int(entry.get("mmr_change_to_last_game")),
        })
    return points


def rank_points_v2(history: Any) -> list[dict[str, Any]]:
    """Rank history points from /v2/stored-mmr-history, used once per account to backfill older games."""
    points = []
    for entry in history if isinstance(history, list) else []:
        if not isinstance(entry, dict) or not entry.get("match_id"):
            continue
        date = parse_time(entry.get("date"))
        tier = entry.get("tier") or {}
        if not date:
            continue
        points.append({
            "match_id": str(entry["match_id"]), "date": _iso(date), "tier": _int(tier.get("id")),
            "tier_name": tier.get("name") or None, "rr": _int(entry.get("rr")), "elo": _int(entry.get("elo")),
            "change": _int(entry.get("last_change")),
        })
    return points


def current_rank(data: Any, fetched_at: datetime) -> dict[str, Any] | None:
    """Current and peak rank from /v3/mmr, or None when the response has no current tier."""
    if not isinstance(data, dict):
        return None
    current = data.get("current") or {}
    tier = current.get("tier") or {}
    if not isinstance(tier, dict) or _int(tier.get("id")) is None:
        return None
    peak: dict[str, Any] = data["peak"] if isinstance(data.get("peak"), dict) else {}
    peak_tier: dict[str, Any] = peak["tier"] if isinstance(peak.get("tier"), dict) else {}
    rank = {
        "tier": tier["id"], "tier_name": tier.get("name") or None, "rr": _int(current.get("rr")),
        "elo": _int(current.get("elo")), "last_change": _int(current.get("last_change")),
        "games_needed": _int(current.get("games_needed_for_rating")),
        "peak_tier": _int(peak_tier.get("id")) or None, "peak_tier_name": peak_tier.get("name") or None,
        "peak_rr": _int(peak.get("rr")),
        "peak_season": (peak.get("season") or {}).get("short") if isinstance(peak.get("season"), dict) else None,
        "updated_at": _iso(fetched_at),
        "acts": act_ranks(data.get("seasonal")),
    }
    # HenrikDev's peak can lag behind the current act, so a peak is never shown below the current rank.
    if tier["id"] >= 3 and tier["id"] > (rank["peak_tier"] or 0):
        rank.update(peak_tier=tier["id"], peak_tier_name=rank["tier_name"], peak_rr=rank["rr"], peak_season=None)
    return rank


def act_ranks(seasonal: Any) -> list[dict[str, Any]]:
    """Each act in /v3/mmr's ``seasonal`` list, in HenrikDev's order: games, wins, the rank it ended on and the
    highest rank a game was won at (Riot's act rank). Tiers are kept as HenrikDev gives them: acts before
    Ascendant numbered the ranks differently, which views.py sorts out from the names."""
    acts = []
    for item in seasonal if isinstance(seasonal, list) else []:
        if not isinstance(item, dict):
            continue
        season = item["season"] if isinstance(item.get("season"), dict) else {}
        act_id = str(season.get("id") or "").lower() or None
        short = str(season.get("short") or "").lower() or None
        if not act_id and not short:
            continue
        won = [tier for tier in item.get("act_wins") or [] if isinstance(tier, dict) and (_int(tier.get("id")) or 0) >= 3]
        best: dict[str, Any] = max(won, key=lambda tier: _int(tier.get("id")) or 0) if won else {}
        end: dict[str, Any] = item["end_tier"] if isinstance(item.get("end_tier"), dict) else {}
        # "games" counts placement games but "wins" does not, so the win count with placements is preferred.
        wins = _int(item.get("wins_with_placements"))
        acts.append({
            "id": act_id, "short": short, "games": _int(item.get("games")),
            "wins": wins if wins is not None else _int(item.get("wins")),
            "end_tier": _int(end.get("id")), "end_tier_name": end.get("name") or None, "end_rr": _int(item.get("end_rr")),
            "win_tier": _int(best.get("id")), "win_tier_name": best.get("name") or None,
        })
    return acts


def _act_parts(episode: Any, act: Any) -> tuple[str, str]:
    """("V26", "Act VI") or ("Episode 9", "Act III") from valorant-api.com's upper-case names."""
    act_text = str(act or "").strip()
    if act_text.upper().startswith("ACT "):
        act_text = f"Act {act_text[4:].strip()}"
    episode_text = str(episode or "").strip()
    if episode_text.upper().startswith("EPISODE "):
        episode_text = f"Episode {episode_text[8:].strip()}"
    return episode_text, act_text


def act_name(episode: Any, act: Any) -> str:
    """"V26 · Act VI" or "Episode 9 · Act III" from valorant-api.com's upper-case names."""
    episode_text, act_text = _act_parts(episode, act)
    return f"{episode_text} · {act_text}" if episode_text and act_text else act_text or episode_text or "Act"


def act_calendar(acts: Any) -> list[dict[str, Any]]:
    """Started acts, oldest first, with ISO start and end times, from the bot's act list."""
    calendar = []
    for act in acts if isinstance(acts, list) else []:
        if isinstance(act, dict) and act.get("id") and isinstance(act.get("start"), datetime) \
                and isinstance(act.get("end"), datetime):
            episode, short = _act_parts(act.get("episode"), act.get("name"))
            calendar.append({"id": str(act["id"]), "name": act_name(act.get("episode"), act.get("name")),
                             "episode": episode or None, "act": short or None,
                             "start": _iso(act["start"]), "end": _iso(act["end"])})
    return sorted(calendar, key=lambda act: act["start"])


def asset_catalog(icon_maps: Any, maps: Any, acts: Any = None) -> dict[str, Any]:
    """Agent, rank and map art URLs and the act calendar, from valorant-api.com catalogues the bot already caches."""
    icon_maps = icon_maps if isinstance(icon_maps, dict) else {}
    roles, portraits = icon_maps.get("agent_roles") or {}, icon_maps.get("agent_portraits") or {}
    colours = icon_maps.get("agent_colours") or {}
    agents = {agent_id: {"name": name, "icon": (icon_maps.get("agents") or {}).get(agent_id),
                         "role": (roles.get(agent_id) or {}).get("name"), "role_icon": (roles.get(agent_id) or {}).get("icon"),
                         "portrait": portraits.get(agent_id), "colours": colours.get(agent_id) or []}
              for agent_id, name in (icon_maps.get("agent_names") or {}).items()}
    tiers = {str(tier): url for tier, url in (icon_maps.get("tiers") or {}).items() if url}
    map_art = {}
    for row in maps if isinstance(maps, list) else []:
        if isinstance(row, dict) and row.get("uuid"):
            map_art[str(row["uuid"]).lower()] = {"name": row.get("displayName"), "splash": row.get("splash"),
                                                 "list": row.get("listViewIcon"), "minimap": row.get("displayIcon"),
                                                 "premier": row.get("premierBackgroundImage")}
    return {"agents": agents, "tiers": tiers, "maps": map_art, "acts": act_calendar(acts)}

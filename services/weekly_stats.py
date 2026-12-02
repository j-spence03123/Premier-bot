"""Weekly recap calculations: week windows, RR and rank movement, games and Premier results.

Pure functions of the data passed in, with no API, file or Discord access.
"""

from datetime import datetime, time, timedelta, timezone

from services.account_registry import iter_linked_accounts
from services.matchfeed import MATCHFEED_DAY_ZONE
from services.valorant_api import REQUEST_PACING_SECONDS
from services.weekly_awards import build_awards
from utils.formatting import parse_time
from utils.riot_id import riot_key
from utils.stored_matches import parse_stored

RECAP_ZONE = MATCHFEED_DAY_ZONE
RECAP_WEEKDAY = 6  # Sunday
RECAP_TIME = time(20, 0)
BASELINE_TOLERANCE = timedelta(hours=3)
TOP_GAMES = 3
REQUESTS_PER_ACCOUNT = 3
PREFETCH_MARGIN = timedelta(minutes=1)
PREFETCH_MAX_LEAD = timedelta(minutes=9)  # stay inside the 10-minute cache TTL so warmed entries are still fresh


def week_end_at_or_before(now):
    """Most recent Sunday 20:00 UK time that is not after ``now``."""
    local = now.astimezone(RECAP_ZONE)
    day = local.date() - timedelta(days=(local.weekday() - RECAP_WEEKDAY) % 7)
    end = datetime.combine(day, RECAP_TIME, tzinfo=RECAP_ZONE)
    if end > local:
        end = datetime.combine(day - timedelta(days=7), RECAP_TIME, tzinfo=RECAP_ZONE)
    return end


def week_start_for(end):
    """Previous Sunday 20:00 in local time, so DST changes keep the wall-clock time."""
    local = end.astimezone(RECAP_ZONE)
    return datetime.combine(local.date() - timedelta(days=7), RECAP_TIME, tzinfo=RECAP_ZONE)


def completed_week(now):
    end = week_end_at_or_before(now)
    return week_start_for(end), end


def next_week_end(now):
    """The Sunday 20:00 UK time that closes the week in progress."""
    local = week_end_at_or_before(now).astimezone(RECAP_ZONE)
    return datetime.combine(local.date() + timedelta(days=7), RECAP_TIME, tzinfo=RECAP_ZONE)


def prefetch_lead(account_count, pace=REQUEST_PACING_SECONDS):
    """How long before the week closes to start warming the cache so it finishes around 20:00."""
    estimate = timedelta(seconds=account_count * REQUESTS_PER_ACCOUNT * pace) + PREFETCH_MARGIN
    return min(estimate, PREFETCH_MAX_LEAD)


def elo_from_rank(tier_id, rr):
    if not isinstance(tier_id, int) or tier_id < 3 or not isinstance(rr, int):
        return None
    return (tier_id - 3) * 100 + rr


def _history_points(history):
    points = []
    for row in history or []:
        if not isinstance(row, dict):
            continue
        stamp = row.get("date_raw")
        if not isinstance(stamp, (int, float)):
            continue
        try:
            when = datetime.fromtimestamp(stamp, timezone.utc)
        except (ValueError, OverflowError, OSError):
            continue
        points.append({
            "when": when,
            "change": row.get("mmr_change_to_last_game"),
            "tier": row.get("currenttier"),
            "tier_name": row.get("currenttierpatched") or row.get("currenttier_patched"),
            "season": row.get("season_id"),
            "elo": row.get("elo"),
        })
    return sorted(points, key=lambda point: point["when"])


def window_rr(history, start, end, baseline=None, current=None):
    """RR gained or lost in [start, end).

    Uses rank history when it reaches back before the window; otherwise falls back to the
    rating saved at the previous recap. ``partial`` marks a total that may miss older games.
    """
    points = _history_points(history)
    inside = [point for point in points if start <= point["when"] < end and type(point["change"]) is int]
    history_total = sum(point["change"] for point in inside)
    if not points or any(point["when"] < start for point in points):
        return {"rr": history_total, "partial": False}
    baseline_at = parse_time((baseline or {}).get("at"))
    baseline_elo = (baseline or {}).get("elo")
    current_elo = (current or {}).get("elo")
    if (baseline_at and baseline_at <= start + BASELINE_TOLERANCE
            and type(baseline_elo) is int and type(current_elo) is int):
        return {"rr": current_elo - baseline_elo, "partial": False}
    return {"rr": history_total, "partial": True}


def window_rank_changes(history, start, end, baseline=None, current=None):
    """Net rank change inside the window (up or down), ignoring act resets and placements.

    Several steps in one week collapse to first rank -> last rank; ending on the starting rank shows nothing.
    """
    points = [point for point in _history_points(history)
              if point["when"] < end and isinstance(point["tier"], int) and point["tier_name"]]
    steps = []
    for before, after in zip(points, points[1:]):
        if after["when"] < start or before["season"] != after["season"]:
            continue
        if min(before["tier"], after["tier"]) >= 3 and after["tier"] != before["tier"]:
            steps.append({"from_id": before["tier"], "from": before["tier_name"],
                          "to_id": after["tier"], "to": after["tier_name"]})
    if not steps and baseline and current:
        old, new = baseline.get("tier_id"), current.get("tier_id")
        baseline_at = parse_time(baseline.get("at"))
        if (isinstance(old, int) and isinstance(new, int) and min(old, new) >= 3 and new != old
                and baseline_at and baseline_at <= start + BASELINE_TOLERANCE):
            steps.append({"from_id": old, "from": baseline.get("tier_name") or "Unknown",
                          "to_id": new, "to": current.get("tier_name") or "Unknown"})
    if not steps:
        return []
    change = {**steps[0], "to_id": steps[-1]["to_id"], "to": steps[-1]["to"]}
    if change["to_id"] == change["from_id"]:
        return []
    change["direction"] = "up" if change["to_id"] > change["from_id"] else "down"
    return [change]


def window_rank_swing(history, start, end):
    """A rank gained and lost again inside the window, e.g. Gold 3 -> Platinum 1 -> Gold 3.

    Returns the peak and when it was reached and lost, counted in ranked games this week, or None.
    """
    points = [point for point in _history_points(history)
              if point["when"] < end and isinstance(point["tier"], int) and point["tier"] >= 3 and point["tier_name"]]
    inside = [point for point in points if point["when"] >= start]
    if len(inside) < 2:
        return None
    season = inside[-1]["season"]
    before = [point for point in points if point["when"] < start and point["season"] == season]
    start_tier = before[-1]["tier"] if before else inside[0]["tier"]
    peak_index = max(range(len(inside)), key=lambda index: (inside[index]["season"] == season, inside[index]["tier"],
                                                            -index))
    peak = inside[peak_index]
    if peak["season"] != season or peak["tier"] <= start_tier:
        return None
    drop_index = next((index for index in range(peak_index + 1, len(inside))
                       if inside[index]["tier"] < peak["tier"]), None)
    if drop_index is None:
        return None
    return {"peak": peak["tier_name"], "peak_game": peak_index + 1, "end": inside[drop_index]["tier_name"],
            "drop_game": drop_index + 1}


def window_games(stored, start, end):
    """Competitive games from the stored-matches endpoint that started inside the window."""
    games = {}
    for row in stored or []:
        if not isinstance(row, dict):
            continue
        meta = row.get("meta") or {}
        match_id = meta.get("id")
        started = parse_time(meta.get("started_at"))
        if not match_id or not started or started.tzinfo is None or not start <= started < end:
            continue
        try:
            game = parse_stored(row)
        except (AttributeError, TypeError, ValueError, ZeroDivisionError):
            continue
        games[match_id] = {**game, "match_id": match_id, "started_at": started,
                           "map_id": (meta.get("map") or {}).get("id")}
    return sorted(games.values(), key=lambda game: game["started_at"])


def top_games(players, limit=TOP_GAMES):
    """Best individual performances across the squad, by ACS then K/D."""
    rows = []
    for player in players:
        for game in player["games"]:
            kd = game["k"] / max(game["d"], 1)
            rows.append((game["acs"], kd, game["k"], player["name"], game))
    rows.sort(key=lambda row: row[:3], reverse=True)
    return [{**game, "player": name} for _, _, _, name, game in rows[:limit]]


def premier_results(pairs, start, end):
    """Summarise Premier matches (history entry, match summary) that started inside the window."""
    matches = []
    for entry, summary in pairs:
        if not isinstance(summary, dict) or "error" in summary:
            continue
        started = parse_time(summary.get("started") or entry.get("started_at"))
        if not started or not start <= started < end:
            continue
        points = None
        if "points_after" in entry:
            points = (entry.get("points_after") or 0) - (entry.get("points_before") or 0)
        matches.append({
            "won": bool(summary.get("won")), "score": summary.get("score", ""), "map": summary.get("map", "Unknown"),
            "opponent": summary.get("them") or "Opponent", "points": points, "started": started,
        })
    matches.sort(key=lambda match: match["started"])
    if not matches:
        return None
    known_points = [match["points"] for match in matches if match["points"] is not None]
    return {
        "wins": sum(match["won"] for match in matches),
        "losses": sum(not match["won"] for match in matches),
        "points": sum(known_points) if known_points else None,
        "matches": matches,
    }


def build_week(players, start, end, premier=None):
    """Assemble everything the card and summary need from per-player data."""
    squad_games = {}
    for player in players:
        for game in player["games"]:
            squad_games.setdefault(game["match_id"], game["won"])
    rows = sorted(players, key=lambda player: (player["rr"] is not None, player["rr"] or 0, len(player["games"])),
                  reverse=True)
    return {
        "start": start, "end": end,
        "players": [{
            "name": player["name"], "smurf": player.get("smurf", False), "rr": player["rr"],
            "partial": player.get("partial", False), "rank": player.get("rank"),
            "tier": (player.get("current") or {}).get("tier_id"),
            "games": len(player["games"]),
            "wins": sum(game["won"] is True for game in player["games"]),
            "losses": sum(game["won"] is False for game in player["games"]),
        } for player in rows],
        "squad": {
            "games": len(squad_games),
            "wins": sum(won is True for won in squad_games.values()),
            "losses": sum(won is False for won in squad_games.values()),
        },
        "top_games": top_games([player for player in players if not player.get("smurf")]),
        "smurf_top_games": top_games([player for player in players if player.get("smurf")]),
        "rank_changes": [{"player": player["name"], "smurf": player.get("smurf", False), **change}
                         for player in players for change in player.get("rank_changes", [])],
        "premier": premier,
        "awards": build_awards(players),
        "summary": None,
    }


def local_summary(week):
    """Plain factual summary used when AI is unavailable."""
    squad = week["squad"]
    if not squad["games"] and not week["premier"]:
        return "Quiet week. No competitive games from the squad. Rest up and come back stronger."
    parts = []
    if squad["games"]:
        noun = "game" if squad["games"] == 1 else "games"
        parts.append(f"The squad played {squad['games']} competitive {noun} this week, "
                     f"going {squad['wins']}W {squad['losses']}L.")
    movers = [player for player in week["players"] if player["rr"] is not None and player["games"]]
    if movers:
        best = max(movers, key=lambda player: player["rr"])
        worst = min(movers, key=lambda player: player["rr"])
        if best["rr"] > 0:
            parts.append(f"{best['name']} climbed the most with {best['rr']:+d} RR.")
        if worst["rr"] < 0 and worst is not best:
            parts.append(f"{worst['name']} had the roughest week at {worst['rr']:+d} RR.")
    if week["top_games"]:
        game = week["top_games"][0]
        parts.append(f"Game of the week: {game['player']} on {game['agent']} with {game['acs']} ACS on {game['map']}.")
    for direction, label in (("up", "Rank ups for"), ("down", "Deranks for")):
        names = ", ".join(dict.fromkeys(change["player"] for change in week["rank_changes"]
                                        if change["direction"] == direction))
        if names:
            parts.append(f"{label} {names}.")
    premier = week["premier"]
    if premier:
        parts.append(f"Premier went {premier['wins']}W {premier['losses']}L.")
    return " ".join(parts)


def unique_account_count(accounts):
    return len({riot_key(account) for _, account, _ in iter_linked_accounts(accounts)})


def recap_caption(start, end):
    first, last = start.astimezone(RECAP_ZONE), end.astimezone(RECAP_ZONE)
    return f"**Weekly recap** · {first:%a %d %b} – {last:%a %d %b}"

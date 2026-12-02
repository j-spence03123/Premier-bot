"""Pure matchfeed helpers shared by polling and notification tests."""

import json
from copy import deepcopy
from datetime import datetime, timedelta
from typing import Any

from utils.formatting import UK_ZONE
from utils.riot_id import riot_key

MATCHFEED_DAY_ZONE = UK_ZONE
SESSION_IDLE_LIMIT = timedelta(hours=1)
ORDINAL_WORDS = ("First", "Second", "Third", "Fourth", "Fifth", "Sixth", "Seventh", "Eighth", "Ninth", "Tenth")


def format_match_footer(session_count: int, roster_size: int) -> str:
    if session_count <= len(ORDINAL_WORDS):
        ordinal = ORDINAL_WORDS[session_count - 1]
    else:
        suffix = "th" if 11 <= session_count % 100 <= 13 else {1: "st", 2: "nd", 3: "rd"}.get(session_count % 10, "th")
        ordinal = f"{session_count}{suffix}"
    kind = "group" if roster_size > 1 else "solo"
    return f"{ordinal} {kind} game of this session"


def next_matchfeed_counts(feed: dict[str, Any], players: list[dict[str, Any]], match_id: str, started: datetime,
                          finished: datetime) -> tuple[dict[str, Any], str]:
    """Calculate the footer and the state to save after the post succeeds."""
    roster = set()
    for player in players:
        roster.add(player.get("puuid") or riot_key(player))
    roster_key = json.dumps(sorted(roster))
    counts = feed.get("match_counts") or {}
    sessions = deepcopy(counts.get("sessions", {}))
    previous = sessions.get(roster_key)
    last_finished = datetime.fromisoformat(previous["last_finished"]) if previous else None
    session_count = 1
    if previous and last_finished and started < last_finished + SESSION_IDLE_LIMIT:
        session_count += previous["count"]
    sessions[roster_key] = {
        "last_finished": max(finished, last_finished or finished).isoformat(),
        "count": session_count,
    }
    return {"sessions": sessions}, format_match_footer(session_count, len(roster))


def group_registered_players(players: list[dict[str, Any]] | None,
                             linked_accounts: dict[str, dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Group linked players found in a match by team ID.

    ``linked_accounts`` maps case-folded Riot IDs to account entries containing
    a set of Discord ``user_ids``.
    """
    groups: dict[str, dict[str, Any]] = {}
    for player in players or []:
        key = riot_key(player)
        if key not in linked_accounts or not player.get("team_id"):
            continue
        group = groups.setdefault(str(player["team_id"]), {
            "account_keys": set(), "user_ids": set(), "players": [],
        })
        group["account_keys"].add(key)
        group["user_ids"].update(linked_accounts[key].get("user_ids", set()))
        group["players"].append(player)
    return groups


def format_match_notification(user_ids: list[str], result_word: str, score: str, map_name: str) -> str:
    """Format a matchfeed notification while keeping mentions explicit."""
    mentions = " ".join(f"<@{user_id}>" for user_id in dict.fromkeys(user_ids))
    return f"{mentions} {result_word} {score} on {map_name}!"

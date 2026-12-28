"""The website bets on a match, settled and written out for its match feed post."""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any

import discord

from utils.formatting import parse_time
from website.build import parse_detail
from website.gambling_odds import grade, match_facts, phrase
from website.gambling_state import GamblingStore

MAX_LINES = 10
MAX_BETTORS = 8   # per line
MAX_CHARS = 1200  # leaves room for the post's own text in Discord's 2000
ICONS = {"won": "✅", "lost": "❌", "void": "↩️"}  # in the order they're listed


def safe_name(name: Any) -> str:
    return discord.utils.escape_mentions(discord.utils.escape_markdown(str(name)))


def result_line(bets: list[dict[str, Any]]) -> str:
    """Everyone who made the same bet, biggest first, and what came of it. Someone's repeat bets are added up."""
    status = bets[0]["status"]
    totals: dict[tuple[str, int | None], dict[str, Any]] = {}
    for bet in bets:
        # Only a win shows its odds, so only wins at different odds stay apart.
        total = totals.setdefault((bet["discord_id"], bet["odds"] if status == "won" else None),
                                  {"name": safe_name(bet["bettor"]), "odds": bet["odds"], "stake": 0, "payout": 0})
        total["stake"] += bet["stake"]
        total["payout"] += bet["payout"]
    template = {"won": "{name} won **{payout}** ({stake} at {odds:.2f})", "lost": "{name} −{stake}",
                "void": "{name} refunded {stake}"}[status]
    shown = [template.format(**{**total, "odds": total["odds"] / 100})
             for total in sorted(totals.values(), key=lambda total: (-total["payout"], -total["stake"]))]
    if len(shown) > MAX_BETTORS:
        shown[MAX_BETTORS:] = [f"{len(shown) - MAX_BETTORS} more"]
    subject = f"**{safe_name(bets[0]['player_name'])}** {phrase(bets[0]['market'], bets[0]['line'])}"
    return f"{ICONS[status]} {subject}: {', '.join(shown)}"


def collected_line(bets: list[dict[str, Any]]) -> str | None:
    """What the players who were bet on get from the lost bets."""
    names: dict[str, str] = {}
    collected: Counter[str] = Counter()
    for bet in bets:
        if bet["forfeit"]:
            names.setdefault(bet["player_id"], safe_name(bet["player_name"]))
            collected[bet["player_id"]] += bet["forfeit"]
    if not collected:
        return None
    return "💰 " + ", ".join(f"**{names[user]}** gets **{total}**" for user, total in collected.most_common())


def bets_text(bets: list[dict[str, Any]]) -> str:
    """A match's settled bets: a line for each thing that was bet on, wins first, then who collects the lost stakes."""
    groups: dict[tuple[Any, ...], list[dict[str, Any]]] = {}
    for bet in sorted(bets, key=lambda bet: list(ICONS).index(bet["status"])):
        groups.setdefault((bet["status"], bet["player_id"], bet["market"], bet["line"]), []).append(bet)
    collected = collected_line(bets)
    lines, length = ["🎲 **Bets**"], len(collected or "")
    for index, group in enumerate(groups.values()):
        line = result_line(group)
        length += len(line)
        if index >= MAX_LINES or length > MAX_CHARS:
            lines.append(f"…and {sum(map(len, list(groups.values())[index:]))} more")
            break
        lines.append(line)
    return "\n".join(lines + ([collected] if collected else []))


def settle_match_bets(path: Path, match_id: str, started: datetime, detail: dict[str, Any],
                      owners: dict[str, set[str]], played_between: Callable[[str, datetime], bool]) -> str | None:
    """Settle the bets this match decides and return them as text, or None when nobody bet on it.

    ``owners``: PUUID -> the Discord IDs it's linked to, for the linked players in the match. ``played_between``:
    whether that Discord user started another game after a moment and before this match, which their bet from that
    moment is about instead. Bets the website already settled with this match are listed as they were settled.
    """
    parsed = parse_detail(detail)
    if parsed is None or not path.exists():
        return None
    _, document, rows = parsed
    accounts = {user: puuid for puuid, users in owners.items() for user in users if puuid in rows}
    store = GamblingStore(path)
    results = []
    for bet in store.match_bets(match_id, accounts):
        placed = parse_time(bet["placed_at"])
        if bet["status"] != "open" or placed is None or placed >= started or played_between(bet["player_id"], placed):
            continue
        puuid = accounts[bet["player_id"]]
        results.append((bet["id"], grade(bet["market"], bet["line"], match_facts(rows[puuid], document, puuid)), match_id))
    if results:
        store.settle(results)
    settled = [bet for bet in store.match_bets(match_id, ()) if bet["match_id"] == match_id]
    if not settled:
        return None
    names = {user: person["name"] for user, person in store.standings().items()}
    return bets_text([{**bet, "bettor": names.get(bet["discord_id"], "Someone")} for bet in settled])

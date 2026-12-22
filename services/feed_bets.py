"""The website bets on a match, settled and written out for its match feed post."""

from __future__ import annotations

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
MAX_CHARS = 1200  # leaves room for the post's own text in Discord's 2000


def safe_name(name: Any) -> str:
    return discord.utils.escape_mentions(discord.utils.escape_markdown(str(name)))


def bet_line(bet: dict[str, Any]) -> str:
    lost = f"lost, so **{safe_name(bet['player_name'])}** gets {bet['forfeit']}" if bet["forfeit"] else "lost"
    outcome = {"won": f"won **{bet['payout']}**", "lost": lost}.get(bet["status"], "refunded")
    return (f"**{safe_name(bet['bettor'])}** bet {bet['stake']} on **{safe_name(bet['player_name'])}** "
            f"{phrase(bet['market'], bet['line'])} at {bet['odds'] / 100:.2f}: {outcome}")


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
    lines = ["🎲 **Bets**"]
    for index, bet in enumerate(settled):
        line = bet_line({**bet, "bettor": names.get(bet["discord_id"], "Someone")})
        if index >= MAX_LINES or sum(map(len, lines)) + len(line) > MAX_CHARS:
            lines.append(f"…and {len(settled) - index} more")
            break
        lines.append(line)
    return "\n".join(lines)

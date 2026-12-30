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
from website.gambling_odds import acca_name, acca_odds, grade, match_facts, phrase
from website.gambling_state import GamblingStore

MAX_LINES = 10
MAX_BETTORS = 8   # per line
MAX_CHARS = 1200  # leaves room for the post's own text in Discord's 2000
MAX_STILL_ON = 300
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


def acca_title(acca: dict[str, Any]) -> str:
    return f"{safe_name(acca['bettor'])}'s {acca_name(len(acca['picks']))}"


def lost_pick(acca: dict[str, Any]) -> dict[str, Any]:
    """The pick that lost an acca, with the stake its player gets, as ``collected_line`` takes a lost bet."""
    pick = next(pick for pick in acca["picks"] if pick["id"] == acca["lost_pick"])
    return {**pick, "forfeit": acca["forfeit"]}


def acca_result(acca: dict[str, Any]) -> str:
    """How a finished acca ended. A win shows the odds it paid, which are shorter when a pick was taken out."""
    title = acca_title(acca)
    if acca["status"] == "won":
        return f"🎉 {title} won **{acca['payout']}** ({acca['stake']} at {acca_odds(acca['picks']) / 100:.2f})"
    if acca["status"] == "lost":
        pick = lost_pick(acca)
        needed = f"**{safe_name(pick['player_name'])}** {phrase(pick['market'], pick['line'])}"
        return f"💔 {title} −{acca['stake']}: needed {needed}"
    return f"{ICONS['void']} {title} refunded {acca['stake']}"


def still_on_line(accas: list[dict[str, Any]]) -> str | None:
    """The accas a match moved on without finishing, all on one line."""
    shown: list[str] = []
    for acca in accas:
        left = sum(pick["status"] == "open" for pick in acca["picks"])
        text = f"{acca_title(acca)} ({left} to go)"
        if len(shown) >= MAX_BETTORS or sum(map(len, shown)) + len(text) > MAX_STILL_ON:
            shown.append(f"{len(accas) - len(shown)} more")
            break
        shown.append(text)
    return f"🎟️ Still on: {', '.join(shown)}" if shown else None


def bets_text(bets: list[dict[str, Any]], accas: list[dict[str, Any]] | None = None, match_id: str = "") -> str | None:
    """A match's settled bets, or None when there's nothing to say.

    First the accas it finished, so a long list can't hide them, then a line for each thing that was bet on, wins first.
    The last lines are never cut: the accas it moved on, and who collects the lost stakes. An acca that was already over
    because of another match is left out.
    """
    order = list(ICONS)
    finished = sorted((acca for acca in accas or [] if acca["status"] in ICONS and acca["match_id"] == match_id),
                      key=lambda acca: order.index(acca["status"]))
    groups: dict[tuple[Any, ...], list[dict[str, Any]]] = {}
    for bet in sorted(bets, key=lambda bet: order.index(bet["status"])):
        groups.setdefault((bet["status"], bet["player_id"], bet["market"], bet["line"]), []).append(bet)
    entries = [(acca_result(acca), 1) for acca in finished] + [(result_line(group), len(group)) for group in groups.values()]
    last = [line for line in (
        still_on_line([acca for acca in accas or [] if acca["status"] in ("open", "cashing")]),
        collected_line(bets + [lost_pick(acca) for acca in finished if acca["status"] == "lost"])) if line]
    if not entries and not last:
        return None
    lines, length = ["🎲 **Bets**"], sum(map(len, last))
    for index, (line, _) in enumerate(entries):
        length += len(line)
        if index >= MAX_LINES or length > MAX_CHARS:
            lines.append(f"…and {sum(count for _, count in entries[index:])} more")
            break
        lines.append(line)
    return "\n".join(lines + last)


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

    def results(bets: list[dict[str, Any]]) -> list[tuple[int, str, str | None]]:
        found: list[tuple[int, str, str | None]] = []
        for bet in bets:
            placed = parse_time(bet["placed_at"])
            if bet["status"] != "open" or placed is None or placed >= started or played_between(bet["player_id"], placed):
                continue
            puuid = accounts[bet["player_id"]]
            found.append((bet["id"], grade(bet["market"], bet["line"], match_facts(rows[puuid], document, puuid)), match_id))
        return found

    bets = results(store.match_bets(match_id, accounts))
    picks = []
    for acca in store.live_accas():
        asked = parse_time(acca["cash_at"])
        if asked is None or started <= asked:  # a cash out only stops games that start after it
            picks += results([{**pick, "placed_at": acca["placed_at"]} for pick in acca["picks"]
                              if pick["player_id"] in accounts])
    if bets or picks:
        store.settle(bets, picks)
    settled = [bet for bet in store.match_bets(match_id, ()) if bet["match_id"] == match_id]
    accas = store.match_accas(match_id)
    if not settled and not accas:
        return None
    names = {user: person["name"] for user, person in store.standings().items()}

    def named(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
        return [{**item, "bettor": names.get(item["discord_id"], "Someone")} for item in items]

    return bets_text(named(settled), named(accas), match_id)

"""Round-by-round results and sides from HenrikDev match details.

Sides: in VALORANT the team that plants the spike is attacking, so the first half's attackers are read from the
rounds' plants; with no plants the API's convention applies (Red attacks first). Sides swap after round 12, and every
round in overtime.
"""

from __future__ import annotations

from typing import Any


def _round_number(round_data, index):
    number = round_data.get("id")
    return number if isinstance(number, int) else index


def _ordered_rounds(detail):
    rows = detail.get("rounds") or []
    return [row for _, row in sorted(enumerate(rows), key=lambda item: _round_number(item[1], item[0]))]


def round_results(detail, team_id, won, lost):
    """Whether the squad won each round, in order, or None when rounds can't be matched to the score."""
    rows = detail.get("rounds") or []
    side = str(team_id or "").casefold()
    if not side or not rows or len(rows) != won + lost:
        return None
    results = []
    for row in _ordered_rounds(detail):
        winner = str(row.get("winning_team") or "").casefold()
        if not winner:
            return None
        results.append(winner == side)
    return results if sum(results) == won else None


def round_ends(detail):
    """How each round ended, in order: 'e' elimination, 's' spike detonated, 'd' defused, 't' time ran out.

    Returns None unless every round says how it ended, so the strip never shows a partial picture.
    """
    ends = []
    for row in _ordered_rounds(detail):
        result = str(row.get("result") or row.get("end_type") or "").casefold()
        if "defus" in result:
            ends.append("d")
        elif "detonat" in result or "exploded" in result:
            ends.append("s")
        elif "elim" in result:
            ends.append("e")
        elif "time" in result or "timer" in result:
            ends.append("t")
        else:
            return None
    return ends or None


def _planting_team(round_data: dict[str, Any]) -> str | None:
    plant = round_data.get("plant")
    player = plant.get("player") if isinstance(plant, dict) else None
    team = str(player.get("team") or "").strip().capitalize() if isinstance(player, dict) else ""
    return team if team in ("Red", "Blue") else None


def find_first_attackers(rounds: list[dict[str, Any]]) -> str:
    """The team that attacked in the first half: whoever planted in rounds 1-12 (or, flipped, 13-24), else Red."""
    votes = {"Red": 0, "Blue": 0}
    for index, row in enumerate(rounds[:24]):
        planter = _planting_team(row)
        if planter:
            votes[planter if index < 12 else "Blue" if planter == "Red" else "Red"] += 1
    return "Blue" if votes["Blue"] > votes["Red"] else "Red"


def attacking_team(index: int, first_attackers: str) -> str:
    """The attacking team in round ``index`` (0-based): swapped after 12 rounds, and every overtime round."""
    other = "Blue" if first_attackers == "Red" else "Red"
    if index < 12:
        return first_attackers
    if index < 24:
        return other
    return first_attackers if (index - 24) % 2 == 0 else other

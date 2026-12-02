"""Round-by-round results from HenrikDev match details."""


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

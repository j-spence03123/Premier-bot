"""Premier statistics over stored match documents. Pure functions: everything here is worked out from the documents
built by website/premier_build.py, so the numbers on the site and the facts given to the AI are the same.

Every aggregate carries its sample size, and nothing here calls a composition or agent "best" on fewer than
``MIN_SAMPLE`` matches.
"""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from collections.abc import Iterable, Sequence
from typing import Any

Doc = dict[str, Any]
MIN_SAMPLE = 3  # matches before a composition, agent or map trend is presented as a pattern
PISTOL_ROUNDS = (1, 13)


def pct(part: int | float, whole: int | float) -> int | None:
    return round(100 * part / whole) if whole else None


def record(docs: Sequence[Doc]) -> dict[str, Any]:
    """W-L-D, rounds won and lost, and the results newest first (``docs`` newest first)."""
    wins = sum(doc["result"] == "win" for doc in docs)
    losses = sum(doc["result"] == "loss" for doc in docs)
    won = sum(doc["score"]["us"] or 0 for doc in docs)
    lost = sum(doc["score"]["them"] or 0 for doc in docs)
    return {"matches": len(docs), "wins": wins, "losses": losses, "draws": len(docs) - wins - losses,
            "rounds_won": won, "rounds_lost": lost, "round_diff": won - lost, "win_rate": pct(wins, len(docs)),
            "results": [doc["result"] for doc in docs]}


def side_rates(docs: Iterable[Doc]) -> dict[str, dict[str, Any]]:
    """Rounds won on attack and on defence, from matches with round data."""
    sides = {"attack": [0, 0], "defence": [0, 0]}
    for doc in docs:
        for row in doc.get("rounds") or []:
            if row.get("won") is None or row.get("side") not in sides:
                continue
            sides[row["side"]][1] += 1
            sides[row["side"]][0] += bool(row["won"])
    return {side: {"won": won, "played": played, "rate": pct(won, played)} for side, (won, played) in sides.items()}


def pistols(docs: Iterable[Doc]) -> dict[str, Any]:
    """Pistol rounds won, and how often a won pistol was followed by winning the next round (conversion)."""
    won = played = converted = 0
    for doc in docs:
        rounds = {row["n"]: row for row in doc.get("rounds") or []}
        for number in PISTOL_ROUNDS:
            row = rounds.get(number)
            if not row or row.get("won") is None:
                continue
            played += 1
            if row["won"]:
                won += 1
                after = rounds.get(number + 1)
                converted += bool(after and after.get("won"))
    return {"won": won, "played": played, "rate": pct(won, played), "converted": converted,
            "conversion": pct(converted, won)}


def squad_agents(doc: Doc) -> list[str]:
    return sorted(line["agent"] for line in doc["players"] if line["team"] == "us" and line.get("agent"))


def compositions(docs: Iterable[Doc]) -> list[dict[str, Any]]:
    """Each five-agent composition the squad played, most played first, with its record."""
    found: dict[tuple[str, ...], dict[str, Any]] = {}
    for doc in docs:
        agents = squad_agents(doc)
        if len(agents) != 5:
            continue
        entry = found.setdefault(tuple(agents), {"agents": agents, "games": 0, "wins": 0, "losses": 0, "draws": 0})
        entry["games"] += 1
        entry["wins" if doc["result"] == "win" else "losses" if doc["result"] == "loss" else "draws"] += 1
    rows = list(found.values())
    for row in rows:
        row["win_rate"] = pct(row["wins"], row["games"])
        row["enough"] = row["games"] >= MIN_SAMPLE
    return sorted(rows, key=lambda row: (-row["games"], -(row["win_rate"] or 0), row["agents"]))


def best_composition(docs: Sequence[Doc]) -> dict[str, Any] | None:
    """The composition with the best record over at least MIN_SAMPLE games; else the most played, marked as a small
    sample so the page never presents it as proven."""
    rows = compositions(docs)
    if not rows:
        return None
    proven = [row for row in rows if row["enough"]]
    if proven:
        return max(proven, key=lambda row: (row["win_rate"] or 0, row["games"]))
    return rows[0]


def agent_frequency(docs: Sequence[Doc]) -> list[dict[str, Any]]:
    """How often the squad picked each agent, with the record in those games."""
    games: Counter[str] = Counter()
    wins: Counter[str] = Counter()
    ids: dict[str, str | None] = {}
    for doc in docs:
        for line in doc["players"]:
            if line["team"] == "us" and line.get("agent"):
                games[line["agent"]] += 1
                wins[line["agent"]] += doc["result"] == "win"
                ids.setdefault(line["agent"], line.get("agent_id"))
    return [{"agent": agent, "agent_id": ids[agent], "games": count, "wins": wins[agent],
             "pick_rate": pct(count, len(docs)), "win_rate": pct(wins[agent], count)}
            for agent, count in sorted(games.items(), key=lambda item: (-item[1], item[0]))]


def map_table(docs: Sequence[Doc]) -> list[dict[str, Any]]:
    """Per-map record and side split, newest matches first in each."""
    by_map: dict[str, list[Doc]] = {}
    for doc in docs:
        by_map.setdefault(doc["map_name"], []).append(doc)
    rows = []
    for name, games in by_map.items():
        rows.append({"map": name, "map_id": next((doc["map_id"] for doc in games if doc.get("map_id")), None),
                     **record(games), "sides": side_rates(games), "last_played": games[0]["started_at"]})
    return rows


def blank_totals() -> dict[str, Any]:
    return {"matches": 0, "wins": 0, "losses": 0, "draws": 0, "k": 0, "d": 0, "a": 0, "score": 0, "damage": 0,
            "rounds": 0, "kast_rounds": 0, "kast_known": 0, "fk": 0, "fd": 0, "clutches": 0, "clutches_played": 0,
            "hs_sum": 0, "hs_games": 0, "multi": Counter()}


def add_line(totals: dict[str, Any], line: dict[str, Any], result: str) -> None:
    totals["matches"] += 1
    totals["wins" if result == "win" else "losses" if result == "loss" else "draws"] += 1
    for key in ("k", "d", "a", "score", "damage", "rounds", "fk", "fd", "clutches", "clutches_played"):
        totals[key] += line.get(key) or 0
    if line.get("kast") is not None:
        totals["kast_rounds"] += line.get("kast_rounds") or 0
        totals["kast_known"] += line.get("rounds") or 0
    if line.get("hs") is not None:
        totals["hs_sum"] += line["hs"]
        totals["hs_games"] += 1
    totals["multi"].update(line.get("multi") or {})


def finish_totals(totals: dict[str, Any]) -> dict[str, Any]:
    rounds = totals["rounds"]
    return {
        "matches": totals["matches"], "wins": totals["wins"], "losses": totals["losses"], "draws": totals["draws"],
        "rounds": rounds, "kills": totals["k"], "deaths": totals["d"], "assists": totals["a"],
        "acs": round(totals["score"] / rounds) if rounds else None,
        "adr": round(totals["damage"] / rounds) if rounds else None,
        "kd": round(totals["k"] / totals["d"], 2) if totals["d"] else (float(totals["k"]) if totals["k"] else None),
        "kast": pct(totals["kast_rounds"], totals["kast_known"]),
        "fk": totals["fk"], "fd": totals["fd"], "opening": pct(totals["fk"], totals["fk"] + totals["fd"]),
        "clutches": totals["clutches"], "clutches_played": totals["clutches_played"],
        "clutch_rate": pct(totals["clutches"], totals["clutches_played"]),
        "hs": round(totals["hs_sum"] / totals["hs_games"]) if totals["hs_games"] else None,
        "multi": dict(totals["multi"]),
    }


def player_lines(docs: Iterable[Doc], puuids: set[str]) -> list[tuple[Doc, dict[str, Any]]]:
    """(match, line) for each match one of ``puuids`` played for the squad, in the order given."""
    found = []
    for doc in docs:
        line = next((line for line in doc["players"] if line["team"] == "us" and line["puuid"] in puuids), None)
        if line:
            found.append((doc, line))
    return found


def player_totals(pairs: Sequence[tuple[Doc, dict[str, Any]]]) -> dict[str, Any]:
    totals = blank_totals()
    for doc, line in pairs:
        add_line(totals, line, doc["result"])
    return finish_totals(totals)


def team_insight_facts(docs: Sequence[Doc]) -> dict[str, Any]:
    """The factual summary insights are written from."""
    sides = side_rates(docs)
    return {"record": {key: value for key, value in record(docs).items() if key != "results"}, "sides": sides,
            "pistols": pistols(docs)}


def deterministic_team_insight(facts: dict[str, Any], subject: str = "") -> str | None:
    """A plain-statistics insight, used whenever no AI text is cached for the same facts."""
    sides = facts.get("sides") or {}
    attack, defence = sides.get("attack") or {}, sides.get("defence") or {}
    games = (facts.get("record") or {}).get("matches") or 0
    if not games:
        return None
    where = f" on {subject}" if subject else ""
    if attack.get("rate") is not None and defence.get("rate") is not None and attack["played"] and defence["played"]:
        if attack["rate"] == defence["rate"]:
            text = f"Attack and defence are level{where}: {attack['rate']}% of rounds won on each side."
        else:
            strong, weak = ("defence", "attack") if defence["rate"] > attack["rate"] else ("attack", "defence")
            text = (f"{strong.capitalize()} is your stronger half{where}. You won {sides[strong]['rate']}% of rounds "
                    f"on {strong} and {sides[weak]['rate']}% on {weak}.")
    else:
        record_ = facts["record"]
        text = f"{record_['wins']}W {record_['losses']}L{where}."
    if games < MIN_SAMPLE:
        text += f" Based on {games} match{'es' if games != 1 else ''}, so treat it as an early read."
    return text


def facts_hash(facts: Any) -> str:
    return hashlib.sha256(json.dumps(facts, sort_keys=True, default=str).encode()).hexdigest()[:16]


def turning_points(doc: Doc) -> list[str]:
    """Streaks of three or more rounds that swung the match, and pistol results, as short sentences."""
    rounds = doc.get("rounds") or []
    points = []
    run: list[dict[str, Any]] = []
    for row in rounds + [{"won": None, "n": 0}]:
        if run and row.get("won") == run[-1]["won"]:
            run.append(row)
            continue
        if len(run) >= 3 and run[0]["won"] is not None:
            verb = "Won" if run[0]["won"] else "Lost"
            points.append(f"{verb} {len(run)} rounds in a row (rounds {run[0]['n']}–{run[-1]['n']}).")
        run = [row] if row.get("won") is not None else []
    for number in PISTOL_ROUNDS:
        row = next((item for item in rounds if item["n"] == number), None)
        if row and row.get("won") is not None:
            half = "first" if number == 1 else "second"
            points.append(f"{'Won' if row['won'] else 'Lost'} the {half}-half pistol round.")
    return points[:6]


def economy_summary(doc: Doc) -> list[dict[str, Any]]:
    """Rounds won and played by the squad's buy type, when the match has loadout values."""
    found: dict[str, list[int]] = {}
    for row in doc.get("rounds") or []:
        buy = "pistol" if row["n"] in PISTOL_ROUNDS else row.get("buy")
        if not buy or row.get("won") is None:
            continue
        entry = found.setdefault(buy, [0, 0])
        entry[0] += bool(row["won"])
        entry[1] += 1
    order = ("pistol", "eco", "semi-eco", "semi-buy", "full")
    return [{"buy": buy, "won": found[buy][0], "played": found[buy][1], "rate": pct(*found[buy])}
            for buy in order if buy in found]

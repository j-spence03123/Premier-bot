"""Structured Premier scouting for the website, built on the same requests and cache entries as ``/scout``.

The team lookup, Premier season list, each season's team history and each match detail are saved under the keys
``/scout`` uses (``scout-history:...`` and ``scoutmatch:...``), so a team scouted on Discord costs the website nothing
and the other way round. Every real request counts against a :class:`~services.site_sync.RequestBudget`; when it
runs out the report is marked partial and the next request carries on from the cache.
"""

from __future__ import annotations

import logging
from collections import Counter
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any
from urllib.parse import quote

from services.errors import is_unexpected
from services.valorant_api import is_not_found
from utils.formatting import parse_time
from utils.premier_seasons import extract_premier_seasons
from website import premier_stats as stats
from website.premier_build import parse_premier_detail, parse_team

if TYPE_CHECKING:
    from services.site_sync import SiteSync

logger = logging.getLogger(__name__)

SCOUT_SEASONS = 2       # the current Premier season and the one before
MAX_DETAILS = 12        # newest matches looked at per report
LINEUP_SIZE = 5


class OutOfBudget(RuntimeError):
    """This sync has no HenrikDev requests left for scouting."""


def _iso(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


async def scout_team(sync: SiteSync, name: str, tag: str, now: datetime) -> dict[str, Any]:
    """A scouting report for one Premier team: who they are, recent results, map record and likely lineup."""
    app = sync.app
    region = app.settings.affinity
    partial = False

    async def cached(key: str, ttl: float | None, fetch: Any) -> Any:
        async def paid() -> Any:
            if not sync.budget.take():
                raise OutOfBudget
            await sync.pacer.wait()
            return await fetch()
        return await app.cache.get(key, ttl, paid)

    team_path = f"/valorant/v1/premier/{quote(name)}/{quote(tag)}"
    team_v2 = f"/valorant/v2/premier/teams/{region}/{quote(name)}/{quote(tag)}"
    team_raw = await sync.get(team_path, 86400, ttl=86400)  # v1 first: v2 leaves out the standing
    if not isinstance(team_raw, dict):
        team_raw = await sync.get(team_v2, 86400, ttl=86400)
    team = parse_team(team_raw)
    if team is None:
        raise LookupError(f"No Premier team called {name}#{tag} was found")
    seasons = extract_premier_seasons(await sync.get(f"/valorant/v1/premier/seasons/{region}", 86400, ttl=86400))
    history: dict[str, dict[str, Any]] = {}
    for season in seasons[:SCOUT_SEASONS]:
        key = f"scout-history:{region}:{name.casefold()}#{tag.casefold()}:{season['id']}"

        async def fetch_history(season_id: str = season["id"]) -> Any:
            try:
                data = await app.api.get(team_path + "/history", season=season_id)
            except Exception as exc:
                if is_not_found(exc):
                    return []
                raise
            return data.get("league_matches", []) if isinstance(data, dict) else data

        try:
            items = await cached(key, 86400, fetch_history)
        except OutOfBudget:
            partial = True
            continue
        except Exception as exc:
            logger.warning("Scouting history unavailable for %s#%s: %s", name, tag, exc, exc_info=is_unexpected(exc))
            partial = True
            continue
        for item in items if isinstance(items, list) else []:
            match_id = str((item or {}).get("id") or "").lower() if isinstance(item, dict) else ""
            started = parse_time(item.get("started_at")) if match_id else None
            if match_id and started:
                history.setdefault(match_id, {"match_id": match_id, "started_at": _iso(started)})
    members = {member["puuid"] for member in team["members"] if member.get("puuid")}
    docs = []
    for entry in sorted(history.values(), key=lambda item: item["started_at"], reverse=True)[:MAX_DETAILS]:
        try:
            detail = await cached(f"scoutmatch:{entry['match_id']}", None,
                                  lambda match_id=entry["match_id"]: app.history.match_detail(match_id))
        except OutOfBudget:
            partial = True
            break
        except Exception as exc:
            logger.warning("Scouting match %s unavailable: %s", entry["match_id"], exc, exc_info=is_unexpected(exc))
            continue
        doc = parse_premier_detail(detail, team=team, squad=frozenset(members))
        if doc:
            docs.append(doc)
    docs.sort(key=lambda doc: doc["started_at"], reverse=True)
    return build_report(team, docs, now, partial=partial, matches_known=len(history))


def build_report(team: dict[str, Any], docs: list[dict[str, Any]], now: datetime, *, partial: bool,
                 matches_known: int) -> dict[str, Any]:
    """The report the website shows: facts from the matches looked at, and a predicted lineup marked as such."""
    players: dict[str, dict[str, Any]] = {}
    for doc in docs:
        for line in doc["players"]:
            if line["team"] != "us":
                continue
            entry = players.setdefault(line["puuid"], {"name": line["name"], "tag": line["tag"], "puuid": line["puuid"],
                                                       "agents": Counter(), "agent_ids": {}, "totals": stats.blank_totals()})
            stats.add_line(entry["totals"], line, doc["result"])
            if line.get("agent"):
                entry["agents"][line["agent"]] += 1
                entry["agent_ids"][line["agent"]] = line.get("agent_id")
    roster = []
    for entry in players.values():
        totals = stats.finish_totals(entry["totals"])
        main = entry["agents"].most_common(1)[0][0] if entry["agents"] else None
        roster.append({"name": entry["name"], "tag": entry["tag"], "games": totals["matches"], "acs": totals["acs"],
                       "kd": totals["kd"], "agent": main, "agent_id": entry["agent_ids"].get(main) if main else None,
                       "agents": [{"agent": agent, "games": count} for agent, count in entry["agents"].most_common(4)]})
    roster.sort(key=lambda row: (-row["games"], -(row["acs"] or 0)))
    maps = sorted(stats.map_table(docs), key=lambda row: (-row["matches"], row["map"]))
    return {
        "team": {key: team.get(key) for key in ("id", "name", "tag", "division", "division_name", "conference", "region",
                                                "points", "wins", "losses", "icon")},
        "fetched_at": _iso(now), "partial": partial, "matches_known": matches_known, "sample": len(docs),
        "record": {key: value for key, value in stats.record(docs).items() if key != "results"},
        "form": [doc["result"] for doc in docs[:5]],
        "maps": [{"map": row["map"], "map_id": row["map_id"], "games": row["matches"], "wins": row["wins"],
                  "losses": row["losses"], "win_rate": row["win_rate"]} for row in maps],
        "likely_lineup": roster[:LINEUP_SIZE], "others": roster[LINEUP_SIZE:LINEUP_SIZE + 5],
        "agents": stats.agent_frequency(docs)[:10],
        "matches": [{"match_id": doc["match_id"], "started_at": doc["started_at"], "map": doc["map_name"],
                     "map_id": doc["map_id"], "result": doc["result"], "score": doc["score"],
                     "opponent": {"name": doc["opponent"]["name"], "tag": doc["opponent"]["tag"]}} for doc in docs[:10]],
        "sides": stats.side_rates(docs),
    }

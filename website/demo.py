"""Synthetic demo data for reviewing the website without credentials.

Every player, Riot ID and match here is made up (all Riot tags are DEMO, opponents are generated) and the
site shows a "synthetic data" banner. The data goes through the real website sync: fake HenrikDev responses
and a fake Discord server are handed to ``SiteSync``, which publishes them exactly as it would real ones.
"""

from __future__ import annotations

import asyncio
import random
import shutil
import uuid
from collections import Counter
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from functools import partial
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast
from urllib.parse import unquote

import discord

from services.site_sync import RequestBudget, SiteSync
from services.valorant_api import ValorantAPIError
from website.demo_premier import (
    AGENT_TABLE,
    PREMIER_MAPS,
    ROLE_IDS,
    TEAM_ID,
    TEAM_NAME,
    TEAM_TAG,
    PremierWorld,
    seed_state,
    write_files,
)
from website.gambling_odds import acca_odds
from website.gambling_state import GAMBLING_DB_NAME, GamblingStore
from website.premier_state import STATE_DB_NAME, PremierState
from website.store import SiteStore
from website.vod_state import VOD_DB_NAME, VodStore

SEED = 20261210
GUILD_ID = "1"
TIER_SET = "03621f52-342b-cf4e-4f86-9350a49c6d04"
AGENTS = {
    "Jett": "add6443a-41bd-e414-f6ad-e58d267f4e95", "Raze": "f94c3b30-42be-e959-889c-5aa313dba261",
    "Sova": "320b2a48-4d9b-a075-30f1-1f93a9b638fa", "Sage": "569fdd95-4d10-43ab-ca70-79becc718b46",
    "Omen": "8e253930-4c05-31dd-1b6c-968525494517", "Killjoy": "1e58de9c-4950-5125-93e9-a0aee9f98746",
    "Fade": "dade69b4-4f5a-8528-247b-219e5a1facd6", "Clove": "1dbf2edd-4729-0984-3115-daa5eed44993",
    "Neon": "bb2a4828-46eb-8cd1-e765-15848195d751", "Viper": "707eab51-4836-f488-046a-cda6bf494859",
    "Breach": "5f8d3a7f-467b-97f3-062c-13acf203c006", "Cypher": "117ed9e3-49f3-6512-3ccf-0cada7e3823b",
    "Reyna": "a3bfb853-43b2-7238-a4f1-ad90e9e46bcc", "Skye": "6f2a04ca-43e0-be17-7f36-b3908627744d",
}
MAPS = {
    "Abyss": "224b0a95-48b9-f703-1bd8-67aca101a61f", "Bind": "2c9d57ec-4431-9c5e-2939-8f9ef6dd5cba",
    "Corrode": "1c18ab1f-420d-0d8b-71d0-77ad3c439115", "Haven": "2bee0dc9-4ffe-519b-1cbd-7fbe763a6047",
    "Lotus": "2fe4ed3a-450a-948b-6d6b-e89a78e680a9", "Summit": "756da597-416b-c0f2-f47b-afbdf28670bc",
    "Sunset": "92584fbe-486a-b1b2-9faa-39b0f486b498",
}
# Discord ID, display name, then accounts: (Riot name, skill, starting RR rating, favourite agents). The first
# account is the main. "has_puuid" False is an older registration saved before PUUIDs were recorded.
MEMBERS: list[dict[str, Any]] = [
    {"id": "1001", "name": "Ash", "accounts": [("AshDemo", 1.25, 1745, ["Jett", "Raze", "Neon"]),
                                              ("AshSmurfDemo", 0.85, 1150, ["Sage", "Killjoy"])]},
    {"id": "1002", "name": "Bramble", "accounts": [("BrambleDemo", 1.05, 1620, ["Sova", "Fade"])]},
    {"id": "1003", "name": "Cinder", "accounts": [("CinderDemo", 0.95, 1580, ["Omen", "Clove", "Viper"]),
                                                 ("CinderAltDemo", 1.15, 1310, ["Reyna"]),
                                                 ("CinderThirdDemo", 0.9, 980, ["Breach"])]},
    {"id": "1004", "name": "Dusk", "accounts": [("DuskDemo", 0.8, 1440, ["Killjoy", "Cypher"])], "has_puuid": False},
    {"id": "1005", "name": "Ember", "accounts": [("EmberDemo", 1.1, 1690, ["Skye", "Breach", "Fade"])],
     "rank_unavailable": True},
    {"id": "1006", "name": "Flint", "accounts": [("FlintDemo", 1.0, 1500, ["Viper", "Omen"])]},
    # Registered, but no longer in the server: the website must not list them.
    {"id": "1099", "name": "Gone", "accounts": [("GoneDemo", 1.0, 1400, ["Sage"])], "left_server": True},
    # Night Shift's other Premier players (website/demo_premier.py). They play no generated competitive games, so
    # the rest of the demo stays as it was.
    {"id": "1007", "name": "Vale", "accounts": [("ValeDemo", 1.0, 1560, ["Killjoy", "Cypher"])], "premier_only": True},
    {"id": "1008", "name": "Rune", "accounts": [("RuneDemo", 0.95, 1490, ["KAY/O", "Fade"])], "premier_only": True},
    {"id": "1009", "name": "Moss", "accounts": [("MossDemo", 0.92, 1410, ["Viper", "Harbor"])], "premier_only": True},
    {"id": "1010", "name": "Pip", "accounts": [("PipDemo", 1.0, 1530, ["Neon", "Raze"])], "premier_only": True},
]
ADMINS = {"1001"}  # the demo viewer manages the Premier team, as a server administrator would
OPPONENT_NAMES = ("Quartz", "Halcyon", "Mirage", "Ruckus", "Static", "Tundra", "Vesper", "Wraith", "Zephyr", "Orbit",
                  "Pylon", "Kestrel", "Lumen", "Nyx", "Basalt", "Cobalt", "Drift", "Fable", "Gale", "Ivory")
ROUND_ENDS = ("Elimination", "Elimination", "Elimination", "Bomb detonated", "Bomb defused", "Round timer expired")


def _puuid(name: str) -> str:
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"clutchboard-demo/{name}"))


def _split(total: int, weights: list[int]) -> list[int]:
    """``total`` shared out in proportion to ``weights``, in whole numbers that add up to it."""
    whole = sum(weights)
    shares = [total * weight / whole for weight in weights]
    parts = [int(share) for share in shares]
    for index in sorted(range(len(weights)), key=lambda i: shares[i] - parts[i], reverse=True)[:total - sum(parts)]:
        parts[index] += 1
    return parts


def _tier(elo: int) -> int:
    return max(3, min(27, elo // 100))


def _tier_name(tier: int) -> str:
    from website.views import tier_name
    return tier_name(tier) or "Unrated"


class DemoWorld:
    """Fake matches, ranks and RR histories for the demo accounts, shaped like HenrikDev's responses."""

    def __init__(self, now: datetime, seed: int = SEED):
        self.now = now
        rng = random.Random(seed)
        self.accounts: dict[str, dict[str, Any]] = {}
        for member in MEMBERS:
            for index, (name, skill, elo, agents) in enumerate(member["accounts"]):
                self.accounts[name.casefold()] = {
                    "name": name, "tag": "DEMO", "puuid": _puuid(name), "skill": skill, "elo": elo, "agents": agents,
                    "member": member, "main": index == 0, "matches": [], "points": [],
                }
        self.details: dict[str, dict[str, Any]] = {}
        playing = [member for member in MEMBERS if not member.get("left_server") and not member.get("premier_only")]
        start = now - timedelta(days=24)
        moment = start
        number = 0
        while moment < now - timedelta(hours=2):
            number += 1
            session_games = rng.randint(1, 4)
            squad_members = rng.sample(playing, rng.choice((2, 2, 3, 3, 4, 5)))
            for _ in range(session_games):
                lineup = []
                for member in squad_members:
                    names = [name for name, *_ in member["accounts"]]
                    use_smurf = len(names) > 1 and rng.random() < 0.3
                    lineup.append(self.accounts[(rng.choice(names[1:]) if use_smurf else names[0]).casefold()])
                self._play(rng, lineup, moment, number)
                moment += timedelta(minutes=rng.randint(38, 52))
            moment += timedelta(hours=rng.randint(9, 30))
        # Ember's old games are on another account; Gone also played (before leaving the server).
        self._play(rng, [self.accounts["gonedemo"], self.accounts["flintdemo"]], start - timedelta(days=2), 0)

    def _play(self, rng: random.Random, lineup: list[dict[str, Any]], started: datetime, number: int) -> None:
        match_id = str(uuid.UUID(int=rng.getrandbits(128)))
        map_name = rng.choice(list(MAPS))
        side = rng.choice(("Red", "Blue"))
        enemy = "Blue" if side == "Red" else "Red"
        strength = sum(account["skill"] for account in lineup) / len(lineup)
        won = rng.random() < 0.38 + 0.2 * strength
        loser_rounds = rng.choice((3, 5, 6, 7, 8, 9, 9, 10, 11, 11, 12))
        winner_rounds = 13 if loser_rounds < 12 else 14
        ours, theirs = (winner_rounds, loser_rounds) if won else (loser_rounds, winner_rounds)
        rounds_total = ours + theirs
        fillers = rng.sample(OPPONENT_NAMES, 10 - len(lineup))
        players = []
        used_agents: set[str] = set()
        for account in lineup:
            agent = next((name for name in account["agents"] if name not in used_agents), None) or \
                rng.choice([name for name in AGENTS if name not in used_agents])
            used_agents.add(agent)
            players.append(self._player(rng, account["name"], "DEMO", account["puuid"], side, agent, account["skill"],
                                        rounds_total, _tier(account["elo"])))
        for index, name in enumerate(fillers):
            team = side if index < 5 - len(lineup) else enemy
            agent = rng.choice([agent for agent in AGENTS if agent not in used_agents] or list(AGENTS))
            if team == side:
                used_agents.add(agent)
            players.append(self._player(rng, name, f"R{rng.randint(10, 99)}", _puuid(f"{name}-{match_id}"), team, agent,
                                        rng.uniform(0.75, 1.2), rounds_total, rng.randint(12, 19)))
        winners = [side] * ours + [enemy] * theirs
        rng.shuffle(winners)
        rounds, kills = [], []
        for index, winner in enumerate(winners):
            end = rng.choice(ROUND_ENDS)
            rounds.append({"id": index, "winning_team": winner, "result": end})
            killer = rng.choice([p for p in players if p["team_id"] == winner])
            victim = rng.choice([p for p in players if p["team_id"] != winner])
            kills.append({"round": index, "time_in_round_in_ms": rng.randint(8000, 40000),
                          "killer": {"puuid": killer["puuid"]}, "victim": {"puuid": victim["puuid"]}})
            if rng.random() < 0.12:  # now and then a multi-kill, so the 3K / 4K / ACE tags show up
                others = [p for p in players if p["team_id"] != winner and p is not victim]
                for extra in rng.sample(others, rng.choice((2, 2, 3, 4))):
                    kills.append({"round": index, "time_in_round_in_ms": rng.randint(41000, 90000),
                                  "killer": {"puuid": killer["puuid"]}, "victim": {"puuid": extra["puuid"]}})
        self._round_stats(match_id, players, rounds, kills)
        detail: dict[str, Any] = {
            "metadata": {"match_id": match_id, "started_at": started.isoformat().replace("+00:00", "Z"),
                         "map": {"id": MAPS[map_name], "name": map_name}, "game_length_in_ms": rounds_total * 105_000,
                         "queue": {"id": "competitive", "name": "Competitive"}, "region": "eu"},
            "players": players, "rounds": rounds, "kills": kills,
            "teams": [{"team_id": side, "won": won, "rounds": {"won": ours, "lost": theirs}},
                      {"team_id": enemy, "won": not won, "rounds": {"won": theirs, "lost": ours}}],
        }
        if number % 7 != 3:  # some matches never get a scoreboard, to show how the site copes
            self.details[match_id] = detail
        for account in lineup:
            player = next(p for p in players if p["puuid"] == account["puuid"])
            stats = player["stats"]
            account["matches"].append({
                "meta": {"id": match_id, "map": {"id": MAPS[map_name], "name": map_name}, "mode": "Competitive",
                         "started_at": detail["metadata"]["started_at"], "region": "eu"},
                "stats": {"puuid": account["puuid"], "team": side, "character": player["agent"],
                          "tier": player["tier"]["id"], "score": stats["score"], "kills": stats["kills"],
                          "deaths": stats["deaths"], "assists": stats["assists"],
                          "shots": {"head": stats["headshots"], "body": stats["bodyshots"], "leg": stats["legshots"]},
                          "damage": {"made": stats["damage"]["dealt"], "received": stats["damage"]["received"]}},
                "teams": {side.lower(): ours, enemy.lower(): theirs},
            })
            change = rng.randint(14, 24) if won else -rng.randint(10, 21)
            account["elo"] = max(300, account["elo"] + change)
            tier = _tier(account["elo"])
            account["points"].append({"match_id": match_id, "date": started + timedelta(minutes=40), "elo": account["elo"],
                                      "tier": tier, "rr": account["elo"] - tier * 100 if tier < 27 else account["elo"] - 2700,
                                      "change": change})

    @staticmethod
    def _round_stats(match_id: str, players: list[dict[str, Any]], rounds: list[dict[str, Any]],
                     kills: list[dict[str, Any]]) -> None:
        """Round-by-round stats, and the rest of each player's kills and assists, so the site can split the
        scoreboard by half. A generator of its own, seeded from the match, keeps the rest of the demo the same."""
        rng = random.Random(match_id)
        count = len(rounds)
        made = Counter(kill["killer"]["puuid"] for kill in kills)
        died = Counter(kill["victim"]["puuid"] for kill in kills)
        for player in players:
            enemies = [other for other in players if other["team_id"] != player["team_id"]]
            for _ in range(max(0, player["stats"]["kills"] - made[player["puuid"]])):
                victim = rng.choice([other for other in enemies if died[other["puuid"]] < other["stats"]["deaths"]]
                                    or enemies)
                died[victim["puuid"]] += 1
                kills.append({"round": rng.randrange(count), "time_in_round_in_ms": rng.randint(41000, 100000),
                              "killer": {"puuid": player["puuid"]}, "victim": {"puuid": victim["puuid"]}})
        for player in players:
            assisted = [kill for kill in kills if kill["killer"]["puuid"] != player["puuid"]
                        and any(other["puuid"] == kill["killer"]["puuid"] and other["team_id"] == player["team_id"]
                                for other in players)]
            for kill in rng.sample(assisted, min(len(assisted), player["stats"]["assists"])):
                kill.setdefault("assistants", []).append({"puuid": player["puuid"]})
        by_round = Counter((kill["round"], kill["killer"]["puuid"]) for kill in kills)
        entries: list[list[dict[str, Any]]] = [[] for _ in range(count)]
        for player in players:
            weights = [1 + 3 * by_round[(index, player["puuid"])] for index in range(count)]
            stats = player["stats"]
            parts = {key: _split(stats[key], weights) for key in ("score", "headshots", "bodyshots", "legshots")}
            damage = _split(stats["damage"]["dealt"], weights)
            enemies = [other for other in players if other["team_id"] != player["team_id"]]
            for index in range(count):
                entries[index].append({
                    "player": {"puuid": player["puuid"]}, "stats": {key: part[index] for key, part in parts.items()},
                    "damage_events": [{"player": {"puuid": rng.choice(enemies)["puuid"]}, "damage": damage[index]}]
                    if damage[index] else [],
                })
        for index, round_data in enumerate(rounds):
            round_data["stats"] = entries[index]

    @staticmethod
    def _player(rng: random.Random, name: str, tag: str, puuid: str, team: str, agent: str, skill: float,
                rounds: int, tier: int) -> dict[str, Any]:
        kills = max(2, round(rng.gauss(0.78 * skill, 0.18) * rounds))
        deaths = max(4, round(rng.gauss(0.74 / max(skill, 0.5), 0.12) * rounds))
        assists = max(0, round(rng.gauss(0.28, 0.1) * rounds))
        damage = round(kills * rng.uniform(128, 152) + assists * 40)
        head = max(1, round(rng.gauss(0.2 + 0.06 * skill, 0.04) * kills * 3.2))
        body = round(kills * rng.uniform(2.6, 3.6))
        return {
            "puuid": puuid, "name": name, "tag": tag, "team_id": team,
            "agent": {"id": AGENTS[agent], "name": agent}, "tier": {"id": tier, "name": _tier_name(tier)},
            "stats": {"score": round(kills * 200 + assists * 50 + damage * 0.6), "kills": kills, "deaths": deaths,
                      "assists": assists, "headshots": head, "bodyshots": body, "legshots": max(0, round(body * 0.12)),
                      "damage": {"dealt": damage, "received": round(deaths * 140)}},
            # A made-up Riot Performance Score, from the stats so it costs no draws from the generator.
            "performance": {"score": min(500, round(100 + 300 * kills / rounds + 80 * assists / rounds))},
        }

    # ---------- HenrikDev-shaped responses ----------
    def response(self, path: str, params: dict[str, Any]) -> Any:
        parts = [unquote(part) for part in path.split("/")]
        name = f"{parts[-2]}".casefold()
        account = self.accounts.get(name)
        if account is None:
            raise ValorantAPIError(404, "No such demo player")
        matches = sorted(account["matches"], key=lambda item: item["meta"]["started_at"], reverse=True)
        points = sorted(account["points"], key=lambda item: item["date"], reverse=True)
        size, page = int(params.get("size") or 10), int(params.get("page") or 1)
        if "/stored-matches/" in path:
            return matches[(page - 1) * size: page * size]
        if "/v1/mmr-history/" in path:
            return [{"match_id": p["match_id"], "date_raw": int(p["date"].timestamp()), "currenttier": p["tier"],
                     "currenttierpatched": _tier_name(p["tier"]), "ranking_in_tier": p["rr"], "elo": p["elo"],
                     "mmr_change_to_last_game": p["change"]} for p in points[:10]]
        if "/stored-mmr-history/" in path:
            return [{"match_id": p["match_id"], "date": p["date"].isoformat().replace("+00:00", "Z"),
                     "tier": {"id": p["tier"], "name": _tier_name(p["tier"])}, "rr": p["rr"], "elo": p["elo"],
                     "last_change": p["change"]} for p in points[(page - 1) * size: page * size]]
        if "/v3/mmr/" in path:
            if account["member"].get("rank_unavailable"):
                raise ValorantAPIError(503, "Demo: rank service unavailable")
            tier = _tier(account["elo"])
            peak = max([_tier(p["elo"]) for p in account["points"]] + [tier])
            return {"account": {"puuid": account["puuid"], "name": account["name"], "tag": account["tag"]},
                    "current": {"tier": {"id": tier, "name": _tier_name(tier)}, "rr": account["points"][-1]["rr"]
                                if account["points"] else 0, "elo": account["elo"],
                                "last_change": account["points"][-1]["change"] if account["points"] else 0},
                    "peak": {"tier": {"id": peak, "name": _tier_name(peak)}, "rr": 40, "season": {"short": "e11a5"}},
                    "seasonal": self.seasonal(account, tier)}
        raise ValorantAPIError(404, f"Demo has no data for {path}")

    def seasonal(self, account: dict[str, Any], tier: int) -> list[dict[str, Any]]:
        """Made-up act summaries, oldest first as HenrikDev lists them: the current act and the seven before it,
        drifting around today's rank, and for the first player an act from before Ascendant, in that act's numbers."""
        rng = random.Random(account["puuid"])
        acts = []
        if account is next(iter(self.accounts.values())):
            acts.append({"season": {"id": "demo-old", "short": "e4a3"}, "wins": 21, "games": 37,
                         "end_tier": {"id": 20, "name": "Diamond 3"}, "end_rr": 12,
                         "act_wins": [{"id": 20, "name": "Diamond 3"}, {"id": 21, "name": "Immortal 1"}]})
        for index in range(7, -1, -1):
            if index and rng.random() < 0.2:
                continue
            games = rng.randint(14, 70)
            best = max(3, min(27, tier - rng.randint(0, 4) + (index == 0)))
            end = max(3, best - rng.randint(0, 2))
            acts.append({"season": {"id": f"demo-act-{index}", "short": None}, "wins": games // 2 + rng.randint(-4, 5),
                         "games": games, "end_tier": {"id": end, "name": _tier_name(end)}, "end_rr": rng.randint(0, 99),
                         "act_wins": [{"id": number, "name": _tier_name(number)} for number in range(max(3, best - 2), best + 1)]})
        return acts

    def recaps(self, guild_id: str) -> dict[str, Any]:
        """Match feed recaps, as the bot saves them, for most of the scoreboarded matches (made up, like the rest)."""
        names = {account["puuid"]: account["member"]["name"] for account in self.accounts.values()}
        store: dict[str, Any] = {}
        for index, (match_id, detail) in enumerate(sorted(self.details.items())):
            if index % 4 == 3:  # some matches have no recap, to show how the site copes
                continue
            squad = sorted((p for p in detail["players"] if p["puuid"] in names),
                           key=lambda p: p["stats"]["score"], reverse=True)
            team = next(t for t in detail["teams"] if t["team_id"] == squad[0]["team_id"])
            us, them = team["rounds"]["won"], team["rounds"]["lost"]
            top, low = names[squad[0]["puuid"]], names[squad[-1]["puuid"]]
            map_name, kills = detail["metadata"]["map"]["name"], squad[0]["stats"]["kills"]
            if team["won"]:
                headline = f"{top} runs {map_name}"
                body = (f"@{top} dropped {kills} kills and the rest of the lobby never found an answer. "
                        f"{us}-{them}, and it was never as close as the scoreboard pretends.")
            else:
                headline = f"{map_name} goes sideways"
                body = (f"@{top} put up {kills} kills and still couldn't drag this one over the line. "
                        + (f"@{low} spent most of it on the respawn screen. " if low != top else "")
                        + f"{us}-{them}. Back to the range.")
            store[match_id] = {"started": detail["metadata"]["started_at"], "posts": {guild_id: {
                "headline": headline, "body": body, "ai": True, "tone": "no_filter",
                "posted_at": detail["metadata"]["started_at"]}}}
        return store

    def registry(self) -> dict[str, Any]:
        """accounts.json as the bot would have it."""
        registry = {}
        for member in MEMBERS:
            main, *smurfs = member["accounts"]
            entry: dict[str, Any] = {"name": main[0], "tag": "DEMO", "region": "eu",
                                     "registered_at": "2026-09-01T12:00:00+00:00"}
            if member.get("has_puuid", True):
                entry["puuid"] = _puuid(main[0])
            if smurfs:
                entry["smurfs"] = [{"name": smurf[0], "tag": "DEMO", "region": "eu", "puuid": _puuid(smurf[0]),
                                    "registered_at": "2026-10-01T12:00:00+00:00"} for smurf in smurfs]
            registry[member["id"]] = entry
        return registry


class _DemoApi:
    def __init__(self, world: DemoWorld, premier: PremierWorld | None = None):
        self.world = world
        self.premier = premier
        self.answered: set[str] = set()  # what recent() has saved, as the bot's cache would

    def response(self, path: str, params: dict[str, Any]) -> Any:
        if "/premier/" in path:
            if self.premier is None:
                raise ValorantAPIError(404, "Demo: no Premier data")
            return self.premier.response(path, params)
        return self.world.response(path, params)

    async def get(self, path: str, **params: Any) -> Any:
        return self.response(path, params)

    def recent(self, path: str, max_age: float, **params: Any) -> tuple[bool, Any]:
        return (True, self.response(path, params)) if f"{path} {params}" in self.answered else (False, None)

    def is_cached(self, path: str, **params: Any) -> bool:
        return False

    async def cached(self, path: str, ttl: Any, **params: Any) -> Any:
        data = self.response(path, params)
        self.answered.add(f"{path} {params}")
        return data


class _DemoCache:
    def peek(self, key: str) -> None:
        return None

    def is_fresh(self, key: str) -> bool:
        return False

    async def get(self, key: str, ttl: Any, fetch: Any) -> Any:
        return await fetch()


class _DemoGuild:
    name = "Demo squad (synthetic)"

    def __init__(self) -> None:
        self.members = {int(m["id"]): SimpleNamespace(display_name=m["name"], guild_permissions=SimpleNamespace(
            administrator=m["id"] in ADMINS)) for m in MEMBERS if not m.get("left_server")}

    def get_member(self, user_id: int) -> Any:
        return self.members.get(user_id)

    async def fetch_member(self, user_id: int) -> Any:
        raise discord.NotFound(cast(Any, SimpleNamespace(status=404, reason="Not Found")), "Unknown Member")


def demo_catalog() -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """The valorant-api.com catalogues the bot would have cached, for the demo's agents, ranks and maps."""
    agents = {**{name: agent_id for name, (agent_id, _, _) in AGENT_TABLE.items()}, **AGENTS}
    media = "https://media.valorant-api.com"
    return {
        "agents": {agent_id: f"{media}/agents/{agent_id}/displayicon.png" for agent_id in agents.values()},
        "agent_names": {agent_id: name for name, agent_id in agents.items()},
        "agent_roles": {agent_id: {"name": AGENT_TABLE[name][1],
                                   "icon": f"{media}/agents/roles/{ROLE_IDS[AGENT_TABLE[name][1]]}/displayicon.png"}
                        for name, agent_id in agents.items() if name in AGENT_TABLE},
        "agent_portraits": {agent_id: f"{media}/agents/{agent_id}/fullportrait.png" for agent_id in agents.values()},
        "agent_colours": {agent_id: list(AGENT_TABLE[name][2]) for name, agent_id in agents.items() if name in AGENT_TABLE},
        "tiers": {str(tier): f"{media}/competitivetiers/{TIER_SET}/{tier}/smallicon.png"
                  for tier in (0, *range(3, 28))},
    }, [{"uuid": map_id, "displayName": name, "splash": f"{media}/maps/{map_id}/splash.png",
         "listViewIcon": f"{media}/maps/{map_id}/listviewicon.png", "displayIcon": f"{media}/maps/{map_id}/displayicon.png",
         "premierBackgroundImage": f"{media}/maps/{map_id}/premierbackgroundimage.png"}
        for name, map_id in {**PREMIER_MAPS, **MAPS}.items()]


def demo_sync(world: DemoWorld, store: SiteStore, *, registry: Callable[[], Any] | None = None,
              guild: Any = None, premier: PremierWorld | None = None, premier_state: PremierState | None = None,
              season: Callable[[], Any] | None = None) -> SiteSync:
    """A real ``SiteSync`` wired to the demo world's fake HenrikDev, Discord server and asset catalogues."""
    icon_maps, maps = demo_catalog()
    premier = premier or PremierWorld(world.now, world.accounts)

    async def match_detail(match_id: str, region: str | None = None) -> Any:
        if match_id in premier.details:
            return premier.details[match_id]
        if match_id not in world.details:
            raise ValorantAPIError(404, "Demo: no scoreboard for this match")
        return world.details[match_id]

    async def no_wait() -> None:
        return None

    async def get_icon_maps() -> Any:
        return icon_maps

    async def get_maps() -> Any:
        return maps

    async def get_acts() -> Any:
        # Synthetic act dates, newest first: an act change ten days ago, so the demo's history spans two acts,
        # and older acts with no games in them.
        names = [(episode, f"ACT {act}") for episode in ("V26", "V25") for act in ("VI", "V", "IV", "III", "II", "I")]
        names += [("EPISODE 9", f"ACT {act}") for act in ("III", "II", "I")]
        start = world.now - timedelta(days=10)
        acts = [{"id": "demo-act-0", "name": names[0][1], "episode": names[0][0], "start": start,
                 "end": start + timedelta(days=70)}]
        for index, (episode, name) in enumerate(names[1:], start=1):
            acts.append({"id": f"demo-act-{index}", "name": name, "episode": episode,
                         "start": start - timedelta(days=56), "end": start})
            start -= timedelta(days=56)
        return acts

    app = SimpleNamespace(
        settings=SimpleNamespace(affinity="eu", team_id=TEAM_ID, team_name=TEAM_NAME, team_tag=TEAM_TAG),
        state=SimpleNamespace(load_accounts=registry or world.registry, load_recaps=lambda: world.recaps(GUILD_ID),
                              load_queue_schedules=lambda: {GUILD_ID: premier.queue_schedule()}),
        premier=SimpleNamespace(load_season=season or premier.season_file),
        api=_DemoApi(world, premier), cache=_DemoCache(), history=SimpleNamespace(match_detail=match_detail),
        assets=SimpleNamespace(icon_maps=get_icon_maps, map_catalog=get_maps, acts=get_acts),
    )
    server = _DemoGuild() if guild is None else guild
    client = SimpleNamespace(get_guild=lambda guild_id: server)
    # No AI in the demo: pages show the insights worked out from the statistics.
    return SiteSync(client, app, store, GUILD_ID, budget=RequestBudget(100_000),  # type: ignore[arg-type]
                    pacer=SimpleNamespace(wait=no_wait), premier_state=premier_state,  # type: ignore[arg-type]
                    ai_insights=False)


async def publish_demo(folder: Path, *, now: datetime | None = None, failed_sync: bool = False) -> Path:
    """Build a fresh demo site store in ``folder`` through the real sync, and return its path."""
    now = now or datetime.now(timezone.utc)
    if folder.exists():
        shutil.rmtree(folder)
    folder.mkdir(parents=True)
    store = SiteStore(folder / "site.sqlite3")
    world = DemoWorld(now)
    premier = PremierWorld(now, world.accounts)
    state = PremierState(folder / STATE_DB_NAME)
    write_files(folder, premier, GUILD_ID)
    # The bot has been syncing all along: replay a sync at the end of each earlier stage, so the site remembers
    # each stage's name and division as it would have seen them then, then sync now.
    for stage in premier.stages[:-1]:
        moment = stage["end"].astimezone(timezone.utc) - timedelta(hours=6)
        premier.at = moment
        if stage is premier.stages[-2]:
            state.request_scout("Ghost Signal", "GST", "1001")  # a team that doesn't exist: the request fails
        sync = demo_sync(world, store, premier=premier, premier_state=state, season=partial(premier.season_file, moment))
        if not await sync.run(moment):
            raise RuntimeError("The demo sync failed; see the log above")
    premier.at = now
    state.request_scout("Atlas", "ATL", "1001")
    if not await demo_sync(world, store, premier=premier, premier_state=state).run(now):
        raise RuntimeError("The demo sync failed; see the log above")
    seed_state(state, premier, GUILD_ID)
    seed_vods(VodStore(folder / VOD_DB_NAME), now)
    seed_gambling(GamblingStore(folder / GAMBLING_DB_NAME), world)
    if failed_sync:
        store.record_failure((now + timedelta(minutes=5)).isoformat().replace("+00:00", "Z"),
                             "Demo: a later sync failed")
    return store.path


# (video ID, title, agent, map, player, days ago, poster, notes). The video IDs are made up: the demo's embeds and
# thumbnails show YouTube's "unavailable" state, which the pages handle.
DEMO_VODS: list[tuple[str, str, str, str | None, str, int, str, str]] = [
    ("demoAshJet1", "Jett on Ascent: entry timing", "Jett", "Ascent", "1001", 41, "1001",
     "First ranked VOD on Jett this act. Focus: when to dash in versus waiting for the flash."),
    ("demoAshJet2", "Jett Bind: dying first too often", "Jett", "Bind", "1001", 27, "1001",
     "Feels like I'm taking the first duel without util. Tell me where."),
    ("demoAshJet3", "Jett Lotus win, but sloppy mid-rounds", "Jett", "Lotus", "1001", 12, "1002", ""),
    ("demoAshJet4", "Jett Haven: new op angles", "Jett", "Haven", "1001", 3, "1001",
     "Trying the off-angle on C long from the review two weeks ago."),
    ("demoAshRaz1", "Raze satchel entries on Split", "Raze", "Split", "1001", 19, "1001", ""),
    ("demoBraSov1", "Sova recon lineups, Ascent defence", "Sova", "Ascent", "1002", 16, "1002",
     "Checking whether the dart lineups are actually getting info."),
    ("demoBraSov2", "Sova Sunset: post-plant shock darts", "Sova", "Sunset", "1002", 5, "1002", ""),
]
DEMO_COMMENTS: list[tuple[int, str, str, int | None, int | None]] = [
    # (VOD index, author, body, seconds into the video, reply to comment number in this list, or None)
    (0, "1002", "Dash came before the flash popped. Wait for the sound cue.", 94, None),
    (0, "1001", "Yeah, I was early every round on A main. Fixing it.", None, 0),
    (0, "1003", "Good trade setup here, Omen smoke covered you perfectly.", 212, None),
    (1, "1002", "First death: no util, wide swing into two. Jiggle peek for info first.", 48, None),
    (1, "1006", "Round 7 at 6:40 is the same thing again.", 400, None),
    (1, "1001", "Ouch, okay. Will drill jiggle peeks.", None, 3),
    (3, "1002", "The C long off-angle works great at 2:05, nobody checked it.", 125, None),
    (5, "1001", "This dart hits nothing. Try the one off the pillar instead.", 77, None),
]


def seed_vods(store: VodStore, now: datetime) -> None:
    """A few VODs with review notes, as the squad would have posted them."""
    ids = []
    names = {member["id"]: member["name"] for member in MEMBERS}
    for video, title, agent, map_name, player, days, poster, notes in DEMO_VODS:
        ids.append(store.create_vod({"video_id": video, "title": title, "description": notes, "agent": agent,
                                     "map": map_name, "player_id": player,
                                     "played_on": (now - timedelta(days=days)).date().isoformat()},
                                    poster, names[poster]))
    comments: list[int] = []
    for vod, author, body, seconds, reply_to in DEMO_COMMENTS:
        comments.append(store.add_comment(ids[vod], author, names[author], body, seconds,
                                          comments[reply_to] if reply_to is not None else None))


# (who bet, on whom, market, kills line, odds, stake, days ago). The demo's own matches settle them on the first visit.
DEMO_BETS: list[tuple[str, str, str, float | None, int, int, float]] = [
    ("1001", "1002", "win", None, 185, 20, 6), ("1001", "1003", "mvp", None, 420, 10, 5),
    ("1001", "1006", "kills_over", 15.5, 190, 15, 4), ("1002", "1001", "win", None, 170, 40, 6),
    ("1002", "1001", "ace", None, 1400, 5, 5), ("1003", "1001", "mvp", None, 260, 30, 5),
    ("1003", "1004", "lvp", None, 310, 25, 4), ("1006", "1002", "loss", None, 205, 50, 6),
    ("1006", "1005", "clutch", None, 330, 20, 3), ("1005", "1003", "positive", None, 200, 35, 3),
    ("1001", "1005", "win", None, 188, 10, 0),
]


# (who, stake, days ago, picks: player, market, line, odds)
DEMO_ACCAS: list[tuple[str, int, float, list[tuple[str, str, float | None, int]]]] = [
    ("1001", 10, 5, [("1002", "win", None, 185), ("1003", "positive", None, 210), ("1006", "kills_over", 12.5, 170)]),
    ("1003", 15, 4, [("1001", "win", None, 175), ("1004", "loss", None, 190)]),
]


def seed_gambling(store: GamblingStore, world: DemoWorld) -> None:
    """Some bets on the demo's matches, and a week of wins to be rewarded for."""
    names = {member["id"]: member["name"] for member in MEMBERS}

    def ago(days: float) -> str:
        return (world.now - timedelta(days=days)).isoformat(timespec="seconds").replace("+00:00", "Z")

    puuids: dict[str, list[str]] = {}
    for account in world.accounts.values():
        puuids.setdefault(account["member"]["id"], []).append(account["puuid"])
    store.add_reward_accounts([account["puuid"] for account in world.accounts.values()], ago(7))
    for user, player, market, line, odds, stake, days in DEMO_BETS:
        store.place_bet(user, names[user], {"player_id": player, "player_name": names[player], "market": market,
                                            "line": line, "odds": odds}, stake, ago(days))
    for user, stake, days, wanted in DEMO_ACCAS:
        picks = [{"player_id": player, "player_name": names[player], "accounts": puuids[player], "market": market,
                  "line": line, "odds": odds, "group_odds": odds, "status": "open", "match_id": None}
                 for player, market, line, odds in wanted]
        store.place_acca(user, names[user], picks, acca_odds(picks), stake, ago(days))


def build_demo(folder: Path, *, failed_sync: bool = False) -> Path:
    return asyncio.run(publish_demo(folder, failed_sync=failed_sync))

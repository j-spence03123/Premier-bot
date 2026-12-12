"""The demo's Premier world: Team Night Shift (NS), Advanced 3 in EU West, with four stages of made-up matches.

Like the rest of the demo, every team, player and match here is invented. The data is shaped like HenrikDev's
Premier responses (seasons, team, team history and v4 match details with Premier rosters, plants, kills and
economy) and goes through the real website sync, so the demo exercises the same parsing and statistics as
production. Agent, map and rank art are the official images from valorant-api.com, referenced by URL.
"""

from __future__ import annotations

import random
import uuid
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from services.json_store import write_json
from services.playbook_service import PlaybookService
from services.valorant_api import ValorantAPIError
from website.premier_build import attacking_team
from website.premier_state import PremierState

ROLE_IDS = {"Duelist": "dbe8757e-9e92-4ed4-b39f-9dfc589691d4", "Initiator": "1b47567f-8f7b-444b-aae3-b0c634622d10",
            "Controller": "4ee40330-ecdd-4f2f-98a8-eb1243428373", "Sentinel": "5fc02f99-4091-4486-a531-98459a3e95e9"}
# name: (valorant-api.com UUID, role, background gradient), as valorant-api.com lists them.
AGENT_TABLE: dict[str, tuple[str, str, tuple[str, ...]]] = {
    "Astra": ("41fb69c1-4189-7b37-f117-bcaf1e96f1bf", "Controller", ("#26146c", "#0f1923", "#5210c6")),
    "Breach": ("5f8d3a7f-467b-97f3-062c-13acf203c006", "Initiator", ("#81331a", "#0f1923", "#523a23")),
    "Brimstone": ("9f0d8ba9-4140-b941-57d3-a7ad57c6b417", "Controller", ("#363c4f", "#0f1923", "#211d21")),
    "Chamber": ("22697a3d-45bf-8dd7-4fec-84a9e28c69d7", "Sentinel", ("#20435b", "#0f1923", "#372d2b")),
    "Clove": ("1dbf2edd-4729-0984-3115-daa5eed44993", "Controller", ("#4b1d80", "#0f1923", "#c347c7")),
    "Cypher": ("117ed9e3-49f3-6512-3ccf-0cada7e3823b", "Sentinel", ("#2f5078", "#0f1923", "#3f3f6c")),
    "Deadlock": ("cc8b64c8-4b25-4ff9-6e7f-37b4da43d235", "Sentinel", ("#425495", "#0f1923", "#221c3d")),
    "Fade": ("dade69b4-4f5a-8528-247b-219e5a1facd6", "Initiator", ("#1d2846", "#0f1923", "#18344c")),
    "Gekko": ("e370fa57-4757-3604-3648-499e1f642d3f", "Initiator", ("#371c5c", "#0f1923", "#3a2656")),
    "Harbor": ("95b78ed7-4637-86d9-7e41-71ba8c293152", "Controller", ("#275146", "#0f1923", "#11434e")),
    "Iso": ("0e38b510-41a8-5780-5e8f-568b2a4f2d6c", "Duelist", ("#30336e", "#0f1923", "#20155d")),
    "Jett": ("add6443a-41bd-e414-f6ad-e58d267f4e95", "Duelist", ("#25607a", "#0f1923", "#0f1923")),
    "KAY/O": ("601dbbe7-43ce-be57-2a40-4abd24953621", "Initiator", ("#1c2a69", "#0f1923", "#1a1e4b")),
    "Killjoy": ("1e58de9c-4950-5125-93e9-a0aee9f98746", "Sentinel", ("#522162", "#0f1923", "#413950")),
    "Neon": ("bb2a4828-46eb-8cd1-e765-15848195d751", "Duelist", ("#413476", "#0f1923", "#38328e")),
    "Omen": ("8e253930-4c05-31dd-1b6c-968525494517", "Controller", ("#433178", "#0f1923", "#344673")),
    "Phoenix": ("eb93336a-449b-9c1b-0a54-a891f7921d69", "Duelist", ("#74321c", "#0f1923", "#262423")),
    "Raze": ("f94c3b30-42be-e959-889c-5aa313dba261", "Duelist", ("#742e1e", "#0f1923", "#2c5942")),
    "Reyna": ("a3bfb853-43b2-7238-a4f1-ad90e9e46bcc", "Duelist", ("#662d62", "#0f1923", "#2f2664")),
    "Sage": ("569fdd95-4d10-43ab-ca70-79becc718b46", "Sentinel", ("#1f5148", "#0f1923", "#102d23")),
    "Skye": ("6f2a04ca-43e0-be17-7f36-b3908627744d", "Initiator", ("#436a51", "#0f1923", "#4f1413")),
    "Sova": ("320b2a48-4d9b-a075-30f1-1f93a9b638fa", "Initiator", ("#355285", "#0f1923", "#101c47")),
    "Viper": ("707eab51-4836-f488-046a-cda6bf494859", "Controller", ("#1a5f46", "#0f1923", "#2c4f5e")),
    "Vyse": ("efba5359-4016-a1e5-7626-b1ae76895940", "Sentinel", ("#492280", "#0f1923", "#0f1923")),
    "Yoru": ("7f94d92c-4234-0a36-9646-3a87eb8b5c89", "Duelist", ("#222b67", "#0f1923", "#261e4f")),
}
PREMIER_MAPS = {
    "Abyss": "224b0a95-48b9-f703-1bd8-67aca101a61f", "Ascent": "7eaecc1b-4337-bbf6-6ab9-04b8f06b3319",
    "Bind": "2c9d57ec-4431-9c5e-2939-8f9ef6dd5cba", "Corrode": "1c18ab1f-420d-0d8b-71d0-77ad3c439115",
    "Haven": "2bee0dc9-4ffe-519b-1cbd-7fbe763a6047", "Lotus": "2fe4ed3a-450a-948b-6d6b-e89a78e680a9",
    "Split": "d960549e-485c-e861-8d71-aa9d1aed12a2", "Sunset": "92584fbe-486a-b1b2-9faa-39b0f486b498",
    "Pearl": "fd267378-4d1d-484f-ff52-77821ed10dc2", "Icebox": "e2ad5c54-4114-a870-9641-8ea21279579a",
}
THREE_SITES = {"Haven", "Lotus"}

TEAM_NAME, TEAM_TAG = "Night Shift", "NS"
TEAM_ID = str(uuid.uuid5(uuid.NAMESPACE_URL, "clutchboard-demo/premier/night-shift"))
CONFERENCE = "EU_WEST"
POINTS_REQUIRED = 600
WIN_POINTS, LOSS_POINTS = 100, 25
QUEUE_ZONE = "Europe/London"
# Discord ID and Riot name of each Night Shift player, with their usual agent and how good they are.
NIGHT_SHIFT = [
    ("1001", "AshDemo", 1.25), ("1002", "BrambleDemo", 1.05), ("1003", "CinderDemo", 1.0),
    ("1007", "ValeDemo", 1.0), ("1008", "RuneDemo", 0.95), ("1009", "MossDemo", 0.92), ("1010", "PipDemo", 1.0),
]
STARTERS = {"1001": "Jett", "1002": "Sova", "1003": "Omen", "1007": "Killjoy", "1008": "KAY/O"}
# Agents a player picks on particular maps instead of their usual one.
MAP_AGENTS = {"1001": {"Lotus": "Raze", "Split": "Raze", "Abyss": "Jett"}, "1003": {"Lotus": "Clove", "Abyss": "Astra"},
              "1007": {"Bind": "Cypher", "Haven": "Killjoy", "Split": "Cypher"}, "1008": {"Lotus": "Fade", "Bind": "Fade"},
              "1009": {}, "1010": {}}
SUB_AGENTS = {"1009": "Viper", "1010": "Neon"}

# Opposing teams: name, tag, colours and five players (name, skill, agent).
OPPONENTS: dict[str, dict[str, Any]] = {}
for _name, _tag, _colours, _players in [
    ("Atlas", "ATL", ("#5f8fd8", "#1c2433", "#e4ecf8"),
     [("Mako", 1.15, "Raze"), ("Sorrel", 1.05, "Sova"), ("Quinn", 1.0, "Viper"), ("Juno", 0.95, "Cypher"),
      ("Brask", 1.0, "Breach")]),
    ("Echo Point", "ECHO", ("#c77bd6", "#24182b", "#f3e3f7"),
     [("Lyre", 1.0, "Jett"), ("Cassin", 0.95, "Fade"), ("Dorran", 0.9, "Omen"), ("Wisp", 0.95, "Sage"),
      ("Talon", 0.9, "Skye")]),
    ("Nova Fall", "NOVA", ("#f2a65a", "#2a1d12", "#fff1e0"),
     [("Rook", 1.1, "Neon"), ("Ilse", 1.05, "Gekko"), ("Merrow", 1.0, "Harbor"), ("Fenn", 1.0, "Killjoy"),
      ("Ostra", 0.95, "Breach")]),
    ("Apex Unit", "APX", ("#e05d5d", "#2a1414", "#ffe1e1"),
     [("Vance", 1.1, "Reyna"), ("Kade", 1.0, "Sova"), ("Hollis", 1.0, "Astra"), ("Nim", 0.95, "Chamber"),
      ("Pell", 0.95, "KAY/O")]),
    ("Halo Six", "HALO", ("#ffd56b", "#2b2410", "#fff6dc"),
     [("Seren", 0.95, "Phoenix"), ("Tamsin", 0.9, "Skye"), ("Arlo", 0.9, "Brimstone"), ("Bex", 0.85, "Sage"),
      ("Corin", 0.9, "Fade")]),
    ("Vanta", "VNT", ("#9aa0aa", "#16171a", "#eeeeee"),
     [("Hale", 1.05, "Jett"), ("Odile", 1.0, "Sova"), ("Prax", 1.0, "Omen"), ("Rhee", 0.95, "Killjoy"),
      ("Sato", 1.0, "Breach")]),
    ("Kite Club", "KITE", ("#6fd3c1", "#10231f", "#e0faf5"),
     [("Ivo", 0.9, "Raze"), ("Mira", 0.9, "Gekko"), ("Noor", 0.85, "Clove"), ("Lux", 0.9, "Deadlock"),
      ("Ryn", 0.85, "KAY/O")]),
    ("Orbit", "ORB", ("#7f8cff", "#15172b", "#e4e6ff"),
     [("Gale", 1.0, "Yoru"), ("Ashby", 1.0, "Fade"), ("Teo", 0.95, "Viper"), ("Wren", 0.95, "Cypher"),
      ("Yuki", 1.0, "Skye")]),
    ("Lynx", "LYNX", ("#b7e36a", "#1b2410", "#f1fbe0"),
     [("Dara", 0.95, "Neon"), ("Ezra", 0.9, "Sova"), ("Flint", 0.9, "Harbor"), ("Gus", 0.9, "Vyse"),
      ("Hana", 0.9, "Breach")]),
    ("Pulse", "PLS", ("#ff8fb1", "#2b141c", "#ffe3ec"),
     [("Ines", 1.05, "Iso"), ("Jory", 1.0, "Fade"), ("Kit", 1.0, "Omen"), ("Lio", 1.0, "Killjoy"),
      ("Moe", 0.95, "Skye")]),
    ("Ronin", "RNN", ("#d9d9d9", "#1d1d1d", "#ffffff"),
     [("Ozu", 1.05, "Jett"), ("Pax", 1.0, "KAY/O"), ("Rei", 1.0, "Astra"), ("Sol", 0.95, "Chamber"),
      ("Tor", 1.0, "Sova")]),
    ("Tidal", "TIDE", ("#4fc3f7", "#0f1f28", "#e1f5fe"),
     [("Una", 1.0, "Raze"), ("Vik", 0.95, "Breach"), ("Wynn", 0.95, "Viper"), ("Xan", 0.95, "Cypher"),
      ("Yara", 1.0, "Fade")]),
]:
    OPPONENTS[_name] = {"name": _name, "tag": _tag, "colours": _colours,
                        "id": str(uuid.uuid5(uuid.NAMESPACE_URL, f"clutchboard-demo/premier/{_name}")),
                        "players": [{"name": player, "tag": _tag, "skill": skill, "agent": agent,
                                     "puuid": str(uuid.uuid5(uuid.NAMESPACE_URL, f"clutchboard-demo/premier/{_name}/{player}"))}
                                    for player, skill, agent in _players]}

# The stages, oldest first: label, division, each league week's (map, opponent, our rounds, their rounds), then
# playoff matches. The current stage's later weeks are still to be played.
STAGES: list[dict[str, Any]] = [
    {"label": "Stage 1", "division": 8, "weeks": [
        ("Ascent", "Halo Six", 13, 11), ("Bind", "Vanta", 9, 13), ("Haven", "Kite Club", 13, 7),
        ("Lotus", "Orbit", 11, 13), ("Split", "Echo Point", 8, 13), ("Sunset", "Lynx", 13, 10),
        ("Abyss", "Pulse", 10, 13)], "playoffs": []},
    {"label": "Stage 2", "division": 8, "weeks": [
        ("Sunset", "Kite Club", 13, 6), ("Haven", "Lynx", 13, 9), ("Ascent", "Ronin", 11, 13),
        ("Bind", "Halo Six", 13, 5), ("Lotus", "Tidal", 15, 13), ("Corrode", "Echo Point", 13, 10),
        ("Split", "Orbit", 13, 8)],
     "playoffs": [("Haven", "Lynx", 13, 10), ("Ascent", "Pulse", 13, 11), ("Bind", "Tidal", 13, 9)]},
    {"label": "Stage 3", "division": 13, "weeks": [
        ("Bind", "Nova Fall", 13, 10), ("Ascent", "Atlas", 9, 13), ("Abyss", "Apex Unit", 13, 11),
        ("Haven", "Ronin", 13, 7), ("Corrode", "Vanta", 13, 8), ("Lotus", "Pulse", 13, 11),
        ("Sunset", "Tidal", 13, 9)],
     "playoffs": [("Bind", "Orbit", 13, 7), ("Haven", "Apex Unit", 10, 13)]},
    {"label": "Stage 4", "division": 13, "weeks": [
        ("Lotus", "Echo Point", 13, 9), ("Haven", "Nova Fall", 10, 13), ("Bind", "Atlas", 13, 8),
        ("Sunset", "Apex Unit", 14, 12), ("Ascent", None, 0, 0), ("Abyss", None, 0, 0), ("Corrode", None, 0, 0)],
     "playoffs": []},
]
# Atlas's other matches, for the scouting report: (map, opponent, Atlas rounds, opponent rounds, days ago).
ATLAS_OTHERS = [("Lotus", "Vanta", 13, 9, 3), ("Haven", "Ronin", 11, 13, 10), ("Ascent", "Tidal", 13, 7, 17),
                ("Sunset", "Orbit", 13, 11, 24), ("Abyss", "Pulse", 13, 10, 31), ("Ascent", "Lynx", 13, 4, 38),
                ("Bind", "Halo Six", 12, 14, 45), ("Corrode", "Kite Club", 13, 8, 52)]


def _iso(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _agent(name: str) -> dict[str, str]:
    return {"id": AGENT_TABLE[name][0], "name": name}


class PremierWorld:
    """Night Shift's stages, matches and opponents, with HenrikDev-shaped Premier responses for a given moment."""

    def __init__(self, now: datetime, accounts: dict[str, dict[str, Any]], seed: int = 20261212):
        self.now = now
        self.at = now  # the moment responses describe: the demo replays syncs at points in the past
        self.rng = random.Random(seed)
        self.zone = ZoneInfo(QUEUE_ZONE)
        local = now.astimezone(self.zone)
        # Today's queue window opens a few hours from now, on the hour, so the demo always opens on a matchday.
        window = (local + timedelta(hours=3)).replace(minute=0, second=0, microsecond=0)
        self.queue_time = window.strftime("%H:%M")
        self.queue_day = window.weekday()
        self.today_window = window.date()
        self.players = {uid: {"discord_id": uid, "name": name, "tag": "DEMO", "skill": skill,
                              "puuid": accounts[name.casefold()]["puuid"]} for uid, name, skill in NIGHT_SHIFT}
        self.stages: list[dict[str, Any]] = []
        self.details: dict[str, dict[str, Any]] = {}
        self.history: list[dict[str, Any]] = []  # Night Shift's matches: id, kind, started, points before / after
        self.atlas_history: list[dict[str, Any]] = []
        self._build()

    # ---------- Calendar ----------
    def _window(self, day: date) -> datetime:
        hour, minute = (int(part) for part in self.queue_time.split(":"))
        return datetime(day.year, day.month, day.day, hour, minute, tzinfo=self.zone)

    def _build(self) -> None:
        current_start = self.today_window - timedelta(days=2 + 7 * 4)  # today is in week 5 of the current stage
        for index, plan in enumerate(STAGES):
            back = len(STAGES) - 1 - index
            start = current_start - timedelta(days=63 * back)
            weeks: list[dict[str, Any]] = []
            for number in range(8):
                week_start = start + timedelta(days=7 * number)
                is_playoffs = number == 7
                weeks.append({"label": "Playoffs" if is_playoffs else f"Week {number + 1}",
                              "map": "Playoffs" if is_playoffs else plan["weeks"][number][0],
                              "start": week_start.isoformat(), "end": (week_start + timedelta(days=6)).isoformat(),
                              "window": self._window(week_start + timedelta(days=2))})
            stage: dict[str, Any] = {"index": index, "label": plan["label"], "division": plan["division"], "weeks": weeks,
                     "id": str(uuid.uuid5(uuid.NAMESPACE_URL, f"clutchboard-demo/premier/stage/{index}")),
                     "start": datetime(start.year, start.month, start.day, tzinfo=self.zone),
                     "end": datetime.combine(start + timedelta(days=56), datetime.min.time(), tzinfo=self.zone)}
            self.stages.append(stage)
            points = 0
            for number, (map_name, opponent, us, them) in enumerate(plan["weeks"]):
                if opponent is None:
                    continue
                started = weeks[number]["window"] + timedelta(minutes=self.rng.randint(6, 22))
                match_id = self._match(map_name, opponent, us, them, started, index, number)
                gained = WIN_POINTS if us > them else LOSS_POINTS
                self.history.append({"id": match_id, "kind": "league", "started": started,
                                     "before": points, "after": points + gained})
                points += gained
            for round_number, (map_name, opponent, us, them) in enumerate(plan["playoffs"]):
                started = weeks[7]["window"] + timedelta(minutes=10 + 55 * round_number)
                match_id = self._match(map_name, opponent, us, them, started, index, 7 + round_number)
                self.history.append({"id": match_id, "kind": "tournament", "started": started,
                                     "before": points, "after": points})
            stage["points"] = points
        for map_name, opponent, ours, theirs, days in ATLAS_OTHERS:
            started = self._window(self.today_window - timedelta(days=days)) + timedelta(minutes=12)
            match_id = self._match(map_name, opponent, ours, theirs, started, None, days, home="Atlas")
            self.atlas_history.append({"id": match_id, "started": started})

    def current_stage(self, at: datetime | None = None) -> dict[str, Any]:
        moment = at or self.at
        return next((stage for stage in self.stages if stage["start"] <= moment < stage["end"]), self.stages[-1])

    # ---------- Matches ----------
    def _lineup(self, map_name: str, stage: int | None, week: int) -> list[dict[str, Any]]:
        """Night Shift's five for a match: the usual starters, with a sub now and then."""
        chosen = dict(STARTERS)
        if (stage, week) in ((1, 3), (2, 5)):
            del chosen["1003"]
            chosen["1009"] = SUB_AGENTS["1009"]
        if (stage, week) == (0, 4):
            del chosen["1001"]
            chosen["1010"] = SUB_AGENTS["1010"]
        lineup = []
        for uid, agent in chosen.items():
            agent = MAP_AGENTS.get(uid, {}).get(map_name, agent)
            player = self.players[uid]
            lineup.append({"name": player["name"], "tag": player["tag"], "puuid": player["puuid"],
                           "skill": player["skill"], "agent": agent})
        return lineup

    def _match(self, map_name: str, opponent: str, us: int, them: int, started: datetime, stage: int | None,
               week: int, home: str | None = None) -> str:
        rng = random.Random(f"{map_name}/{opponent}/{started.isoformat()}/{home}")
        match_id = str(uuid.UUID(int=rng.getrandbits(128)))
        if home is None:
            ours = {"id": TEAM_ID, "name": TEAM_NAME, "tag": TEAM_TAG, "colours": ("#66cf93", "#111116", "#f7f6f8"),
                    "players": self._lineup(map_name, stage, week)}
        else:
            ours = OPPONENTS[home]
        theirs = OPPONENTS[opponent]
        self.details[match_id] = _detail(rng, match_id, map_name, started, ours, theirs, us, them)
        return match_id

    # ---------- HenrikDev-shaped responses ----------
    def seasons(self) -> list[dict[str, Any]]:
        seasons = []
        for stage in self.stages:
            events = []
            for week in stage["weeks"]:
                events.append({"id": str(uuid.uuid5(uuid.NAMESPACE_URL, f"{stage['id']}/{week['start']}")),
                               "type": "TOURNAMENT" if week["label"] == "Playoffs" else "LEAGUE",
                               "map_selection": {"type": "SELECTION", "maps": [] if week["label"] == "Playoffs" else
                                                 [{"name": week["map"], "id": PREMIER_MAPS[week["map"]]}]}})
            seasons.append({
                "id": stage["id"], "championship_event_id": None, "championship_points_required": POINTS_REQUIRED,
                "starts_at": _iso(stage["start"]), "ends_at": _iso(stage["end"]),
                "enrollment_starts_at": _iso(stage["start"] - timedelta(days=7)),
                "enrollment_ends_at": _iso(stage["end"]),
                "events": events,
                "scheduled_events": [{"event_id": event["id"], "conference": CONFERENCE,
                                      "starts_at": _iso(week["window"]),
                                      "ends_at": _iso(week["window"] + timedelta(minutes=60))}
                                     for event, week in zip(events, stage["weeks"], strict=True)],
            })
        return seasons

    def team(self) -> dict[str, Any]:
        stage = self.current_stage()
        league = [entry for entry in self.history if entry["kind"] == "league" and entry["started"] < self.at
                  and stage["start"] <= entry["started"] < stage["end"]]
        wins = sum(1 for entry in league if entry["after"] - entry["before"] == WIN_POINTS)
        return {
            "id": TEAM_ID, "name": TEAM_NAME, "tag": TEAM_TAG, "enrolled": True,
            "stats": {"wins": wins, "matches": len(league), "losses": len(league) - wins,
                      "rounds_won": None, "rounds_lost": None},
            "placement": {"points": league[-1]["after"] if league else 0, "conference": CONFERENCE,
                          "division": stage["division"], "place": 4},
            "customization": {"icon": None, "image": None, "primary": "#66cf93", "secondary": "#111116",
                              "tertiary": "#f7f6f8"},
            "member": [{"puuid": player["puuid"], "name": player["name"], "tag": player["tag"]}
                       for player in self.players.values()],
        }

    def team_history(self) -> dict[str, Any]:
        def row(entry: dict[str, Any]) -> dict[str, Any]:
            return {"id": entry["id"], "points_before": entry["before"], "points_after": entry["after"],
                    "started_at": _iso(entry["started"])}
        played = [entry for entry in self.history if entry["started"] < self.at]
        return {"league_matches": [row(entry) for entry in played if entry["kind"] == "league"],
                "tournament_matches": [row(entry) for entry in played if entry["kind"] == "tournament"]}

    def atlas_team(self) -> dict[str, Any]:
        atlas = OPPONENTS["Atlas"]
        return {"id": atlas["id"], "name": atlas["name"], "tag": atlas["tag"], "enrolled": True,
                "stats": {"wins": 6, "losses": 2, "matches": 8},
                "placement": {"points": 525, "conference": CONFERENCE, "division": 13, "place": 2},
                "customization": {"icon": None, "image": None, "primary": atlas["colours"][0],
                                  "secondary": atlas["colours"][1], "tertiary": atlas["colours"][2]},
                "member": [{"puuid": player["puuid"], "name": player["name"], "tag": player["tag"]}
                           for player in atlas["players"]]}

    def atlas_history_for(self, season_id: str | None) -> dict[str, Any]:
        stage = next((stage for stage in self.stages if stage["id"] == season_id), self.current_stage(self.now))
        ids = [entry for entry in self.history if self.details[entry["id"]]["teams"][1]["premier_roster"]["name"] == "Atlas"
               or self.details[entry["id"]]["teams"][0]["premier_roster"]["name"] == "Atlas"]
        rows = [{"id": entry["id"], "started_at": _iso(entry["started"])} for entry in ids + self.atlas_history
                if stage["start"] <= entry["started"] < stage["end"] and entry["started"] < self.now]
        return {"league_matches": rows, "tournament_matches": []}

    def response(self, path: str, params: dict[str, Any]) -> Any:
        """The response for a Premier path, or a 404 as HenrikDev gives for a team it doesn't know."""
        if "/premier/seasons/" in path:
            return self.seasons()
        lowered = path.casefold()
        ours = (TEAM_ID in lowered) or ("/night%20shift/ns" in lowered) or ("/night shift/ns" in lowered)
        atlas = "/atlas/atl" in lowered or OPPONENTS["Atlas"]["id"] in lowered
        if lowered.endswith("/history"):
            if ours:
                return self.team_history()
            if atlas:
                return self.atlas_history_for(params.get("season"))
        elif ours:
            return self.team()
        elif atlas:
            return self.atlas_team()
        raise ValorantAPIError(404, "Demo: no such Premier team")

    # ---------- The bot's own files ----------
    def season_file(self, at: datetime | None = None) -> dict[str, Any]:
        """season.json as the team's managers would have set it up for the stage running at ``at``."""
        stage = self.current_stage(at)
        return {"stage": stage["label"], "note": "League matches count once per week; playoffs need 600 points.",
                "weeks": [{"map": week["map"], "label": week["label"], "start": week["start"], "end": week["end"]}
                          for week in stage["weeks"]]}

    def queue_schedule(self) -> dict[str, Any]:
        return {"days": [self.queue_day], "time": self.queue_time, "timezone": QUEUE_ZONE, "channel_id": None}


# ---------- One match ----------
def _detail(rng: random.Random, match_id: str, map_name: str, started: datetime, ours: dict[str, Any],
            theirs: dict[str, Any], us: int, them: int) -> dict[str, Any]:
    """A v4 match detail between two Premier rosters, ending ``us``-``them`` for the first."""
    our_side = rng.choice(("Red", "Blue"))
    their_side = "Blue" if our_side == "Red" else "Red"
    first_attackers = rng.choice(("Red", "Blue"))
    people = []
    for team_id, team in ((our_side, ours), (their_side, theirs)):
        for player in team["players"]:
            people.append({**player, "team_id": team_id})
    winners, buys = _rounds(rng, us, them, our_side, their_side)
    sites = ("A", "B", "C") if map_name in THREE_SITES else ("A", "B")
    totals = {person["puuid"]: {"kills": 0, "deaths": 0, "assists": 0, "score": 0, "headshots": 0, "bodyshots": 0,
                                "legshots": 0, "dealt": 0, "received": 0} for person in people}
    rounds: list[dict[str, Any]] = []
    kills: list[dict[str, Any]] = []
    clock = 0
    for index, winner in enumerate(winners):
        attackers = attacking_team(index, first_attackers)
        defenders = "Blue" if attackers == "Red" else "Red"
        loser = "Blue" if winner == "Red" else "Red"
        if winner == attackers:
            end = "Bomb detonated" if rng.random() < 0.6 else "Elimination"
            planted = end == "Bomb detonated" or rng.random() < 0.5
        else:
            roll = rng.random()
            end = "Bomb defused" if roll < 0.25 else "Round timer expired" if roll < 0.3 else "Elimination"
            planted = end == "Bomb defused"
        alive = {side: [person for person in people if person["team_id"] == side] for side in ("Red", "Blue")}
        deaths_needed = {winner: rng.choice((0, 1, 1, 2, 2, 3, 3, 4)),
                         loser: 5 if end == "Elimination" else rng.randint(1, 4)}
        if end != "Elimination":
            deaths_needed[winner] = min(deaths_needed[winner], 3)
        events = []
        time = rng.randint(4000, 15000)
        round_stats: dict[str, dict[str, Any]] = {person["puuid"]: {"kills": 0, "score": 0, "damage": 0, "assists": 0}
                                                  for person in people}
        while deaths_needed[winner] or deaths_needed[loser]:
            choices = [side for side in (winner, loser) if deaths_needed[side]
                       and alive["Blue" if side == "Red" else "Red"]]
            if loser in choices and deaths_needed[loser] == 1 and deaths_needed[winner] and winner in choices:
                choices = [winner]  # the round's last kill is on the losing side
            if not choices:
                break
            victim_side = rng.choices(choices, weights=[deaths_needed[side] for side in choices])[0]
            killer_side = "Blue" if victim_side == "Red" else "Red"
            killer = rng.choices(alive[killer_side], weights=[person["skill"] ** 3 for person in alive[killer_side]])[0]
            victim = rng.choices(alive[victim_side], weights=[1 / person["skill"] ** 2 for person in alive[victim_side]])[0]
            alive[victim_side].remove(victim)
            deaths_needed[victim_side] -= 1
            helpers = [person for person in alive[killer_side] if person is not killer and rng.random() < 0.22][:2]
            events.append({"round": index, "time_in_round_in_ms": time, "time_in_match_in_ms": clock + time,
                           "killer": {"puuid": killer["puuid"], "name": killer["name"], "tag": killer["tag"],
                                      "team": killer_side},
                           "victim": {"puuid": victim["puuid"], "name": victim["name"], "tag": victim["tag"],
                                      "team": victim_side},
                           "assistants": [{"puuid": helper["puuid"], "name": helper["name"], "tag": helper["tag"],
                                           "team": killer_side} for helper in helpers]})
            round_stats[killer["puuid"]]["kills"] += 1
            for helper in helpers:
                round_stats[helper["puuid"]]["assists"] += 1
            totals[killer["puuid"]]["kills"] += 1
            totals[victim["puuid"]]["deaths"] += 1
            for helper in helpers:
                totals[helper["puuid"]]["assists"] += 1
            time += rng.randint(1500, 9000)
        kills.extend(events)
        plant = None
        if planted:
            planter = rng.choice([person for person in people if person["team_id"] == attackers])
            plant = {"round_time_in_ms": rng.randint(30000, 70000), "site": rng.choice(sites),
                     "location": {"x": 0, "y": 0},
                     "player": {"puuid": planter["puuid"], "name": planter["name"], "tag": planter["tag"],
                                "team": attackers}}
        defuse = None
        if end == "Bomb defused":
            defuser = rng.choice(alive[defenders] or [person for person in people if person["team_id"] == defenders])
            defuse = {"round_time_in_ms": rng.randint(70000, 95000), "location": {"x": 0, "y": 0},
                      "player": {"puuid": defuser["puuid"], "name": defuser["name"], "tag": defuser["tag"],
                                 "team": defenders}}
        entries = []
        for person in people:
            line = round_stats[person["puuid"]]
            damage = line["kills"] * rng.randint(125, 160) + (rng.randint(0, 70) if rng.random() < 0.6 else 0)
            score = line["kills"] * rng.randint(145, 210) + line["assists"] * 50 + round(damage * 0.35)
            hits = max(line["kills"] * 4, round(damage / 35))
            head = round(hits * rng.uniform(0.16, 0.3) * (0.8 + 0.3 * person["skill"]))
            leg = round(hits * rng.uniform(0.02, 0.08))
            body = max(0, hits - head - leg)
            total = totals[person["puuid"]]
            total["score"] += score
            total["dealt"] += damage
            total["headshots"] += head
            total["bodyshots"] += body
            total["legshots"] += leg
            loadout = buys[index][person["team_id"]] + rng.randint(-250, 250)
            entries.append({
                "player": {"puuid": person["puuid"], "name": person["name"], "tag": person["tag"],
                           "team": person["team_id"]},
                "ability_casts": None,
                "damage_events": [{"player": {"puuid": rng.choice([other for other in people
                                                                   if other["team_id"] != person["team_id"]])["puuid"]},
                                   "damage": damage, "headshots": head, "bodyshots": body, "legshots": leg}]
                if damage else [],
                "stats": {"score": score, "kills": line["kills"], "headshots": head, "bodyshots": body, "legshots": leg},
                "economy": {"loadout_value": max(0, loadout), "remaining": rng.randint(0, 1800)},
                "was_afk": False, "received_penalty": False, "stayed_in_spawn": False,
            })
        rounds.append({"id": index, "result": end, "ceremony": "CeremonyDefault", "winning_team": winner,
                       "plant": plant, "defuse": defuse, "stats": entries})
        clock += time + rng.randint(25000, 45000)
    for event in kills:  # damage taken, roughly, so the totals look like a real scoreboard
        totals[event["victim"]["puuid"]]["received"] += rng.randint(120, 160)
    players = []
    for person in people:
        total = totals[person["puuid"]]
        tier = max(12, min(24, round(16 + 6 * (person["skill"] - 1) + rng.randint(-1, 1))))
        players.append({
            "puuid": person["puuid"], "name": person["name"], "tag": person["tag"], "team_id": person["team_id"],
            "platform": "pc", "party_id": f"{person['team_id']}-party", "agent": _agent(person["agent"]),
            "tier": {"id": tier, "name": None}, "account_level": 120,
            "stats": {"score": total["score"], "kills": total["kills"], "deaths": total["deaths"],
                      "assists": total["assists"], "headshots": total["headshots"], "bodyshots": total["bodyshots"],
                      "legshots": total["legshots"], "damage": {"dealt": total["dealt"], "received": total["received"]}},
        })

    def roster(team: dict[str, Any]) -> dict[str, Any]:
        return {"id": team["id"], "name": team["name"], "tag": team["tag"],
                "members": [player["puuid"] for player in team["players"]],
                "customization": {"icon": None, "image": None, "primary": team["colours"][0],
                                  "secondary": team["colours"][1], "tertiary": team["colours"][2]}}

    return {
        "metadata": {"match_id": match_id, "map": {"id": PREMIER_MAPS[map_name], "name": map_name},
                     "game_version": "demo", "game_length_in_ms": clock, "started_at": _iso(started),
                     "is_completed": True, "queue": {"id": "premier", "name": "Premier", "mode_type": "Standard"},
                     "platform": "pc", "region": "eu", "cluster": "Demo"},
        "players": players,
        "teams": [{"team_id": our_side, "won": us > them, "rounds": {"won": us, "lost": them},
                   "premier_roster": roster(ours)},
                  {"team_id": their_side, "won": them > us, "rounds": {"won": them, "lost": us},
                   "premier_roster": roster(theirs)}],
        "rounds": rounds, "kills": kills,
    }


def _rounds(rng: random.Random, us: int, them: int, our_side: str,
            their_side: str) -> tuple[list[str], list[dict[str, int]]]:
    """Who won each round and each team's per-player loadout, ending ``us``-``them``. Buys follow the score: a team
    that keeps losing saves, and a better-bought team is likelier to win the round."""
    base = us / (us + them)
    for _ in range(20000):
        score = {our_side: 0, their_side: 0}
        streak = {our_side: 0, their_side: 0}
        last_buy = {our_side: 0, their_side: 0}
        winners: list[str] = []
        buys: list[dict[str, int]] = []
        while True:
            index = len(winners)
            buy: dict[str, int] = {}
            for side in (our_side, their_side):
                if index in (0, 12):
                    value = 800
                elif index >= 24:
                    value = 4600
                elif index in (1, 13):
                    value = 3200 if streak[side] == 0 else 900
                elif streak[side] >= 2 and last_buy[side] >= 3500:
                    value = 1500 if rng.random() < 0.7 else 2600
                else:
                    value = rng.choice((4200, 4500, 4800, 5100))
                buy[side] = value
            buys.append(buy)
            edge = (buy[our_side] - buy[their_side]) / 9000
            chance = min(0.92, max(0.08, base + edge))
            winner = our_side if rng.random() < chance else their_side
            loser = their_side if winner == our_side else our_side
            winners.append(winner)
            score[winner] += 1
            streak[winner], streak[loser] = 0, streak[loser] + 1
            last_buy = buy
            a, b = score[our_side], score[their_side]
            if (max(a, b) >= 13 and abs(a - b) >= 2) or (a + b >= 24 and abs(a - b) >= 2):
                break
            if len(winners) > 40:
                break
        if score[our_side] == us and score[their_side] == them:
            return winners, buys
    raise RuntimeError(f"Could not simulate a {us}-{them} match")


# ---------- Website state ----------
STRATEGIES: list[dict[str, Any]] = [
    {"name": "A split through tree", "map": "Ascent", "side": "attack",
     "objective": "Take A with a split: two through tree and heaven, three from A main after the flash.",
     "steps": ["Sova recon dart over A main at 1:30", "Omen smokes heaven and tree entrance",
               "KAY/O flash over the A main wall; Jett dashes onto site", "Killjoy turret watches catwalk for the flank",
               "Plant default; play post-plant from tree and rafters"],
     "assignments": [{"role": "Entry", "player": "Ash", "agent": "Jett", "starting_position": "A main",
                      "responsibilities": "First onto site, clears generator", "utility": "Updraft to heaven"},
                     {"role": "Recon", "player": "Bramble", "agent": "Sova", "starting_position": "A lobby",
                      "responsibilities": "Dart and drone the site", "utility": "Recon dart, owl drone"},
                     {"role": "Smokes", "player": "Cinder", "agent": "Omen", "starting_position": "Mid market",
                      "responsibilities": "Smokes heaven and tree", "utility": "Dark cover x2"},
                     {"role": "Flank watch", "player": "Vale", "agent": "Killjoy", "starting_position": "Mid bottom",
                      "responsibilities": "Holds catwalk", "utility": "Turret, alarmbot"},
                     {"role": "Support", "player": "Rune", "agent": "KAY/O", "starting_position": "A main",
                      "responsibilities": "Flash and trade the entry", "utility": "Flash/drive, ZERO/point"}],
     "utility": "Save Omen's ultimate for the retake.",
     "diagram": {"markers": [
         {"kind": "site", "x": 0.28, "y": 0.28, "label": "A"}, {"kind": "site", "x": 0.73, "y": 0.3, "label": "B"},
         {"kind": "player", "x": 0.2, "y": 0.48, "label": "Jett"}, {"kind": "player", "x": 0.24, "y": 0.56, "label": "Sova"},
         {"kind": "player", "x": 0.47, "y": 0.5, "label": "Omen"}, {"kind": "player", "x": 0.52, "y": 0.62, "label": "Killjoy"},
         {"kind": "player", "x": 0.18, "y": 0.6, "label": "KAY/O"},
         {"kind": "smoke", "x": 0.33, "y": 0.2, "label": "Heaven"}, {"kind": "smoke", "x": 0.4, "y": 0.34, "label": "Tree"},
         {"kind": "utility", "x": 0.26, "y": 0.36, "label": "Dart"},
         {"kind": "path", "x": 0.2, "y": 0.48, "label": "Entry", "points": [[0.2, 0.48], [0.24, 0.38], [0.28, 0.3]]},
         {"kind": "step", "x": 0.22, "y": 0.42, "label": "1"}, {"kind": "step", "x": 0.3, "y": 0.26, "label": "2"}]},
     "links": []},
    {"name": "B retake from market", "map": "Ascent", "side": "defence",
     "objective": "Give B on a heavy hit, then retake together from market and CT.",
     "steps": ["Killjoy lockdown or turret slows the push", "Fall back to market and CT", "Sova dart for info",
               "Omen smokes B main exit", "Swing together on the flash"],
     "assignments": [], "utility": "Keep one flash for the post-plant.",
     "diagram": {"markers": [
         {"kind": "site", "x": 0.73, "y": 0.3, "label": "B"}, {"kind": "player", "x": 0.6, "y": 0.42, "label": "Sova"},
         {"kind": "player", "x": 0.78, "y": 0.48, "label": "Killjoy"}, {"kind": "smoke", "x": 0.82, "y": 0.22, "label": "B main"},
         {"kind": "path", "x": 0.6, "y": 0.42, "label": "Retake", "points": [[0.6, 0.42], [0.67, 0.35], [0.72, 0.3]]},
         {"kind": "step", "x": 0.64, "y": 0.4, "label": "1"}]},
     "links": []},
    {"name": "Fast B with Jett", "map": "Ascent", "side": "attack",
     "objective": "A fast B take off the first pick in B main.",
     "steps": ["Jett dash in on Sova's shock dart", "Omen smokes CT and market", "Plant for open site"],
     "assignments": [], "utility": "", "diagram": None, "links": []},
    {"name": "Hookah default", "map": "Bind", "side": "attack",
     "objective": "Default with two in hookah, then hit whichever site is light.",
     "steps": ["Fade haunt into hookah", "Hold short and hookah for 40 seconds", "Call the hit on info"],
     "assignments": [], "utility": "", "diagram": None, "links": []},
    {"name": "Abyss mid control", "map": "Abyss", "side": "defence",
     "objective": "Hold mid with a crossfire and push for info early.",
     "steps": ["Astra star on mid top", "Killjoy setup B", "Jett takes the early peek"],
     "assignments": [], "utility": "", "diagram": None, "links": []},
]


def write_files(folder: Path, world: PremierWorld, guild_id: str, *, at: datetime | None = None) -> None:
    """The bot's files the demo's website reads directly: agent picks and the playbook."""
    stage = world.current_stage(at or world.now)
    weeks = stage["weeks"]
    current = next((week for week in weeks if week["start"] <= world.today_window.isoformat() <= week["end"]), weeks[0])
    picks: dict[str, Any] = {
        f"week:{guild_id}:{current['start']}:{current['map'].casefold()}": dict(STARTERS),
    }
    later = weeks[weeks.index(current) + 1] if weeks.index(current) + 1 < len(weeks) else None
    if later and later["label"] != "Playoffs":
        picks[f"week:{guild_id}:{later['start']}:{later['map'].casefold()}"] = {"1001": "Jett", "1002": "Sova"}
    write_json(folder / "agents.json", picks)
    service = PlaybookService(folder / "playbooks.json")
    for draft in STRATEGIES:
        service.create(draft)


def seed_state(state: PremierState, world: PremierWorld, guild_id: str) -> None:
    """Availability, the lineup layout, the captain and a few notes, as the team would have entered them."""
    window = _iso(world._window(world.today_window))
    for uid, status in (("1001", "available"), ("1002", "available"), ("1003", "maybe"), ("1007", "available"),
                        ("1008", "available"), ("1010", "unavailable")):
        state.set_availability(window, uid, status)
    stage = world.current_stage(world.now)
    current = next(week for week in stage["weeks"] if week["start"] <= world.today_window.isoformat() <= week["end"])
    key = f"week:{guild_id}:{current['start']}:{current['map'].casefold()}"
    state.save_layout(key, {"order": list(STARTERS), "bench": ["1009", "1010"], "draft": None, "sync_discord": True},
                      0, "1001")
    state.set_config("captain", "1001", "1001")
    atlas = next(entry for entry in world.history if entry["started"] > stage["start"]
                 and world.details[entry["id"]]["teams"][1]["premier_roster"]["name"] == "Atlas")
    state.save_note(f"match:{atlas['id']}", {"text": "Atlas stacked A on defence all game, so late B hits worked. "
                                             "Their Raze lurks B on attack after a loss.",
                                             "vod": "https://example.com/vods/night-shift-vs-atlas"}, 0, "1001")
    state.save_note("map:ascent", {"text": "Atlas stack A on defence. Default first, hit B late."}, 0, "1001")

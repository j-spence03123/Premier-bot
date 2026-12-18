"""JSON for the Premier pages, from one read of the site store plus the editable Premier state.

Like website/views.py, nothing here leaves the server with a PUUID or a Discord ID in it: squad players are their
member slugs, everyone else the Riot ID the match shows. The few Discord IDs the server needs (to check who may
edit what) stay inside :class:`PremierView`.
"""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from collections.abc import Iterable, Sequence
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from website import premier_stats as stats
from website.premier_state import PremierState, read_agents
from website.store import SiteReader
from website.views import NotFound, SiteView

Doc = dict[str, Any]
QUEUE_MINUTES = 60          # a Premier queue window lasts an hour
MATCHDAY_LEAD = timedelta(hours=18)
RECENT = 5
FALLBACK_AGENTS = (
    "Astra", "Breach", "Brimstone", "Chamber", "Clove", "Cypher", "Deadlock", "Fade", "Gekko", "Harbor", "Iso",
    "Jett", "KAY/O", "Killjoy", "Neon", "Omen", "Phoenix", "Raze", "Reyna", "Sage", "Skye", "Sova", "Tejo", "Viper",
    "Vyse", "Waylay", "Yoru",
)
ROLE_ORDER = ("Duelist", "Initiator", "Controller", "Sentinel")


def _when(iso: Any) -> datetime | None:
    try:
        moment = datetime.fromisoformat(str(iso).replace("Z", "+00:00"))
    except ValueError:
        return None
    return moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)


def _iso(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def map_slug(name: str) -> str:
    return "".join(char for char in name.casefold() if char.isalnum()) or "map"


def week_pick_key(week: dict[str, Any], guild_id: str) -> str:
    """The key the bot saves a week's agent picks under in agents.json (services.agents.week_pick_key)."""
    return f"week:{guild_id}:{week['start']}:{week['map'].casefold()}"


def pick_storage_key(data: dict[str, Any], week: dict[str, Any], guild_id: str) -> str:
    """Where the bot reads a week's picks: the week's own key, else the older per-map key (services.agents)."""
    key = week_pick_key(week, guild_id)
    if key in data:
        return key
    wanted = week["map"].strip().casefold()
    return next((name for name in data if name.strip().casefold() == wanted), week["map"])


def lineup_revision(picks: dict[str, str], layout: dict[str, Any]) -> str:
    """A fingerprint of a week's lineup: its Discord picks and the website's layout. A save must name the current one."""
    payload = {"picks": dict(sorted(picks.items())), "layout": layout.get("revision", 0)}
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()[:16]


def agents_by_name(catalog: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """The catalog's agents by lower-case name, each with its ID."""
    return {str(info.get("name") or "").casefold(): {**info, "id": agent_id}
            for agent_id, info in (catalog.get("agents") or {}).items() if info.get("name")}


def agent_art(catalog: dict[str, Any], by_name: dict[str, dict[str, Any]], name: str | None,
              agent_id: str | None = None) -> dict[str, Any] | None:
    """An agent's name, icon, portrait, role and colours, by ID or name; None when neither is known."""
    info = (catalog.get("agents") or {}).get(str(agent_id or "").lower()) or by_name.get(str(name or "").casefold())
    if not info and not name:
        return None
    info = info or {}
    known_id = agent_id or info.get("id")
    icon = info.get("icon") or (f"https://media.valorant-api.com/agents/{known_id}/displayicon.png" if known_id else None)
    portrait = info.get("portrait") or (f"https://media.valorant-api.com/agents/{known_id}/fullportrait.png"
                                        if known_id else None)
    return {"name": name or info.get("name"), "icon": icon, "portrait": portrait, "role": info.get("role"),
            "role_icon": info.get("role_icon"), "colours": info.get("colours") or []}


def agent_choices(catalog: dict[str, Any], by_name: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    """Every agent to pick from, by name: the catalog's, else a built-in list."""
    agents = [agent_art(catalog, by_name, info["name"], info["id"]) for info in by_name.values()]
    if not agents:
        agents = [agent_art(catalog, by_name, name) for name in FALLBACK_AGENTS]
    return sorted((agent for agent in agents if agent), key=lambda agent: str(agent["name"]).casefold())


class PremierView:
    """Premier page builders over one consistent read of the site store."""

    def __init__(self, reader: SiteReader, *, state: PremierState | None = None, agents_file: Path | None = None,
                 guild_id: str = "", viewer_id: str | None = None, now: datetime | None = None):
        self.reader = reader
        self.site = SiteView(reader)
        self.state = state
        self.agents_file = agents_file
        self.guild_id = guild_id
        self.viewer_id = viewer_id
        self.now = now or datetime.now(timezone.utc)
        self.docs: list[Doc] = reader.premier_docs()
        self.team: dict[str, Any] | None = reader.meta_json("premier_team")
        self.configured = bool(reader.meta_json("premier_configured"))
        self.schedule_data: dict[str, Any] = reader.meta_json("premier_schedule") or {}
        self.api_windows: list[dict[str, Any]] = reader.meta_json("premier_windows") or []
        self.managers = set(reader.meta_json("managers") or [])
        self.ids = reader.member_ids()  # member slug -> Discord ID (server-side only)
        self.slug_of = {discord_id: slug for slug, discord_id in self.ids.items()}
        self.member_puuids: dict[str, set[str]] = {}
        for account in self.site.accounts:
            if account["puuid"]:
                self.member_puuids.setdefault(account["member_slug"], set()).add(account["puuid"])
        self.puuid_member = {puuid: slug for slug, puuids in self.member_puuids.items() for puuid in puuids}
        self.maps_by_name = {str(art.get("name") or "").casefold(): art
                             for art in (self.site.catalog.get("maps") or {}).values() if art.get("name")}
        self.agents_by_name = agents_by_name(self.site.catalog)
        self._config: dict[str, Any] | None = None
        self._strategies: list[dict[str, Any]] = []
        self.stages = self._stages()

    # ---------- Small pieces ----------
    @property
    def config(self) -> dict[str, Any]:
        if self._config is None:
            self._config = self.state.config() if self.state else {}
        return self._config

    @property
    def viewer_member(self) -> str | None:
        return self.slug_of.get(self.viewer_id or "")

    @property
    def is_manager(self) -> bool:
        return bool(self.viewer_id) and self.viewer_id in self.managers

    def map_art(self, name: str | None, map_id: str | None = None) -> dict[str, Any]:
        art = (self.site.catalog.get("maps") or {}).get(str(map_id or "").lower()) or \
            self.maps_by_name.get(str(name or "").casefold()) or {}
        label = name or art.get("name") or "Unknown map"
        return {"name": label, "slug": map_slug(label), "splash": art.get("splash"), "list": art.get("list"),
                "minimap": art.get("minimap"), "premier": art.get("premier")}

    def agent(self, name: str | None, agent_id: str | None = None) -> dict[str, Any] | None:
        return agent_art(self.site.catalog, self.agents_by_name, name, agent_id)

    def team_badge(self, info: dict[str, Any] | None) -> dict[str, Any]:
        info = info or {}
        return {"name": info.get("name") or "Unknown team", "tag": info.get("tag"), "icon": info.get("icon")}

    def person(self, slug: str) -> dict[str, Any]:
        member = self.site.members.get(slug) or {}
        return {"member": slug, "display_name": member.get("display_name") or "Former member"}

    def line_ref(self, line: dict[str, Any]) -> dict[str, Any] | None:
        slug = self.puuid_member.get(line["puuid"]) if line["team"] == "us" else None
        return self.person(slug) if slug and slug in self.site.members else None

    def insight(self, key: str, facts: dict[str, Any], fallback: str | None) -> dict[str, Any] | None:
        """The AI's wording when it was written from exactly these facts, else the plain-statistics version."""
        saved = self.reader.insights().get(key)
        if saved and saved["hash"] == stats.facts_hash(facts):
            return {"text": saved["body"], "source": "ai", "generated_at": saved["generated_at"]}
        return {"text": fallback, "source": "stats", "generated_at": None} if fallback else None

    # ---------- Stages ----------
    def _stages(self) -> list[dict[str, Any]]:
        rows = self.reader.premier_stages()
        stages = []
        now = _iso(self.now)
        season_label = ((self.schedule_data.get("season") or {}).get("stage")) or None
        for row in rows:
            current = row["start"] <= now < row["end"]
            label = row["label"] or (season_label if current else None) or _span_label(row["start"], row["end"])
            stages.append({"id": row["id"], "label": label, "start": row["start"], "end": row["end"],
                           "points_required": row["points_required"], "division": row["division_name"],
                           "current": current})
        if not stages:
            first = min((doc["started_at"] for doc in self.docs), default=now)
            stages.append({"id": "season", "label": season_label or "This season", "start": first,
                           "end": "9999-12-31T00:00:00Z", "points_required": None,
                           "division": (self.team or {}).get("division_name"), "current": True})
        if any(not self._stage_of(doc, stages) for doc in self.docs):
            stages.insert(0, {"id": "other", "label": "Other matches", "start": "", "end": "", "points_required": None,
                              "division": None, "current": False})
        return stages

    @staticmethod
    def _stage_of(doc: Doc, stages: Sequence[dict[str, Any]]) -> str | None:
        return next((stage["id"] for stage in stages if stage["start"] and stage["start"] <= doc["started_at"] < stage["end"]),
                    None)

    def stage(self, wanted: str | None) -> dict[str, Any] | None:
        """The stage a page asked for: an ID, "all", or the current (else latest) stage by default."""
        if wanted == "all":
            return None
        found = next((stage for stage in self.stages if stage["id"] == wanted), None)
        return found or next((stage for stage in self.stages if stage["current"]), None) or \
            (self.stages[-1] if self.stages else None)

    def stage_docs(self, stage: dict[str, Any] | None) -> list[Doc]:
        if stage is None:
            return list(self.docs)
        if stage["id"] == "other":
            return [doc for doc in self.docs if not self._stage_of(doc, self.stages)]
        return [doc for doc in self.docs if self._stage_of(doc, self.stages) == stage["id"]]

    def stage_points(self, stage: dict[str, Any] | None, docs: Sequence[Doc]) -> int | None:
        if stage and stage["current"] and isinstance((self.team or {}).get("points"), int):
            return int((self.team or {})["points"])
        known = [doc["points"] for doc in docs if isinstance(doc.get("points"), int) and doc.get("kind") != "tournament"]
        return sum(known) if known else None

    # ---------- Roster ----------
    def roster_slugs(self) -> list[str]:
        """Squad members on the Premier team: linked members whose account is on its roster; without a known roster,
        members who have played its matches."""
        team_puuids = {member["puuid"] for member in (self.team or {}).get("members") or [] if member.get("puuid")}
        slugs = {self.puuid_member[puuid] for puuid in team_puuids if puuid in self.puuid_member}
        if not slugs:
            for doc in self.docs:
                slugs.update(self.puuid_member[line["puuid"]] for line in doc["players"]
                             if line["team"] == "us" and line["puuid"] in self.puuid_member)
        ordered = [slug for slug in self.site.members if slug in slugs]
        return ordered

    def unlinked_roster(self) -> list[dict[str, Any]]:
        return [{"name": member.get("name"), "tag": member.get("tag")} for member in (self.team or {}).get("members") or []
                if member.get("puuid") and member["puuid"] not in self.puuid_member and member.get("name")]

    def member_totals(self, slug: str, docs: Sequence[Doc]) -> tuple[dict[str, Any], list[tuple[Doc, dict[str, Any]]]]:
        pairs = stats.player_lines(docs, self.member_puuids.get(slug, set()))
        return stats.player_totals(pairs), pairs

    def main_agent(self, pairs: Sequence[tuple[Doc, dict[str, Any]]]) -> dict[str, Any] | None:
        counts = Counter(line["agent"] for _, line in pairs if line.get("agent"))
        if not counts:
            return None
        name = counts.most_common(1)[0][0]
        agent_id = next((line.get("agent_id") for _, line in pairs if line.get("agent") == name), None)
        return self.agent(name, agent_id)

    def main_rank(self, slug: str) -> dict[str, Any] | None:
        accounts = [account for account in self.site.accounts if account["member_slug"] == slug]
        main = next((account for account in accounts if account["slot"] == "main"), accounts[0] if accounts else None)
        return self.site.rank(main["rank"]) if main else None

    # ---------- Schedule ----------
    def weeks(self) -> list[dict[str, Any]]:
        """season.json's weeks with their queue windows (UTC), status and results."""
        season = self.schedule_data.get("season") or {}
        queue = self.schedule_data.get("queue") or {}
        today = self.now.date().isoformat()
        weeks = []
        for index, week in enumerate(season.get("weeks") or []):
            if not isinstance(week, dict) or not week.get("start") or not week.get("end") or not week.get("map"):
                continue
            playoffs = "playoff" in str(week["map"]).casefold() or "playoff" in str(week.get("label", "")).casefold()
            windows = self.windows_for(week, queue)
            docs = [doc for doc in self.docs if week["start"] <= doc["started_at"][:10] <= week["end"]]
            status = "completed" if week["end"] < today else "current" if week["start"] <= today else "upcoming"
            weeks.append({
                "index": index, "label": week.get("label") or f"Week {index + 1}", "map": week["map"],
                "art": None if playoffs else self.map_art(week["map"]), "start": week["start"], "end": week["end"],
                "playoffs": playoffs, "status": status, "windows": windows,
                "results": [self.match_row(doc) for doc in docs],
                "record": {key: value for key, value in stats.record(docs).items() if key != "results"},
                "points": sum(doc["points"] for doc in docs if isinstance(doc.get("points"), int)) if docs else None,
            })
        return weeks

    def windows_for(self, week: dict[str, Any], queue: dict[str, Any]) -> list[dict[str, Any]]:
        """The week's queue windows: Riot's own for the team's conference when known, else the server's /setschedule
        days and time in its time zone (so daylight saving is handled by the zone)."""
        api = [window for window in self.api_windows if week["start"] <= window["start"][:10] <= week["end"]]
        if api:
            return [{"start": window["start"], "end": window["end"]} for window in api]
        try:
            zone = ZoneInfo(str(queue.get("timezone")))
            hour, minute = (int(part) for part in str(queue.get("time")).split(":"))
            days = {int(day) for day in queue.get("days") or []}
            first, last = date.fromisoformat(week["start"]), date.fromisoformat(week["end"])
        except (ValueError, TypeError, ZoneInfoNotFoundError):
            return []
        windows = []
        day = first
        while day <= last:
            if day.weekday() in days:
                start = datetime(day.year, day.month, day.day, hour, minute, tzinfo=zone)
                windows.append({"start": _iso(start), "end": _iso(start + timedelta(minutes=QUEUE_MINUTES))})
            day += timedelta(days=1)
        return windows

    def next_window(self, weeks: Sequence[dict[str, Any]]) -> tuple[dict[str, Any], dict[str, Any]] | None:
        """(week, window) for the window that is open now or opens next."""
        now = _iso(self.now)
        for week in weeks:
            for window in week["windows"]:
                if window["end"] > now:
                    return week, window
        return None

    def is_matchday(self, weeks: Sequence[dict[str, Any]]) -> bool:
        found = self.next_window(weeks)
        if not found:
            return False
        start = _when(found[1]["start"])
        return bool(start and start - self.now <= MATCHDAY_LEAD)

    def availability(self, windows: Iterable[str]) -> dict[str, dict[str, str]]:
        """window -> {member slug: status}."""
        if not self.state:
            return {}
        raw = self.state.availability(list(windows))
        return {window: {self.slug_of[discord_id]: status for discord_id, status in answers.items()
                         if discord_id in self.slug_of} for window, answers in raw.items()}

    def window_view(self, window: dict[str, Any], answers: dict[str, str], roster: Sequence[str]) -> dict[str, Any]:
        people = [{**self.person(slug), "status": answers.get(slug)} for slug in roster]
        counts = Counter(person["status"] or "none" for person in people)
        now = _iso(self.now)
        return {**window, "state": "closed" if window["end"] <= now else "open" if window["start"] <= now else "upcoming",
                "mine": answers.get(self.viewer_member or ""), "people": people,
                "counts": {key: counts.get(key, 0) for key in ("available", "maybe", "unavailable", "none")}}

    # ---------- Rows ----------
    def match_row(self, doc: Doc) -> dict[str, Any]:
        return {"id": doc["match_id"], "started_at": doc["started_at"], "map": self.map_art(doc["map_name"], doc["map_id"]),
                "kind": doc.get("kind"), "result": doc["result"], "score": doc["score"],
                "opponent": self.team_badge(doc["opponent"]), "points": doc.get("points")}

    # ---------- Pages ----------
    def context(self, csrf: str) -> dict[str, Any]:
        """What every Premier page needs: the team, the stages to pick from and what the viewer may do."""
        weeks = self.weeks()
        return {
            "configured": self.configured, "team": self.team_view(), "stages": self.stages,
            "current_stage": (self.stage(None) or {}).get("id"),
            "synced_at": self.reader.meta().get("premier_synced_at"),
            "matchday": self.is_matchday(weeks), "viewer": {"member": self.viewer_member, "manager": self.is_manager},
            "csrf": csrf, "has_schedule": bool(weeks), "matches": len(self.docs),
        }

    def team_view(self) -> dict[str, Any] | None:
        if not self.team:
            return None
        team = self.team
        return {"name": team.get("name"), "tag": team.get("tag"), "division": team.get("division_name"),
                "region": team.get("region"), "points": team.get("points"), "place": team.get("place"),
                "wins": team.get("wins"), "losses": team.get("losses"), "icon": team.get("icon")}

    def dashboard(self, stage_id: str | None) -> dict[str, Any]:
        stage = self.stage(stage_id)
        docs = self.stage_docs(stage)
        record = stats.record(docs)
        weeks = self.weeks() if stage is None or stage["current"] else []
        upcoming = self.next_window(weeks)
        points = self.stage_points(stage, docs)
        required = (stage or {}).get("points_required")
        roster = self.roster_slugs()
        next_match = None
        if upcoming:
            week, window = upcoming
            answers = self.availability([window["start"]]).get(window["start"], {})
            next_match = {"week": {key: week[key] for key in ("label", "map", "art", "start", "end", "playoffs")},
                          "window": self.window_view(window, answers, roster)}
        hero_week = upcoming[0] if upcoming else (weeks[-1] if weeks else None)
        facts = stats.team_insight_facts(docs)
        return {
            "stage": stage, "record": record, "points": points,
            "qualification": {"points": points, "required": required,
                              "needed": max(0, required - (points or 0)) if required else None,
                              "progress": min(100, round(100 * (points or 0) / required)) if required else None,
                              "qualified": bool(required and points is not None and points >= required)},
            "hero": {"map": hero_week["art"] if hero_week and hero_week["art"] else
                     (self.map_art(docs[0]["map_name"], docs[0]["map_id"]) if docs else None),
                     "week": hero_week["label"] if hero_week else None},
            "recent": [self.match_row(doc) for doc in docs[:RECENT]], "next": next_match,
            "sides": stats.side_rates(docs),
            "insight": self.insight(f"team:{(stage or {}).get('id', 'all')}", facts,
                                    _season_text(facts)),
        }

    def schedule(self) -> dict[str, Any]:
        weeks = self.weeks()
        roster = self.roster_slugs()
        answers = self.availability(window["start"] for week in weeks for window in week["windows"])
        for week in weeks:
            week["windows"] = [self.window_view(window, answers.get(window["start"], {}), roster) for window in week["windows"]]
        upcoming = self.next_window(weeks)
        queue = self.schedule_data.get("queue") or {}
        return {"weeks": weeks, "next": {"week_index": upcoming[0]["index"], "start": upcoming[1]["start"]} if upcoming else None,
                "stage": (self.schedule_data.get("season") or {}).get("stage"),
                "queue_timezone": queue.get("timezone"), "note": (self.schedule_data.get("season") or {}).get("note"),
                "can_answer": self.viewer_member in roster}

    def lineup(self, week_start: str | None = None) -> dict[str, Any]:
        """A week's lineup: Discord picks (the shared source of truth), the website's order and bench, and a draft."""
        weeks = [week for week in self.weeks() if not week["playoffs"]] or []
        week = next((item for item in weeks if item["start"] == week_start), None) if week_start else None
        if week is None:
            upcoming = self.next_window(weeks)
            week = upcoming[0] if upcoming else next((item for item in weeks if item["status"] != "completed"),
                                                     weeks[-1] if weeks else None)
        roster = self.roster_slugs()
        agents = self.agent_list()
        base = {"weeks": [{"start": item["start"], "label": item["label"], "map": item["map"], "status": item["status"]}
                          for item in weeks], "agents": agents, "can_edit_all": self.is_manager,
                "viewer": self.viewer_member}
        if week is None:
            return {**base, "week": None}
        data = read_agents(self.agents_file) if self.agents_file else {}
        picks = {str(uid): str(agent) for uid, agent in (data.get(pick_storage_key(data, week, self.guild_id)) or {}).items()
                 if str(uid) in self.slug_of}
        layout = self.state.layout(week_pick_key(week, self.guild_id)) if self.state else {"order": [], "bench": [],
                                                                                              "draft": None, "revision": 0}
        revision = lineup_revision(picks, layout)
        draft = layout.get("draft") if isinstance(layout.get("draft"), dict) else None
        window = week["windows"][0]["start"] if week["windows"] else None
        answers = self.availability([window]).get(window, {}) if window else {}
        order = [uid for uid in layout.get("order") or [] if uid in picks] + sorted(
            (uid for uid in picks if uid not in (layout.get("order") or [])), key=lambda uid: self.slug_of[uid])
        docs = self.docs
        stage_docs = self.stage_docs(self.stage(None))

        def slot(uid: str, agent: str) -> dict[str, Any]:
            slug = self.slug_of[uid]
            totals, pairs = self.member_totals(slug, stage_docs)
            return {**self.person(slug), "agent": self.agent(agent), "availability": answers.get(slug),
                    "acs": totals["acs"], "kd": totals["kd"], "captain": self.config.get("captain") == uid}

        starters = [slot(uid, picks[uid]) for uid in order][:5]
        picked = {self.slug_of[uid] for uid in picks}
        bench_order = [self.slug_of[uid] for uid in layout.get("bench") or [] if uid in self.slug_of]
        bench_slugs = [slug for slug in bench_order if slug in roster and slug not in picked] + \
            [slug for slug in roster if slug not in picked and slug not in bench_order]
        bench = []
        for slug in bench_slugs:
            totals, pairs = self.member_totals(slug, stage_docs)
            bench.append({**self.person(slug), "availability": answers.get(slug), "main": self.main_agent(pairs),
                          "acs": totals["acs"], "kd": totals["kd"]})
        on_map = [doc for doc in docs if doc["map_name"].casefold() == week["map"].casefold()]
        comps = stats.compositions(on_map)
        draft_view = None
        if draft:
            draft_view = {"starters": [{**self.person(self.slug_of[uid]), "agent": self.agent(agent)}
                                       for uid, agent in draft.get("picks") or [] if uid in self.slug_of]}
        return {
            **base, "week": {key: week[key] for key in ("start", "label", "map", "art", "status", "end")},
            "window": window, "starters": starters, "bench": bench, "revision": revision,
            "sync_discord": bool(layout.get("sync_discord", True)), "draft": draft_view,
            "updated_at": layout.get("updated_at"),
            "compositions": [{**comp, "agents": [self.agent(name) for name in comp["agents"]]} for comp in comps[:5]],
            "map_record": {key: value for key, value in stats.record(on_map).items() if key != "results"},
            "roster": [self.person(slug) for slug in roster],
        }

    def agent_list(self) -> list[dict[str, Any]]:
        return agent_choices(self.site.catalog, self.agents_by_name)

    def roster(self, stage_id: str | None) -> dict[str, Any]:
        lineup = self.lineup()
        stage = self.stage(stage_id)
        docs = self.stage_docs(stage)
        starters = {item["member"] for item in lineup.get("starters") or []}
        people = []
        for slug in self.roster_slugs():
            totals, pairs = self.member_totals(slug, docs)
            picked = next((item for item in lineup.get("starters") or [] if item["member"] == slug), None)
            agent = picked["agent"] if picked else self.main_agent(pairs)
            people.append({**self.person(slug), "starter": slug in starters, "agent": agent,
                           "role": (agent or {}).get("role"), "rank": self.main_rank(slug),
                           "acs": totals["acs"], "kd": totals["kd"], "matches": totals["matches"],
                           "captain": self.config.get("captain") == self.ids.get(slug),
                           "availability": next((item.get("availability") for item in
                                                 (lineup.get("starters") or []) + (lineup.get("bench") or [])
                                                 if item["member"] == slug), None)})
        order = [item["member"] for item in lineup.get("starters") or []]
        starting = sorted((person for person in people if person["starter"]), key=lambda person: order.index(person["member"]))
        weeks = self.weeks()
        upcoming = self.next_window(weeks)
        return {"stage": stage, "starters": starting, "substitutes": [person for person in people if not person["starter"]],
                "unlinked": self.unlinked_roster(), "week": lineup.get("week"), "window": lineup.get("window"),
                "next": {"week": {key: upcoming[0][key] for key in ("label", "map", "art")}, "window": self.window_view(
                    upcoming[1], self.availability([upcoming[1]["start"]]).get(upcoming[1]["start"], {}), self.roster_slugs())}
                if upcoming else None}

    def matchday(self) -> dict[str, Any]:
        weeks = self.weeks()
        upcoming = self.next_window(weeks)
        lineup = self.lineup(upcoming[0]["start"] if upcoming else None)
        week = lineup.get("week")
        map_name = (week or {}).get("map")
        on_map = [doc for doc in self.docs if map_name and doc["map_name"].casefold() == map_name.casefold()]
        facts = stats.team_insight_facts(on_map)
        best = stats.best_composition(on_map)
        strategies = [item for item in self.strategies() if map_name and item["map"].casefold() == map_name.casefold()]
        window = None
        if upcoming:
            window = self.window_view(upcoming[1], self.availability([upcoming[1]["start"]]).get(upcoming[1]["start"], {}),
                                      self.roster_slugs())
        opponents = [self.team_badge(doc["opponent"]) for doc in on_map[:3]]
        note = self.state.note(f"map:{map_name.casefold()}") if self.state and map_name else None
        return {
            "week": week, "window": window, "region": (self.team or {}).get("region"),
            "starters": lineup.get("starters") or [], "bench": lineup.get("bench") or [],
            "strategies": strategies[:4], "strategy_count": len(strategies),
            "briefing": {"record": {key: value for key, value in stats.record(on_map).items() if key != "results"},
                         "sides": facts["sides"], "pistols": facts["pistols"],
                         "best": {**best, "agents": [self.agent(name) for name in best["agents"]]} if best else None,
                         "recent": [self.match_row(doc) for doc in on_map[:3]], "opponents": opponents,
                         "insight": self.insight(f"map:{map_name.casefold()}", facts,
                                                 stats.deterministic_team_insight(facts, map_name)) if map_name else None,
                         "note": (note or {}).get("body", {}).get("text") if note else None},
        }

    def maps(self, stage_id: str | None) -> dict[str, Any]:
        stage = self.stage(stage_id)
        docs = self.stage_docs(stage)
        season_maps = [week["map"] for week in self.weeks() if not week["playoffs"]]
        rows = {row["map"].casefold(): row for row in stats.map_table(docs)}
        names = list(dict.fromkeys([*(row["map"] for row in rows.values()), *season_maps]))
        cards = []
        for name in names:
            row = rows.get(name.casefold())
            cards.append({"map": self.map_art(name, row["map_id"] if row else None), "matches": row["matches"] if row else 0,
                          "wins": row["wins"] if row else 0, "losses": row["losses"] if row else 0,
                          "draws": row["draws"] if row else 0, "win_rate": row["win_rate"] if row else None,
                          "sides": row["sides"] if row else None, "last_played": row["last_played"] if row else None,
                          "in_season": name in season_maps})
        return {"stage": stage, "maps": cards, "sample": len(docs)}

    def map_detail(self, slug: str, stage_id: str | None) -> dict[str, Any]:
        stage = self.stage(stage_id)
        docs = [doc for doc in self.stage_docs(stage) if map_slug(doc["map_name"]) == slug]
        name = docs[0]["map_name"] if docs else next(
            (art["name"] for art in self.maps_by_name.values() if map_slug(str(art.get("name"))) == slug), None)
        if not name:
            name = next((week["map"] for week in self.weeks() if map_slug(week["map"]) == slug), None)
        if not name:
            raise NotFound("No such map")
        facts = stats.team_insight_facts(docs)
        players = []
        for member in self.roster_slugs():
            totals, pairs = self.member_totals(member, docs)
            if totals["matches"]:
                players.append({**self.person(member), **totals, "agent": self.main_agent(pairs)})
        players.sort(key=lambda row: -(row["acs"] or 0))
        best = stats.best_composition(docs)
        return {
            "stage": stage, "map": self.map_art(name, docs[0]["map_id"] if docs else None),
            "record": stats.record(docs), "sides": facts["sides"], "pistols": facts["pistols"],
            "best": {**best, "agents": [self.agent(agent) for agent in best["agents"]]} if best else None,
            "compositions": [{**comp, "agents": [self.agent(agent) for agent in comp["agents"]]}
                             for comp in stats.compositions(docs)[:5]],
            "agents": [{**row, "agent": self.agent(row["agent"], row["agent_id"])} for row in stats.agent_frequency(docs)],
            "recent": [self.match_row(doc) for doc in docs[:8]], "players": players,
            "insight": self.insight(f"map:{name.casefold()}", facts, stats.deterministic_team_insight(facts, name)),
            "strategies": len([item for item in self.strategies() if item["map"].casefold() == name.casefold()]),
            "min_sample": stats.MIN_SAMPLE,
        }

    def player(self, slug: str, stage_id: str | None) -> dict[str, Any]:
        if slug not in self.site.members or slug not in self.member_puuids:
            raise NotFound("No such squad member")
        stage = self.stage(stage_id)
        docs = self.stage_docs(stage)
        totals, pairs = self.member_totals(slug, docs)
        agents: dict[str, dict[str, Any]] = {}
        for doc, line in pairs:
            if not line.get("agent"):
                continue
            entry = agents.setdefault(line["agent"], {"id": line.get("agent_id"), "totals": stats.blank_totals()})
            stats.add_line(entry["totals"], line, doc["result"])
        pool = sorted(({"agent": self.agent(name, entry["id"]), **stats.finish_totals(entry["totals"])}
                       for name, entry in agents.items()), key=lambda row: (-row["matches"], -(row["acs"] or 0)))
        maps: dict[str, dict[str, Any]] = {}
        for doc, line in pairs:
            entry = maps.setdefault(doc["map_name"], {"id": doc["map_id"], "totals": stats.blank_totals()})
            stats.add_line(entry["totals"], line, doc["result"])
        map_rows = sorted(({"map": self.map_art(name, entry["id"]), **stats.finish_totals(entry["totals"])}
                           for name, entry in maps.items()), key=lambda row: -row["matches"])
        series = [{"id": doc["match_id"], "started_at": doc["started_at"], "map": doc["map_name"], "acs": line["acs"],
                   "result": doc["result"], "opponent": doc["opponent"]["name"]} for doc, line in reversed(pairs)]
        recent = [{**self.match_row(doc), "agent": self.agent(line.get("agent"), line.get("agent_id")),
                   "k": line["k"], "d": line["d"], "a": line["a"], "acs": line["acs"], "adr": line["adr"]}
                  for doc, line in pairs[:10]]
        hero_map = self.map_art(pairs[0][0]["map_name"], pairs[0][0]["map_id"]) if pairs else None
        name = self.person(slug)["display_name"]
        return {
            "stage": stage, "player": self.person(slug), "captain": self.config.get("captain") == self.ids.get(slug),
            "agent": pool[0]["agent"] if pool else None, "role": (pool[0]["agent"] or {}).get("role") if pool else None,
            "rank": self.main_rank(slug), "totals": totals, "agents": pool, "maps": map_rows, "series": series,
            "recent": recent, "hero_map": hero_map, "insight": _player_text(name, totals, stage),
            "roster": [self.person(member) for member in self.roster_slugs()],
        }

    def strategies(self) -> list[dict[str, Any]]:
        return self._strategies

    def set_strategies(self, items: list[dict[str, Any]]) -> None:
        self._strategies = items

    def playbook(self) -> dict[str, Any]:
        favourites = self.state.favourites(self.viewer_id) if self.state and self.viewer_id else set()
        items = [{**item, "favourite": item["id"] in favourites} for item in self.strategies()]
        season_maps = [week["map"] for week in self.weeks() if not week["playoffs"]]
        names = list(dict.fromkeys([*season_maps, *(item["map"] for item in items)]))
        agents = {str(agent["name"]).casefold(): agent for agent in self.agent_list()}
        return {"maps": [{**self.map_art(name), "count": sum(item["map"].casefold() == name.casefold() for item in items)}
                         for name in names], "strategies": items, "can_edit": self.is_manager,
                "agents": list(agents.values())}

    def scout(self, wanted: str | None) -> dict[str, Any]:
        reports = self.reader.scout_reports()
        opponents: dict[str, dict[str, Any]] = {}
        for doc in self.docs:
            opponent = doc["opponent"]
            key = f"{str(opponent.get('name') or '').casefold()}#{str(opponent.get('tag') or '').casefold()}"
            entry = opponents.setdefault(key, {"key": key, **self.team_badge(opponent), "meetings": 0, "wins": 0,
                                               "last": doc["started_at"], "scouted": key in reports})
            entry["meetings"] += 1
            entry["wins"] += doc["result"] == "win"
        known = [{"key": key, **self.team_badge(report.get("team")), "meetings": 0, "wins": 0,
                  "last": report.get("fetched_at"), "scouted": True} for key, report in reports.items()
                 if key not in opponents]
        chosen = None
        if wanted:
            key = wanted.casefold()
            report = reports.get(key)
            meetings = [doc for doc in self.docs if
                        f"{str(doc['opponent'].get('name') or '').casefold()}#{str(doc['opponent'].get('tag') or '').casefold()}" == key]
            if report or meetings:
                facts = {"record": (report or {}).get("record"), "maps": (report or {}).get("maps"),
                         "form": (report or {}).get("form")}
                chosen = {"key": key, "report": self._report_view(report) if report else None,
                          "head_to_head": {"record": {k: v for k, v in stats.record(meetings).items() if k != "results"},
                                           "matches": [self.match_row(doc) for doc in meetings[:5]]},
                          "team": self.team_badge(meetings[0]["opponent"]) if meetings else self.team_badge(
                              (report or {}).get("team")),
                          "insight": self.insight(f"scout:{key}", facts, _scout_text(report)) if report else None}
        requests = self.state.scout_requests(10) if self.state else []
        return {"opponents": sorted(opponents.values(), key=lambda row: row["last"], reverse=True)[:12] + known[:12],
                "selected": chosen, "can_request": self.is_manager,
                "requests": [{key: item[key] for key in ("name", "tag", "requested_at", "status", "finished_at", "message")}
                             for item in requests]}

    def _report_view(self, report: dict[str, Any]) -> dict[str, Any]:
        return {**report, "maps": [{**row, "art": self.map_art(row["map"], row.get("map_id"))} for row in report.get("maps") or []],
                "likely_lineup": [{**row, "agent": self.agent(row.get("agent"), row.get("agent_id"))}
                                  for row in report.get("likely_lineup") or []],
                "others": [{**row, "agent": self.agent(row.get("agent"), row.get("agent_id"))} for row in report.get("others") or []],
                "agents": [{**row, "art": self.agent(row.get("agent"), row.get("agent_id"))} for row in report.get("agents") or []],
                "matches": [{**row, "art": self.map_art(row.get("map"), row.get("map_id"))} for row in report.get("matches") or []]}

    def match(self, match_id: str) -> dict[str, Any]:
        doc = next((item for item in self.docs if item["match_id"] == match_id), None)
        if doc is None:
            raise NotFound("No such Premier match")
        week = next((week for week in self.weeks() if week["start"] <= doc["started_at"][:10] <= week["end"]), None)
        recap = self.reader.recaps([match_id]).get(match_id)
        players = []
        for line in doc["players"]:
            players.append({key: line.get(key) for key in ("name", "tag", "team", "k", "d", "a", "acs", "adr", "kast", "fk",
                                                            "fd", "hs", "clutches", "sides", "multi")}
                           | {"agent": self.agent(line.get("agent"), line.get("agent_id")), "player": self.line_ref(line),
                              "tier": self.site.tier(line.get("tier"))})
        names = {line["puuid"]: (self.line_ref(line) or {}).get("display_name") or line["name"] for line in doc["players"]}
        rounds = [{**row, "clutch": {**row["clutch"], "player": names.get(row["clutch"]["player"], "Unknown")}
                   if row.get("clutch") else None} for row in doc.get("rounds") or []]
        top = sorted((line for line in doc["players"] if line["team"] == "us"), key=lambda line: -line["acs"])[:2]
        facts = {"map": doc["map_name"], "result": doc["result"], "score": doc["score"], "opponent": doc["opponent"]["name"],
                 "top": [{"name": names[line["puuid"]], "kills": line["k"], "acs": line["acs"]} for line in top],
                 "turning_points": stats.turning_points(doc)}
        note: dict[str, Any] = (self.state.note(f"match:{match_id}") if self.state
                                else {"body": {}, "revision": 0, "updated_at": None})
        stage = next((stage for stage in self.stages if self._stage_of(doc, self.stages) == stage["id"]), None)
        return {
            **self.match_row(doc), "us": self.team_badge(doc["us"]), "duration_ms": doc.get("duration_ms"),
            "week": week["label"] if week else None, "stage": stage["label"] if stage else None,
            "players": players, "rounds": rounds, "economy": stats.economy_summary(doc),
            "turning_points": facts["turning_points"],
            "clutches": [row for row in rounds if row.get("clutch") and row["clutch"]["won"]],
            "recap": {"headline": recap["headline"], "body": recap["body"]} if recap else None,
            "insight": self.insight(f"match:{match_id}", facts, _match_text(facts)),
            "notes": {"text": note["body"].get("text") or "", "vod": note["body"].get("vod") or "",
                      "revision": note["revision"], "updated_at": note.get("updated_at")},
            "can_edit": self.is_manager,
        }

    def history(self) -> dict[str, Any]:
        placements = self.config.get("placements") or {}
        rows = []
        for stage in reversed(self.stages):
            docs = self.stage_docs(stage)
            if not docs and not stage["current"]:
                continue
            league = [doc for doc in docs if doc.get("kind") != "tournament"]
            playoffs = sorted((doc for doc in docs if doc.get("kind") == "tournament"), key=lambda doc: doc["started_at"])
            record = stats.record(league)
            finish, source = placements.get(stage["id"]), "manager"
            if not finish:
                finish, source = _inferred_finish(playoffs, stage["current"]), "results"
            rows.append({"stage": stage, "record": {k: v for k, v in record.items() if k != "results"},
                         "points": self.stage_points(stage, league), "finish": finish, "finish_source": source,
                         "playoffs": len(playoffs) > 0, "awards": self.awards(docs)})
        titles = sum(row["finish"] == "Champions" for row in rows)
        all_record = stats.record(self.docs)
        best = next((row for row in rows if row["finish"] == "Champions"), None) or \
            min(rows, key=lambda row: _finish_rank(row["finish"]), default=None)
        return {"stages": rows, "totals": {"stages": len(rows), "playoffs": sum(row["playoffs"] for row in rows),
                                           "titles": titles, "wins": all_record["wins"], "losses": all_record["losses"],
                                           "draws": all_record["draws"]},
                "best": best, "matches": [{**self.match_row(doc), "stage": self._stage_of(doc, self.stages)}
                                          for doc in self.docs], "can_edit": self.is_manager,
                "insight": None}

    def awards(self, docs: Sequence[Doc]) -> list[dict[str, Any]]:
        """Stage awards from at least MIN_SAMPLE matches each: best ACS, K/D, KAST, opening duels and clutches."""
        rows = []
        for slug in self.roster_slugs() or list(self.member_puuids):
            totals, _ = self.member_totals(slug, docs)
            if totals["matches"] >= stats.MIN_SAMPLE:
                rows.append((slug, totals))
        awards = []
        for title, key, unit in (("Stage MVP", "acs", "ACS"), ("Sharpshooter", "kd", "K/D"), ("Mr Reliable", "kast", "% KAST"),
                                 ("Entry king", "fk", "first kills"), ("Clutch master", "clutches", "clutches")):
            ranked = [row for row in rows if row[1].get(key) is not None]
            if ranked:
                slug, totals = max(ranked, key=lambda row: row[1][key])
                if totals[key]:
                    awards.append({"title": title, **self.person(slug), "value": totals[key], "unit": unit,
                                   "matches": totals["matches"]})
        return awards


# ---------- Plain-statistics insights ----------
def _span_label(start: str, end: str) -> str:
    first, last = _when(start), _when(end)
    if not first or not last:
        return "Premier stage"
    return f"{first.strftime('%b %Y')} – {last.strftime('%b %Y')}"


def _season_text(facts: dict[str, Any]) -> str | None:
    record = facts["record"]
    if not record["matches"]:
        return None
    text = f"{record['wins']}W {record['losses']}L this stage with a {record['round_diff']:+d} round difference."
    extra = stats.deterministic_team_insight(facts)
    return f"{text} {extra}" if extra and "stronger" in extra else text


def _match_text(facts: dict[str, Any]) -> str | None:
    score = facts["score"]
    verb = {"win": "Beat", "loss": "Lost to", "draw": "Drew with"}[facts["result"]]
    text = f"{verb} {facts['opponent']} {score['us']}–{score['them']} on {facts['map']}."
    if facts["top"]:
        top = facts["top"][0]
        text += f" {top['name']} led the team with {top['kills']} kills and {top['acs']} ACS."
    return text


def _scout_text(report: dict[str, Any] | None) -> str | None:
    if not report or not report.get("sample"):
        return None
    maps = [row for row in report.get("maps") or [] if row["games"]]
    text = f"{report['record']['wins']}W {report['record']['losses']}L across the {report['sample']} matches looked at."
    if maps:
        weakest = min(maps, key=lambda row: (row["win_rate"] or 0, -row["games"]))
        text += f" Their weakest map here is {weakest['map']} ({weakest['wins']}W {weakest['losses']}L)."
    lineup = report.get("likely_lineup") or []
    if lineup and lineup[0].get("agent"):
        text += f" {lineup[0]['name']} plays the most, mostly on {lineup[0]['agent']}."
    return text


def _player_text(name: str, totals: dict[str, Any], stage: dict[str, Any] | None) -> dict[str, Any] | None:
    if not totals["matches"]:
        return None
    when = "this stage" if stage and stage.get("current") else "in these matches"
    if totals["opening"] is not None and totals["fk"] + totals["fd"] >= 5:
        text = f"{name} won {totals['opening']}% of opening duels {when}."
    elif totals["kast"] is not None:
        text = f"{name} had a kill, assist, survived or was traded in {totals['kast']}% of rounds {when}."
    else:
        text = f"{name} averaged {totals['acs']} ACS {when}."
    if totals["matches"] < stats.MIN_SAMPLE:
        text += f" Only {totals['matches']} match{'es' if totals['matches'] != 1 else ''} so far."
    return {"text": text, "source": "stats", "generated_at": None}


FINISHES = ("Champions", "Final", "Semi-finals", "Quarter-finals", "Playoffs", "Regular season", "In progress")


def _finish_rank(finish: Any) -> int:
    return FINISHES.index(finish) if finish in FINISHES else len(FINISHES)


def _inferred_finish(playoffs: Sequence[Doc], current: bool) -> str:
    """The playoff finish the stored results show: champions after winning every playoff match, otherwise the round
    the team went out in (an eight-team bracket: quarter-finals, semi-finals, final)."""
    if not playoffs:
        return "In progress" if current else "Regular season"
    if all(doc["result"] == "win" for doc in playoffs) and len(playoffs) >= 3:
        return "Champions"
    if playoffs[-1]["result"] == "win":
        return "In progress" if current else "Playoffs"
    return ("Quarter-finals", "Semi-finals", "Final")[min(len(playoffs) - 1, 2)]


def insight_requests(reader: SiteReader) -> list[tuple[str, dict[str, Any], str]]:
    """(key, facts, facts hash) for every insight the pages can show an AI version of, most useful first. The bot
    asks the AI to word these; the pages show its text only while the facts still hash the same."""
    view = PremierView(reader)
    wanted: list[tuple[str, dict[str, Any]]] = []
    weeks = view.weeks()
    upcoming = view.next_window(weeks)
    maps = [upcoming[0]["map"]] if upcoming and not upcoming[0]["playoffs"] else []
    maps += [doc["map_name"] for doc in view.docs]
    for name in dict.fromkeys(maps):
        docs = [doc for doc in view.docs if doc["map_name"].casefold() == name.casefold()]
        if docs:
            wanted.append((f"map:{name.casefold()}", stats.team_insight_facts(docs)))
    stage = view.stage(None)
    if stage:
        wanted.append((f"team:{stage['id']}", stats.team_insight_facts(view.stage_docs(stage))))
    for key, report in reader.scout_reports().items():
        wanted.append((f"scout:{key}", {"record": report.get("record"), "maps": report.get("maps"),
                                        "form": report.get("form")}))
    for doc in view.docs[:5]:
        detail = view.match(doc["match_id"])
        names = {line["puuid"]: (view.line_ref(line) or {}).get("display_name") or line["name"] for line in doc["players"]}
        top = sorted((line for line in doc["players"] if line["team"] == "us"), key=lambda line: -line["acs"])[:2]
        facts = {"map": doc["map_name"], "result": doc["result"], "score": doc["score"], "opponent": doc["opponent"]["name"],
                 "top": [{"name": names[line["puuid"]], "kills": line["k"], "acs": line["acs"]} for line in top],
                 "turning_points": detail["turning_points"]}
        wanted.append((f"match:{doc['match_id']}", facts))
    return [(key, facts, stats.facts_hash(facts)) for key, facts in wanted]


def calendar(weeks: Sequence[dict[str, Any]], team_name: str, now: datetime) -> str:
    """The season's queue windows as an iCalendar file."""
    stamp = now.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Premier Bot//Premier schedule//EN", "CALSCALE:GREGORIAN",
             f"X-WR-CALNAME:{_ics_text(team_name)} Premier"]
    for week in weeks:
        for window in week["windows"]:
            start, end = _when(window["start"]), _when(window["end"])
            if not start or not end:
                continue
            title = f"Premier · {week['label']} · {week['map']}"
            lines += ["BEGIN:VEVENT", f"UID:{start.strftime('%Y%m%dT%H%M%SZ')}-{map_slug(week['map'])}@premier-bot",
                      f"DTSTAMP:{stamp}", f"DTSTART:{start.astimezone(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}",
                      f"DTEND:{end.astimezone(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}", f"SUMMARY:{_ics_text(title)}",
                      f"DESCRIPTION:{_ics_text(f'{team_name} queue window')}", "END:VEVENT"]
    lines.append("END:VCALENDAR")
    return "\r\n".join(lines) + "\r\n"


def _ics_text(text: str) -> str:
    return text.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")

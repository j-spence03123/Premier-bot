"""JSON for the VOD review pages, from one read of the site store plus the VOD store.

Like the other views, nothing here leaves the server with a Discord ID in it: people are member slugs, with a
display name, and anyone no longer on the site is shown by the name they had when they wrote.
"""

from __future__ import annotations

from typing import Any

from website.premier_views import agent_art, agent_choices, agents_by_name, map_slug
from website.store import SiteReader
from website.views import NotFound, SiteView
from website.vod_state import VodStore


class VodView:
    def __init__(self, reader: SiteReader, store: VodStore, *, viewer_id: str | None = None):
        self.reader = reader
        self.store = store
        self.site = SiteView(reader)
        self.viewer_id = viewer_id
        self.ids = {slug: discord_id for slug, discord_id in reader.member_ids().items()
                    if slug in self.site.members}  # member slug -> Discord ID (server-side only)
        self.slug_of = {discord_id: slug for slug, discord_id in self.ids.items()}
        self.managers = set(reader.meta_json("managers") or [])
        self.by_name = agents_by_name(self.site.catalog)
        self.maps_by_name = {str(art.get("name") or "").casefold(): art
                             for art in (self.site.catalog.get("maps") or {}).values() if art.get("name")}

    # ---------- Who may do what ----------
    @property
    def viewer_member(self) -> str | None:
        return self.slug_of.get(self.viewer_id or "")

    @property
    def is_manager(self) -> bool:
        return bool(self.viewer_id) and self.viewer_id in self.managers

    def can_edit_vod(self, vod: dict[str, Any]) -> bool:
        """The person who posted it, the player it's of, and managers."""
        return bool(self.viewer_id) and (self.is_manager or self.viewer_id in (vod["posted_by"], vod["player_id"]))

    def can_edit_comment(self, comment: dict[str, Any]) -> bool:
        return bool(self.viewer_id) and not comment["deleted"] and comment["author_id"] == self.viewer_id

    def can_delete_comment(self, comment: dict[str, Any]) -> bool:
        return self.can_edit_comment(comment) or (self.is_manager and not comment["deleted"])

    # ---------- Small pieces ----------
    def person(self, discord_id: str, fallback: str) -> dict[str, Any]:
        slug = self.slug_of.get(discord_id)
        if slug:
            return {"member": slug, "display_name": self.site.members[slug]["display_name"]}
        return {"member": None, "display_name": fallback or "Former member"}

    def agent(self, name: str) -> dict[str, Any] | None:
        return agent_art(self.site.catalog, self.by_name, name)

    def agents(self) -> list[dict[str, Any]]:
        return agent_choices(self.site.catalog, self.by_name)

    def map_art(self, name: str | None) -> dict[str, Any] | None:
        if not name:
            return None
        art = self.maps_by_name.get(name.casefold()) or {}
        return {"name": name, "slug": map_slug(name), "splash": art.get("splash"), "list": art.get("list")}

    def map_names(self) -> list[str]:
        """Maps to choose from: the catalog's playable maps (those with a minimap, so not the Range)."""
        return sorted({str(art["name"]) for art in self.maps_by_name.values() if art.get("minimap")}, key=str.casefold)

    def players(self) -> list[dict[str, Any]]:
        return [{"member": slug, "display_name": member["display_name"]} for slug, member in self.site.members.items()
                if slug in self.ids]

    def viewer(self, csrf: str) -> dict[str, Any]:
        return {"member": self.viewer_member, "manager": self.is_manager, "csrf": csrf}

    def summary(self, vod: dict[str, Any]) -> dict[str, Any]:
        return {
            "id": vod["id"], "video_id": vod["video_id"], "title": vod["title"],
            "agent": self.agent(vod["agent"]), "map": self.map_art(vod["map"]), "played_on": vod["played_on"],
            "player": self.person(vod["player_id"], "Former member"),
            "posted_by": self.person(vod["posted_by"], vod["posted_by_name"]),
            "created_at": vod["created_at"], "updated_at": vod["updated_at"],
            "comments": vod.get("comments", 0), "last_comment_at": vod.get("last_comment_at"),
        }

    # ---------- Pages ----------
    def index(self, csrf: str, player: str | None = None) -> dict[str, Any]:
        """Every VOD (or one player's), newest game first, and what the filters and the post form offer."""
        if player is not None and player not in self.ids:
            raise NotFound("No such squad member")
        rows = self.store.vods(player_id=self.ids[player] if player else None)
        return {"viewer": self.viewer(csrf), "vods": [self.summary(row) for row in rows], "agents": self.agents(),
                "maps": self.map_names(), "players": self.players()}

    def vod(self, vod_id: int, csrf: str) -> dict[str, Any]:
        row = self.store.vod(vod_id)
        if row is None:
            raise NotFound("That VOD doesn't exist, or it was deleted")
        threads: dict[int, dict[str, Any]] = {}
        order: list[dict[str, Any]] = []
        for comment in self.store.comments(vod_id):
            shown = {
                "id": comment["id"], "author": self.person(comment["author_id"], comment["author_name"]),
                "body": comment["body"], "at": comment["at_seconds"], "created_at": comment["created_at"],
                "edited_at": comment["edited_at"], "deleted": bool(comment["deleted"]),
                "can_edit": self.can_edit_comment(comment), "can_delete": self.can_delete_comment(comment),
            }
            if comment["parent_id"] and comment["parent_id"] in threads:
                threads[comment["parent_id"]]["replies"].append(shown)
            else:
                threads[comment["id"]] = {**shown, "replies": []}
                order.append(threads[comment["id"]])
        same_agent = [item for item in self.store.vods(player_id=row["player_id"])
                      if item["agent"].casefold() == row["agent"].casefold()]
        return {
            "viewer": self.viewer(csrf),
            "vod": {**self.summary({**row, "comments": sum(not item["deleted"] for item in threads.values()) +
                                    sum(len(item["replies"]) for item in order)}),
                    "description": row["description"], "revision": row["revision"], "can_edit": self.can_edit_vod(row)},
            "comments": order,
            "timeline": [self.summary(item) for item in same_agent],
            "agents": self.agents(), "maps": self.map_names(), "players": self.players(),
        }

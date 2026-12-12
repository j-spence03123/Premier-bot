"""The match feed's recaps, kept so the website can show them next to each match.

A recap is drawn into the match card image and otherwise not kept. When the feed posts a card, it saves the
recap as the card showed it: the headline and text with the server's names for the squad. The website sync copies
them into the site store, which keeps them, so entries older than ``RETENTION`` are dropped on every write.

Store layout: ``{match_id: {"started": iso, "posts": {guild_key: {"headline", "body", "ai", "tone", "posted_at"}}}}``.
"""

from datetime import datetime, timedelta
from typing import Any

from utils.formatting import parse_time

RETENTION = timedelta(days=14)


def record_recap(store: dict[str, Any], match_id: str, started: datetime, guild_key: str, recap: dict[str, Any],
                 tone: str, now: datetime) -> dict[str, Any]:
    """Add one server's recap of a match to ``store`` in place and drop entries past retention. Returns ``store``."""
    headline, body = str(recap.get("headline") or "").strip(), str(recap.get("body") or "").strip()
    if headline or body:
        entry = store.get(str(match_id))
        if not isinstance(entry, dict) or not isinstance(entry.get("posts"), dict):
            entry = store[str(match_id)] = {"started": started.isoformat(), "posts": {}}
        entry["posts"][str(guild_key)] = {"headline": headline, "body": body, "ai": bool(recap.get("ai")),
                                          "tone": tone, "posted_at": now.isoformat()}
    cutoff = now - RETENTION
    for key in [key for key, entry in store.items()
                if not isinstance(entry, dict) or not _recent(entry.get("started"), cutoff)]:
        del store[key]
    return store


def _recent(started: Any, cutoff: datetime) -> bool:
    when = parse_time(started)
    return isinstance(when, datetime) and when.tzinfo is not None and when >= cutoff


def pick_recaps(store: Any, guild_key: str) -> dict[str, dict[str, Any]]:
    """``{match_id: {"headline", "body", "ai"}}``: this server's recap of each match it posted one for.

    Only ``guild_key``'s own recaps are picked: another server's recap uses that server's names and tone, so a match
    this server didn't post a recap for goes without one.
    """
    picked: dict[str, dict[str, Any]] = {}
    for match_id, entry in (store if isinstance(store, dict) else {}).items():
        posts = entry.get("posts") if isinstance(entry, dict) else None
        if not isinstance(posts, dict):
            continue
        post = posts.get(str(guild_key))
        if not isinstance(post, dict) or not (post.get("headline") or post.get("body")):
            continue
        picked[str(match_id)] = {"headline": post.get("headline") or "", "body": post.get("body") or "",
                                 "ai": bool(post.get("ai"))}
    return picked

"""Riot account identifier parsing."""

from collections.abc import Mapping
from typing import Any


def split_riot_id(text: str | None) -> tuple[str, str] | None:
    name, sep, tag = (text or "").strip().rpartition("#")
    return (name.strip(), tag.strip()) if sep and name.strip() and tag.strip() else None


def riot_key(account: Mapping[str, Any]) -> str:
    """Case-folded ``name#tag`` that identifies a linked account or a match player, e.g. ``"friend#euw"``."""
    return f"{account.get('name', '')}#{account.get('tag', '')}".casefold()

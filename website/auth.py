"""Discord sign-in for the website, and the server-side sessions it creates.

Sign-in uses Discord OAuth2 with the ``identify`` and ``guilds.members.read`` scopes, and only someone Discord
confirms is a member of the website's server gets a session. Someone who has joined but not yet passed the server's
membership screening doesn't count. Membership is checked again every few minutes
while they use the site, so leaving the server ends their access.

The browser holds only a random session cookie. The session itself, with the user's Discord ID and OAuth tokens,
stays in ``site_sessions.sqlite3`` on the server, keyed by a hash of that cookie. Only the site's own user can
read that file.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import os
import secrets
import sqlite3
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

import aiohttp

logger = logging.getLogger(__name__)

DISCORD_API = "https://discord.com/api/v10"
AUTHORIZE_URL = "https://discord.com/oauth2/authorize"
SCOPES = "identify guilds.members.read"
SESSION_SECONDS = 7 * 86400
RECHECK_SECONDS = 10 * 60        # how often a session's server membership is confirmed again
OUTAGE_GRACE_SECONDS = 60 * 60   # keep serving a recently confirmed member while Discord can't be reached
LONGEST_PAUSE_SECONDS = 10 * 60  # the longest one rate limit answer stops the site from asking Discord

SESSION_SCHEMA = """
CREATE TABLE IF NOT EXISTS sessions (
    id TEXT PRIMARY KEY, user_id TEXT NOT NULL, display_name TEXT NOT NULL, access_token TEXT NOT NULL,
    refresh_token TEXT, token_expires_at REAL NOT NULL, verified_at REAL NOT NULL, expires_at REAL NOT NULL);
"""


class DiscordUnavailable(RuntimeError):
    """Discord couldn't be asked (network error, rate limit or outage); this says nothing about membership."""


@dataclass
class Session:
    id: str
    user_id: str
    display_name: str
    access_token: str
    refresh_token: str | None
    token_expires_at: float
    verified_at: float
    expires_at: float


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


class SessionStore:
    """Sessions in a small SQLite file owned by the web server."""

    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._make_private()
        with self._db() as db:
            db.executescript(SESSION_SCHEMA)

    def _make_private(self) -> None:
        """Create the file readable by its owner only, and tighten an older one: it holds members' Discord tokens.

        SQLite gives its journal files the database file's permissions, so they stay private too.
        """
        try:
            os.close(os.open(self.path, os.O_CREAT | os.O_WRONLY, 0o600))
            os.chmod(self.path, 0o600)
        except OSError as exc:
            logger.warning("Couldn't make %s private: %s", self.path, exc)

    @contextmanager
    def _db(self) -> Iterator[sqlite3.Connection]:
        db = sqlite3.connect(self.path)
        try:
            db.execute("PRAGMA busy_timeout=5000")
            with db:  # commits, or rolls back on error
                yield db
        finally:
            db.close()

    def create(self, user_id: str, display_name: str, token: dict[str, Any], now: float | None = None) -> str:
        """Start a session and return the cookie value for it."""
        now = time.time() if now is None else now
        cookie = secrets.token_urlsafe(32)
        with self._db() as db:
            db.execute("DELETE FROM sessions WHERE expires_at < ?", (now,))
            db.execute("INSERT INTO sessions VALUES (?, ?, ?, ?, ?, ?, ?, ?)", (
                _hash(cookie), user_id, display_name, token["access_token"], token.get("refresh_token"),
                now + float(token.get("expires_in") or 0), now, now + SESSION_SECONDS))
        return cookie

    def get(self, cookie: str | None, now: float | None = None) -> Session | None:
        if not cookie:
            return None
        now = time.time() if now is None else now
        with self._db() as db:
            row = db.execute("SELECT * FROM sessions WHERE id = ?", (_hash(cookie),)).fetchone()
        if not row:
            return None
        session = Session(*row)
        if session.expires_at < now:
            self.delete(cookie)
            return None
        return session

    def update(self, session: Session) -> None:
        with self._db() as db:
            db.execute("UPDATE sessions SET display_name = ?, access_token = ?, refresh_token = ?, "
                       "token_expires_at = ?, verified_at = ? WHERE id = ?",
                       (session.display_name, session.access_token, session.refresh_token, session.token_expires_at,
                        session.verified_at, session.id))

    def delete(self, cookie: str | None) -> None:
        if cookie:
            self.delete_id(_hash(cookie))

    def delete_id(self, session_id: str) -> None:
        with self._db() as db:
            db.execute("DELETE FROM sessions WHERE id = ?", (session_id,))


class DiscordOAuth:
    """The few Discord OAuth2 calls sign-in needs."""

    def __init__(self, http: aiohttp.ClientSession, client_id: str, client_secret: str, redirect_uri: str,
                 guild_id: str):
        self.http = http
        self.client_id = client_id
        self.client_secret = client_secret
        self.redirect_uri = redirect_uri
        self.guild_id = guild_id
        self._paused_until = 0.0

    def _check_pause(self) -> None:
        if time.monotonic() < self._paused_until:
            raise DiscordUnavailable("Discord asked the site to slow down")

    def _check_rate_limit(self, response: aiohttp.ClientResponse) -> None:
        """Stop asking for as long as Discord says. The bot shares this machine's address, and Discord blocks an
        address that keeps asking after being told to wait."""
        if response.status != 429:
            return
        try:
            wait = float(response.headers.get("Retry-After") or 0)
        except ValueError:
            wait = 0
        self._paused_until = time.monotonic() + min(max(wait, 1), LONGEST_PAUSE_SECONDS)
        raise DiscordUnavailable("Discord rate limited the site")

    def authorize_url(self, state: str) -> str:
        return AUTHORIZE_URL + "?" + urlencode({
            "client_id": self.client_id, "redirect_uri": self.redirect_uri, "response_type": "code",
            "scope": SCOPES, "state": state, "prompt": "none",
        })

    async def _token(self, data: dict[str, str]) -> dict[str, Any] | None:
        """A token response, or None when Discord refused the code or refresh token."""
        self._check_pause()
        try:
            form = {**data, "client_id": self.client_id, "client_secret": self.client_secret}
            async with self.http.post(f"{DISCORD_API}/oauth2/token", data=form) as response:
                self._check_rate_limit(response)
                if response.status in (400, 401):
                    return None
                if response.status != 200:
                    raise DiscordUnavailable(f"Discord token endpoint answered {response.status}")
                body = await response.json()
        except (aiohttp.ClientError, asyncio.TimeoutError) as exc:
            raise DiscordUnavailable(str(exc)) from exc
        return body if isinstance(body, dict) and body.get("access_token") else None

    async def exchange(self, code: str) -> dict[str, Any] | None:
        return await self._token({"grant_type": "authorization_code", "code": code, "redirect_uri": self.redirect_uri})

    async def refresh(self, refresh_token: str) -> dict[str, Any] | None:
        return await self._token({"grant_type": "refresh_token", "refresh_token": refresh_token})

    async def member(self, access_token: str) -> dict[str, Any] | None:
        """The user's member record in the website's server, or None if they aren't in it (or the token is dead)."""
        self._check_pause()
        try:
            async with self.http.get(f"{DISCORD_API}/users/@me/guilds/{self.guild_id}/member",
                                     headers={"Authorization": f"Bearer {access_token}"}) as response:
                self._check_rate_limit(response)
                if response.status in (401, 403, 404):
                    return None
                if response.status != 200:
                    raise DiscordUnavailable(f"Discord member endpoint answered {response.status}")
                body = await response.json()
        except (aiohttp.ClientError, asyncio.TimeoutError) as exc:
            raise DiscordUnavailable(str(exc)) from exc
        return body if isinstance(body, dict) and isinstance(body.get("user"), dict) else None


def member_display_name(member: dict[str, Any]) -> str:
    user = member.get("user") or {}
    return str(member.get("nick") or user.get("global_name") or user.get("username") or "Squad member")[:64]


def awaiting_screening(member: dict[str, Any]) -> bool:
    """Joined the server but not yet through its membership screening. Being given a role lets someone in without it,
    and Discord still calls them pending, so anyone with a role counts as a member."""
    return bool(member.get("pending")) and not member.get("roles")


async def confirm_membership(oauth: DiscordOAuth, sessions: SessionStore, session: Session,
                             now: float | None = None) -> bool:
    """True while the session's user is still a server member, re-checking with Discord every few minutes.

    A refused or revoked token, or a user who left the server, ends the session. If Discord can't be reached,
    a session confirmed within the last hour keeps working; an older one is refused until Discord answers.
    """
    now = time.time() if now is None else now
    if now - session.verified_at < RECHECK_SECONDS:
        return True
    try:
        if session.token_expires_at <= now + 60:
            token = await oauth.refresh(session.refresh_token) if session.refresh_token else None
            if token is None:
                sessions.delete_id(session.id)
                return False
            session.access_token = token["access_token"]
            session.refresh_token = token.get("refresh_token") or session.refresh_token
            session.token_expires_at = now + float(token.get("expires_in") or 0)
        member = await oauth.member(session.access_token)
    except DiscordUnavailable:
        return now - session.verified_at < OUTAGE_GRACE_SECONDS
    if member is None or awaiting_screening(member):
        sessions.delete_id(session.id)
        return False
    session.display_name = member_display_name(member)
    session.verified_at = now
    sessions.update(session)
    return True

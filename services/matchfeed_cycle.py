"""One match feed poll: find new squad matches, post a card for each, then post rank changes."""

from __future__ import annotations

import io
import json
import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import TYPE_CHECKING, Any

import discord

from services.account_registry import iter_linked_accounts
from services.discord_helpers import get_or_fetch_channel
from services.errors import is_unexpected
from services.match_history import cached_match_detail, match_detail_key
from services.matchfeed import format_match_notification, group_registered_players, next_matchfeed_counts
from services.matchfeed_context import matchfeed_recap_context
from services.recap_facts import recap_facts
from services.squad_lore import prepare_squad_context, remember_squad_callback
from services.valorant_api import RequestPacer, account_region, mmr_history_path, mmr_path, stored_matches_path
from utils.formatting import parse_time
from utils.rank_context import count_rank_entry, match_context, rank_card_context, rank_group
from utils.recap_tones import normalize_tone
from utils.riot_id import riot_key
from utils.stored_matches import parse_stored

if TYPE_CHECKING:
    from app import App

logger = logging.getLogger(__name__)

MATCHFEED_CACHE_SECONDS = 100
SEEN_LIMIT = 1000  # match IDs remembered per feed
MENTIONS_ONLY_USERS = discord.AllowedMentions(users=True, roles=False, everyone=False)


@dataclass
class FeedPost:
    """A match card to post in one server's feed channel."""
    guild_key: str
    feed: dict
    channel: Any          # the Discord text channel
    mentions: list        # Discord user IDs to ping
    team_id: str
    players: list         # linked players on the posted team that are in this server, with is_smurf set
    team_players: list    # everyone on that team
    result_word: str      # "won" or "lost"
    score: str            # e.g. "13-7"
    discord_names: dict   # riot key -> Discord display name
    squad_members: dict   # Discord user ID -> in-game name, for squad lore callbacks


@dataclass
class RankChange:
    riot_key: str
    user_ids: list
    name: str
    from_id: int
    from_name: str
    to_id: int
    to_name: str
    from_rr: int | None
    to_rr: int | None
    rr_change: int | None
    context: str | None = None

    @property
    def direction(self) -> str:
        return "up" if self.to_id > self.from_id else "down"


def linked_accounts(accounts: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Linked accounts by riot key: ``{"account", "user_ids", "is_smurf"}``, merging an account linked twice."""
    linked: dict[str, dict[str, Any]] = {}
    for user_id, account, smurf in iter_linked_accounts(accounts):
        entry = linked.setdefault(riot_key(account), {"account": account, "user_ids": set(), "is_smurf": smurf})
        entry["user_ids"].add(user_id)
    return linked


def eligible_feeds(feeds: dict[str, Any], match_id: str, started: datetime) -> list[tuple[str, dict[str, Any]]]:
    """(guild key, feed) pairs for feeds that were set up before the match started and haven't posted it."""
    eligible = []
    for guild_key, feed in feeds.items():
        seen = {str(mid) for mid in feed.get("seen", [])}
        since = parse_time(feed.get("started_at"))
        if str(match_id) not in seen and since and started >= since:
            eligible.append((guild_key, feed))
    return eligible


def match_result(team_record: dict[str, Any]) -> tuple[str, str]:
    """("won" or "lost", "13-7") for a team in a match detail's ``teams`` list."""
    rounds = team_record.get("rounds") or {}
    return ("won" if team_record.get("won") else "lost"), f"{rounds.get('won', 0)}-{rounds.get('lost', 0)}"


def remember_last_post(feed: dict[str, Any], post: FeedPost, message: Any, card: dict[str, Any]) -> None:
    """Save what /recap needs to rebuild the card just posted: the match, who was on it and its context."""
    channel_id, message_id = getattr(post.channel, "id", None), getattr(message, "id", None)
    feed["last_post"] = {
        **card,
        "team_id": post.team_id,
        "players": [{"key": riot_key(p), "is_smurf": bool(p.get("is_smurf"))} for p in post.players],
        "discord_names": post.discord_names,
        "channel_id": channel_id if type(channel_id) is int else None,
        "message_id": message_id if type(message_id) is int else None,
    }


def match_map_name(detail: dict[str, Any]) -> str:
    map_data = (detail.get("metadata") or {}).get("map") or {}
    return map_data.get("name", "Unknown") if isinstance(map_data, dict) else str(map_data)


class MatchFeedCycle:
    """State for a single poll, so each account's history is fetched once however many servers post."""

    def __init__(self, client: discord.Client, app: App, feeds: dict[str, Any], accounts: dict[str, Any],
                 rank_states: dict[str, Any], pacer: RequestPacer | None = None):
        self.client = client
        self.app = app
        self.feeds = feeds
        self.rank_states = rank_states
        self.linked = linked_accounts(accounts)
        self.pacer = pacer or RequestPacer()
        self.histories: dict[str, list] = {}       # riot key -> stored matches
        self.rank_histories: dict[str, list] = {}  # riot key -> MMR history
        self._members: dict[tuple[int, str], Any] = {}  # (guild ID, user ID) -> member, or None if not in the server

    async def run(self) -> None:
        candidates = await self.collect_candidates()
        for match_id, candidate in sorted(candidates.items(), key=lambda item: item[1]["started"]):
            await self.process_match(match_id, candidate)
        # Rank checks come after the match posts so a rank-up card never arrives before its match.
        changes, updates = await self.check_ranks()
        for change in changes:
            await self.post_rank_change(change)
        if updates:
            self.rank_states.update(updates)
            self.app.state.save_rank_states(self.rank_states)

    # ---------- API ----------
    async def fetch(self, path: str, **params: Any) -> Any:
        """A cached HenrikDev response, pacing only the requests the cache can't answer."""
        if not self.app.api.is_cached(path, **params):
            await self.pacer.wait()
        return await self.app.api.cached(path, MATCHFEED_CACHE_SECONDS, **params)

    def _account_path(self, build_path: Callable[[str, str, str], str], key: str) -> str:
        account = self.linked[key]["account"]
        return build_path(account_region(account, self.app.settings.affinity), account["name"], account["tag"])

    async def fetch_rank_history(self, key: str) -> list:
        history = await self.fetch(self._account_path(mmr_history_path, key))
        return history if isinstance(history, list) else []

    async def load_rank_histories(self, players: list[dict[str, Any]]) -> None:
        """Fetch MMR history for players not already looked up this poll; a failure leaves an empty history."""
        for player in players:
            key = riot_key(player)
            if key in self.rank_histories:
                continue
            try:
                self.rank_histories[key] = await self.fetch_rank_history(key)
            except Exception as exc:
                logger.warning("Match feed rank history failed for %s#%s: %s", player.get("name"), player.get("tag"), exc, exc_info=is_unexpected(exc))
                self.rank_histories[key] = []

    # ---------- Finding matches ----------
    async def collect_candidates(self) -> dict[str, dict[str, Any]]:
        """Recent matches of every linked account: ``{match_id: {"started", "region", "account_keys"}}``."""
        candidates: dict[str, dict[str, Any]] = {}
        for key, entry in self.linked.items():
            account = entry["account"]
            try:
                history = await self.fetch(self._account_path(stored_matches_path, key), mode="competitive", size=10)
            except Exception as exc:
                logger.warning("Match feed history failed for %s#%s: %s", account["name"], account["tag"], exc, exc_info=is_unexpected(exc))
                history = []
            self.histories[key] = history or []
            for item in self.histories[key]:
                meta = item.get("meta") or {}
                match_id, started = meta.get("id"), parse_time(meta.get("started_at"))
                if not match_id or not started:
                    continue
                candidate = candidates.setdefault(match_id, {
                    "started": started, "region": account_region(account, self.app.settings.affinity),
                    "account_keys": set(),
                })
                candidate["account_keys"].add(key)
        return candidates

    async def process_match(self, match_id: str, candidate: dict[str, Any]) -> None:
        feeds = eligible_feeds(self.feeds, match_id, candidate["started"])
        if not feeds:
            return
        if not self.app.cache.is_fresh(match_detail_key(match_id)):
            await self.pacer.wait()
        try:
            detail = await cached_match_detail(self.app.cache.get, self.app.history.match_detail, match_id,
                                               candidate["region"])
        except Exception as exc:
            logger.warning("Match feed detail failed for %s: %s", match_id, exc, exc_info=is_unexpected(exc))
            return
        try:
            self.app.record_clutches(match_id, candidate["started"], detail, set(self.linked))
        except Exception as exc:
            logger.warning("Could not save clutch data for %s: %s", match_id, exc, exc_info=is_unexpected(exc))

        team_groups = group_registered_players(detail.get("players", []), self.linked)
        posts = []
        for guild_key, feed in feeds:
            post = await self.build_post(guild_key, feed, match_id, detail, team_groups)
            if post is not None:
                posts.append(post)
        if posts:
            await self.post_match(match_id, candidate["started"], detail, posts, region=candidate["region"])

    # ---------- Posting a match ----------
    async def build_post(self, guild_key: str, feed: dict[str, Any], match_id: str, detail: dict[str, Any],
                         team_groups: dict[str, dict[str, Any]]) -> FeedPost | None:
        """What to post in one server, or None. Marks the match seen when the server has nobody in it.

        Returns None without marking it seen when the server or channel can't be reached, so it is retried.
        """
        if not team_groups:
            self.mark_seen(guild_key, feed, match_id)
            return None
        guild = self.client.get_guild(int(guild_key))
        if guild is None:
            return None
        channel = await self.feed_channel(guild_key, feed)
        if channel is None:
            return None

        teams = []
        for team_id, group in team_groups.items():
            mentions: list[str] = []
            member_ids: dict[str, str] = {}
            discord_names: dict[str, str] = {}
            for key in group["account_keys"]:
                for user_id in sorted(self.linked[key]["user_ids"]):
                    member = await self.guild_member(guild, user_id)
                    if not member:
                        continue
                    member_ids.setdefault(key, user_id)
                    mentions.append(user_id)
                    display_name = getattr(member, "display_name", None)
                    if display_name:
                        discord_names.setdefault(key, display_name)
            if member_ids:
                teams.append((team_id, group, list(dict.fromkeys(mentions)), member_ids, discord_names))
        if not teams:
            self.mark_seen(guild_key, feed, match_id)
            return None

        team_records = {str(team.get("team_id")): team for team in detail.get("teams", [])}
        # When the server has players on both teams, post for the side with more of them, then the winners.
        teams.sort(key=lambda team: (len(team[1]["account_keys"]), bool(team_records.get(team[0], {}).get("won"))),
                   reverse=True)
        team_id, group, mentions, member_ids, discord_names = teams[0]
        result_word, score = match_result(team_records.get(team_id, {}))
        players, squad_members = [], {}
        for player in group["players"]:
            key = riot_key(player)
            if key in member_ids:
                players.append({**player, "is_smurf": self.linked[key]["is_smurf"]})
                squad_members[str(member_ids[key])] = player["name"]
        return FeedPost(
            guild_key=guild_key, feed=feed, channel=channel, mentions=mentions, team_id=team_id, players=players,
            team_players=[p for p in detail.get("players", []) if str(p.get("team_id")) == team_id],
            result_word=result_word, score=score, discord_names=discord_names, squad_members=squad_members,
        )

    async def post_match(self, match_id: str, started: datetime, detail: dict[str, Any], posts: list[FeedPost],
                         region: str | None = None) -> None:
        finished = started + timedelta(milliseconds=(detail.get("metadata") or {}).get("game_length_in_ms") or 0)
        map_name = match_map_name(detail)
        cards = {}  # servers that would get an identical card share one render (and one AI recap)
        for post in posts:
            try:
                await self.load_rank_histories(post.players)
                tone = normalize_tone(post.feed.get("tone"))
                lead = post.players[0]
                recap_context = matchfeed_recap_context(post.players, match_id, started, finished, self.histories,
                                                        self.rank_histories)
                facts = recap_facts(detail, post.players, lead, registered_only=True)
                squad_memory, squad_context, callback_key = prepare_squad_context(
                    post.feed, post.squad_members, match_id, started, facts)
                counts, footer = next_matchfeed_counts(post.feed, post.players, match_id, started, finished)
                card_key = (post.team_id, tuple(p.get("puuid") for p in post.players), tone, footer,
                            tuple(sorted(post.discord_names.items())), json.dumps(squad_context, sort_keys=True))
                if card_key not in cards:
                    card = await self.app.images.play_match_image(
                        detail, post.players, post.team_players, lead, summary_players=post.players, tone=tone,
                        footer=footer, recap_context=recap_context, discord_names=post.discord_names,
                        squad_context=squad_context)
                    cards[card_key] = (card.fp.getvalue(), getattr(card, "squad_callback_used", False),
                                       getattr(card, "recap", None))
                image, callback_used, recap = cards[card_key]
                content = format_match_notification(post.mentions, post.result_word, post.score, map_name)
                message = await post.channel.send(
                    content=content,
                    file=discord.File(io.BytesIO(image), filename="match.png"),
                    allowed_mentions=MENTIONS_ONLY_USERS,
                )
            except discord.HTTPException as exc:
                logger.warning("Could not post match feed %s in guild %s: %s", match_id, post.guild_key, exc)
                continue
            # Only a successful post moves the session count and squad memory on.
            if callback_key and callback_used:
                remember_squad_callback(squad_memory, callback_key)
            counts["squad_memory"] = squad_memory
            post.feed["match_counts"] = counts
            remember_last_post(post.feed, post, message, {
                "match_id": str(match_id), "region": region, "content": content, "footer": footer,
                "recap_context": recap_context, "squad_context": squad_context,
            })
            self.mark_seen(post.guild_key, post.feed, match_id)
            if recap:
                try:
                    self.app.record_recap(match_id, started, post.guild_key, recap, tone)
                except Exception as exc:  # the post went out; the website just goes without this recap
                    logger.warning("Could not save the recap of match %s for the website: %s", match_id, exc,
                                   exc_info=is_unexpected(exc))

    # ---------- Rank changes ----------
    async def check_ranks(self) -> tuple[list[RankChange], dict[str, dict[str, Any]]]:
        """(rank changes to post, rank state updates to save) from every linked account's current rank."""
        changes, updates = [], {}
        for key, entry in self.linked.items():
            try:
                change, update = await self.check_rank(key, entry)
            except Exception as exc:
                account = entry["account"]
                logger.warning("Match feed rank check failed for %s#%s: %s", account["name"], account["tag"], exc,
                               exc_info=is_unexpected(exc))
                continue
            if change is not None:
                changes.append(change)
            if update is not None:
                updates[key] = update
        return changes, updates

    async def check_rank(self, key: str, entry: dict[str, Any]) -> tuple[RankChange | None, dict[str, Any] | None]:
        account = entry["account"]
        rank_data = await self.fetch(self._account_path(mmr_path, key))
        current = (rank_data.get("current") or {}) if isinstance(rank_data, dict) else {}
        tier = current.get("tier") or {}
        if not tier:
            raise ValueError("Rank response did not include a current tier")
        tier_id, tier_name = int(tier.get("id") or 0), tier.get("name") or "Unrated"
        previous = self.rank_states.get(key)
        act_record = (previous or {}).get("act")

        change = None
        if previous is not None and int(previous.get("tier_id") or 0) != tier_id:
            change = RankChange(
                riot_key=key, user_ids=sorted(entry["user_ids"]), name=account["name"],
                from_id=int(previous.get("tier_id") or 0), from_name=previous.get("tier_name") or "Unrated",
                to_id=tier_id, to_name=tier_name, from_rr=previous.get("rr"), to_rr=current.get("rr"),
                rr_change=current.get("last_change"),
            )
            try:
                change.context, act_record = await self.rank_change_context(key, change, act_record)
            except Exception as exc:
                logger.warning("Rank change context unavailable for %s#%s: %s", account["name"], account["tag"], exc, exc_info=is_unexpected(exc))

        updated = {"tier_id": tier_id, "tier_name": tier_name, "rr": current.get("rr")}
        if act_record:
            updated["act"] = act_record
        return change, (updated if updated != previous else None)

    async def rank_change_context(self, key: str, change: RankChange, act_record: Any) -> tuple[str | None, Any]:
        """The card's context line, e.g. "After a 13–8 win on Bind · Second time in Platinum this act",
        and the act record updated with this rank-up."""
        match_text = match_context(self.histories.get(key), change.direction, datetime.now(timezone.utc),
                                   parse_stored, parse_time)
        count = None
        new_group = rank_group(change.to_id)
        if change.direction == "up" and new_group is not None and new_group != rank_group(change.from_id):
            history = self.rank_histories.get(key) or await self.fetch_rank_history(key)
            count, act_record = count_rank_entry(act_record, history, change.to_id)
        return rank_card_context(match_text, count, change.to_name), act_record

    async def post_rank_change(self, change: RankChange) -> None:
        try:
            card = await self.app.images.rank_change_image(
                change.name, change.from_id, change.from_name, change.to_id, change.to_name, change.direction,
                change.from_rr, change.to_rr, change.rr_change, context=change.context,
            )
            image = card.fp.getvalue()
        except Exception as exc:
            logger.warning("Could not render rank change card for %s: %s", change.name, exc, exc_info=is_unexpected(exc))
            return
        verb = "ranked up" if change.direction == "up" else "deranked"
        for guild_key, feed in self.feeds.items():
            guild = self.client.get_guild(int(guild_key))
            if guild is None:
                continue
            users = [user_id for user_id in change.user_ids if await self.guild_member(guild, user_id)]
            if not users:
                continue
            channel = await self.feed_channel(guild_key, feed)
            if channel is None:
                continue
            try:
                await channel.send(
                    content=" ".join(f"<@{user_id}>" for user_id in users) + f" {verb}!",
                    file=discord.File(io.BytesIO(image), filename="rank-change.png"),
                    allowed_mentions=MENTIONS_ONLY_USERS,
                )
            except discord.HTTPException as exc:
                logger.warning("Could not post rank change for %s in guild %s: %s", change.name, guild_key, exc)

    # ---------- Discord and feed state ----------
    async def feed_channel(self, guild_key: str, feed: dict[str, Any]) -> Any:
        try:
            return await get_or_fetch_channel(self.client, int(feed["channel_id"]))
        except discord.HTTPException as exc:
            logger.warning("Could not resolve match feed channel for guild %s: %s", guild_key, exc)
            return None

    async def guild_member(self, guild: Any, user_id: str) -> Any:
        """The server member for a linked user, or None if they aren't in that server."""
        cache_key = (guild.id, user_id)
        if cache_key not in self._members:
            member = guild.get_member(int(user_id))
            if member is None:
                try:
                    member = await guild.fetch_member(int(user_id))
                except discord.NotFound:
                    member = None
                except discord.HTTPException as exc:
                    logger.warning("Could not resolve match feed member %s in %s: %s", user_id, guild.id, exc)
                    member = None
            self._members[cache_key] = member
        return self._members[cache_key]

    def mark_seen(self, guild_key: str, feed: dict[str, Any], match_id: str) -> None:
        feed["seen"] = (list(feed.get("seen", [])) + [str(match_id)])[-SEEN_LIMIT:]
        self.app.state.save_matchfeed_progress(self.feeds, guild_key)

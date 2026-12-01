"""Background workers: queue reminders, play sessions, the match feed and the weekly recap."""

import logging
import asyncio
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import io
import json
from urllib.parse import quote
from zoneinfo import ZoneInfoNotFoundError

import discord

from services.account_registry import iter_linked_accounts
from services.recap_facts import recap_facts
from services.json_store import JsonStoreError
from services.match_history import cached_match_detail
from services.matchfeed import format_match_notification, group_registered_players, next_matchfeed_counts
from services.matchfeed_context import matchfeed_recap_context
from services import weekly_recap, weekly_stats
from services.squad_lore import prepare_squad_context, remember_squad_callback
from utils.formatting import parse_time
from utils.queue_schedule import next_queue_start
from utils.rank_context import count_rank_entry, match_context, rank_card_context, rank_group
from utils.recap_tones import normalize_tone
from utils.stored_matches import parse_stored

logger = logging.getLogger(__name__)


MATCHFEED_POLL_SECONDS = 120
MATCHFEED_CACHE_SECONDS = 100


class Worker:
    """Waits for the bot to be ready, then runs one cycle every `interval` seconds until the bot closes.

    An unexpected error is logged and the next cycle still runs, so one bad poll can't stop the task.
    """
    name = "worker"
    interval = 60
    subtract_runtime = False  # True: start cycles `interval` apart rather than sleeping `interval` after each

    def __init__(self, client, app):
        self.client = client
        self.app = app

    def start(self):
        return asyncio.create_task(self.run(), name=self.name)

    async def run(self):
        await self.client.wait_until_ready()
        loop = asyncio.get_running_loop()
        while not self.client.is_closed():
            started = loop.time()
            try:
                await self.run_once()
            except Exception:
                logger.exception("Background task %s failed", self.name)
            elapsed = loop.time() - started if self.subtract_runtime else 0
            await asyncio.sleep(max(1, self.interval - elapsed))

    async def run_once(self):
        raise NotImplementedError


class QueueReminderWorker(Worker):
    """Posts the lineup reminder 30 minutes before each server's scheduled queue."""
    name = "queue-reminders"
    interval = 60

    async def run_once(self):
        state = self.app.state
        now = datetime.now(timezone.utc)
        try:
            configs = state.load_queue_schedules()
        except JsonStoreError as exc:
            logger.warning(f"Queue reminder state is unavailable: {exc}")
            return
        original_configs = deepcopy(configs)
        dirty = False
        for guild_id, config in configs.items():
            try:
                queue_start = next_queue_start(config, now)
                if not queue_start:
                    continue
                seconds_until = (queue_start.astimezone(timezone.utc) - now).total_seconds()
                local_date = queue_start.date().isoformat()
                if 0 < seconds_until <= 30 * 60 and config.get("last_reminder_date") != local_date:
                    channel_id = int(config["channel_id"])
                    channel = self.client.get_channel(channel_id) or await self.client.fetch_channel(channel_id)
                    label = queue_start.strftime("%A %H:%M %Z")
                    guild = self.client.get_guild(int(guild_id))
                    embed, picked_user_ids, lineup_file = await self.client.build_lineup_reminder(
                        f"Queue reminder · {label}", "Queue window starts in about 30 minutes.", guild
                    )
                    mentions = " ".join(f"<@{uid}>" for uid in picked_user_ids)
                    content = "Players with agent picks:" + (f" {mentions}" if mentions else " nobody has picked an agent yet.")
                    send_args = {
                        "content": content,
                        "embed": embed,
                        "allowed_mentions": discord.AllowedMentions(users=[discord.Object(id=uid) for uid in picked_user_ids]),
                    }
                    if lineup_file:
                        send_args["file"] = lineup_file
                    await channel.send(**send_args)
                    config["last_reminder_date"] = local_date
                    dirty = True
            except (KeyError, ValueError, ZoneInfoNotFoundError, discord.DiscordException) as exc:
                logger.warning(f"Queue reminder failed for guild {guild_id}: {exc}")
        if dirty:
            try:
                latest = state.load_queue_schedules()
                for guild_id, updated in configs.items():
                    original = original_configs.get(guild_id)
                    current = latest.get(guild_id)
                    if not original or not current:
                        continue
                    original_schedule = {key: value for key, value in original.items() if key != "last_reminder_date"}
                    current_schedule = {key: value for key, value in current.items() if key != "last_reminder_date"}
                    if original_schedule == current_schedule:
                        current["last_reminder_date"] = updated.get("last_reminder_date")
                state.save_queue_schedules(latest)
            except JsonStoreError as exc:
                logger.warning(f"Could not save queue reminder state: {exc}")


class PlaySessionWorker(Worker):
    """Posts match cards for /play sessions in servers that have no match feed."""
    name = "play-sessions"
    interval = 300

    async def run_once(self):
        app, state = self.app, self.app.state
        try:
            sessions = state.load_play_sessions()
            accounts = state.load_accounts()
            matchfeeds = state.load_matchfeeds()
        except JsonStoreError as exc:
            logger.warning(f"Play session state is unavailable: {exc}")
            return
        session_identities = {
            key: (session.get("owner_id"), session.get("started_at"), tuple(session.get("players", [])))
            for key, session in sessions.items()
        }
        dirty = False
        for key, session in list(sessions.items()):
            try:
                if str(session.get("guild_id")) in matchfeeds:
                    continue  # the global match feed owns auto-posts for this guild
                candidates, tracked = {}, {}
                queue_ids = {str(uid) for uid in session.get("players", [])}
                for uid, account, smurf in iter_linked_accounts(accounts):
                    if uid not in queue_ids:
                        continue
                    tracked[f"{account['name']}#{account['tag']}".casefold()] = smurf
                    region = account.get("region") or app.settings.affinity
                    data = await app.api.cached(f"/valorant/v1/stored-matches/{region}/{quote(account['name'])}/{quote(account['tag'])}",
                                            240, mode="competitive", size=10)
                    for item in data or []:
                        mid = (item.get("meta") or {}).get("id")
                        if mid:
                            candidates.setdefault(mid, {"item": item, "region": region})
                seen = set(session.get("seen", []))
                fresh = []
                for mid, candidate in candidates.items():
                    if mid in seen:
                        continue
                    started = parse_time((candidate["item"].get("meta") or {}).get("started_at"))
                    since = parse_time(session.get("started_at"))
                    seen.add(mid)
                    if started and since and started >= since:
                        fresh.append((mid, started, candidate["region"]))
                session["seen"] = list(seen)[-100:]
                session["started_at"] = session.get("started_at") or datetime.now(timezone.utc).isoformat()
                dirty = True
                channel = self.client.get_channel(int(session["channel_id"])) or await self.client.fetch_channel(int(session["channel_id"]))
                for mid, _, region in sorted(fresh, key=lambda item: item[1]):
                    detail = await cached_match_detail(app.cache.get, app.history.match_detail, mid, region)
                    participants = detail.get("players", [])
                    # Only announce matches where at least one tracked account played.
                    ours = []
                    for player in participants:
                        key = f"{player.get('name', '')}#{player.get('tag', '')}".casefold()
                        if key in tracked:
                            ours.append({**player, "is_smurf": tracked[key]})
                    if not ours:
                        continue
                    team = ours[0].get("team_id")
                    teammates = [p for p in participants if p.get("team_id") == team]
                    recap_players = [player for player in ours if player.get("team_id") == team]
                    if any(player["is_smurf"] for player in recap_players):
                        card = await app.images.play_match_image(detail, teammates, teammates, ours[0], summary_players=recap_players)
                    else:
                        card = await app.images.play_match_image(detail, teammates, teammates, ours[0])
                    await channel.send(file=card, allowed_mentions=discord.AllowedMentions.none())
            except Exception as exc:
                logger.warning(f"Play session poll failed for channel {key}: {exc}")
        if dirty:
            try:
                latest = state.load_play_sessions()
                for key, updated in sessions.items():
                    current = latest.get(key)
                    if not current:
                        continue
                    identity = (current.get("owner_id"), current.get("started_at"), tuple(current.get("players", [])))
                    if identity == session_identities.get(key):
                        current["seen"] = list(updated.get("seen", []))
                        current["started_at"] = updated.get("started_at")
                state.save_play_sessions(latest)
            except JsonStoreError as exc:
                logger.warning(f"Could not save play session state: {exc}")


class MatchFeedWorker(Worker):
    """Posts once per match when registered players appear, then rank-change cards."""
    name = "match-feed"
    interval = MATCHFEED_POLL_SECONDS
    subtract_runtime = True

    async def run_once(self):
        app, state = self.app, self.app.state
        try:
            feeds = state.load_matchfeeds()
            accounts = state.load_accounts()
            rank_states = state.load_rank_states()
        except JsonStoreError as exc:
            logger.warning(f"Match feed state is unavailable: {exc}")
            return
        rank_state_updates = {}
        rank_changes = []
        if feeds and accounts:
            linked = {}
            for user_id, account, smurf in iter_linked_accounts(accounts):
                riot_key = f"{account['name']}#{account['tag']}".casefold()
                entry = linked.setdefault(riot_key, {"account": account, "user_ids": set(), "is_smurf": smurf})
                entry["user_ids"].add(user_id)

            candidates = {}
            histories = {}
            rank_histories = {}
            for index, (riot_key, entry) in enumerate(linked.items()):
                account = entry["account"]
                region = account.get("region") or app.settings.affinity
                if index:
                    await asyncio.sleep(2.3)  # pace requests below the basic rate limit

                try:
                    history = await app.api.cached(
                        f"/valorant/v1/stored-matches/{region}/{quote(account['name'])}/{quote(account['tag'])}",
                        MATCHFEED_CACHE_SECONDS, mode="competitive", size=10,
                    )
                except Exception as exc:
                    logger.warning(f"Match feed history failed for {account['name']}#{account['tag']}: {exc}")
                    history = []
                histories[riot_key] = history or []
                for item in history or []:
                    meta = item.get("meta") or {}
                    match_id = meta.get("id")
                    started = parse_time(meta.get("started_at"))
                    if not match_id or not started:
                        continue
                    candidate = candidates.setdefault(match_id, {
                        "started": started, "region": region, "account_keys": set(),
                    })
                    candidate["account_keys"].add(riot_key)

            member_cache = {}

            async def guild_member(guild, user_id):
                cache_key = (guild.id, user_id)
                if cache_key in member_cache:
                    return member_cache[cache_key]
                member = guild.get_member(int(user_id))
                if member is None:
                    try:
                        member = await guild.fetch_member(int(user_id))
                    except discord.NotFound:
                        member = None
                    except discord.HTTPException as exc:
                        logger.warning(f"Could not resolve match feed member {user_id} in {guild.id}: {exc}")
                        member = None
                member_cache[cache_key] = member
                return member

            for match_id, candidate in sorted(candidates.items(), key=lambda item: item[1]["started"]):
                eligible_feeds = []
                for guild_key, feed in feeds.items():
                    seen = {str(mid) for mid in feed.get("seen", [])}
                    since = parse_time(feed.get("started_at"))
                    if str(match_id) not in seen and since and candidate["started"] >= since:
                        eligible_feeds.append((guild_key, feed))
                if not eligible_feeds:
                    continue

                await asyncio.sleep(2.3)
                try:
                    detail = await cached_match_detail(app.cache.get, app.history.match_detail, match_id, candidate["region"])
                except Exception as exc:
                    logger.warning(f"Match feed detail failed for {match_id}: {exc}")
                    continue

                try:
                    app.record_clutches(match_id, candidate["started"], detail, set(linked))
                except Exception as exc:
                    logger.warning(f"Could not save clutch data for {match_id}: {exc}")

                team_groups = group_registered_players(detail.get("players", []), linked)

                shared_teams = [
                    (team_id, group) for team_id, group in team_groups.items()
                    if group["account_keys"]
                ]
                team_records = {str(team.get("team_id")): team for team in detail.get("teams", [])}
                map_data = (detail.get("metadata") or {}).get("map") or {}
                map_name = map_data.get("name", "Unknown") if isinstance(map_data, dict) else str(map_data)
                notify_targets = []
                for guild_key, feed in eligible_feeds:
                    if not shared_teams:
                        feed["seen"] = (list(feed.get("seen", [])) + [str(match_id)])[-1000:]
                        state.save_matchfeed_progress(feeds, guild_key)
                        continue
                    guild = self.client.get_guild(int(guild_key))
                    if guild is None:
                        continue
                    channel = self.client.get_channel(int(feed.get("channel_id", 0)))
                    if channel is None:
                        try:
                            channel = await self.client.fetch_channel(int(feed["channel_id"]))
                        except (discord.NotFound, discord.Forbidden, discord.HTTPException) as exc:
                            logger.warning(f"Could not resolve match feed channel for guild {guild_key}: {exc}")
                            continue

                    guild_groups = []
                    for team_id, group in shared_teams:
                        mentions, member_ids, discord_names = [], {}, {}
                        for riot_key in group["account_keys"]:
                            for user_id in sorted(linked[riot_key]["user_ids"]):
                                member = await guild_member(guild, user_id)
                                if member:
                                    member_ids.setdefault(riot_key, user_id)
                                    mentions.append(user_id)
                                    display_name = getattr(member, "display_name", None)
                                    if display_name:
                                        discord_names.setdefault(riot_key, display_name)
                        if member_ids:
                            guild_groups.append((team_id, group, list(dict.fromkeys(mentions)),
                                                 member_ids, discord_names))
                    if not guild_groups:
                        feed["seen"] = (list(feed.get("seen", [])) + [str(match_id)])[-1000:]
                        state.save_matchfeed_progress(feeds, guild_key)
                        continue
                    guild_groups.sort(key=lambda item: (
                        len(item[1]["account_keys"]),
                        bool(team_records.get(item[0], {}).get("won")),
                    ), reverse=True)
                    team_id, group, mentions, member_ids, discord_names = guild_groups[0]
                    team_record = team_records.get(team_id, {})
                    rounds = team_record.get("rounds") or {}
                    score = f"{rounds.get('won', 0)}-{rounds.get('lost', 0)}"
                    result_word = "won" if team_record.get("won") else "lost"
                    all_team_players = [p for p in detail.get("players", []) if str(p.get("team_id")) == team_id]
                    registered_players = []
                    squad_members = {}
                    for player in group["players"]:
                        key = f"{player.get('name', '')}#{player.get('tag', '')}".casefold()
                        if key in member_ids:
                            registered_players.append({**player, "is_smurf": linked[key]["is_smurf"]})
                            squad_members[str(member_ids[key])] = player["name"]
                    notify_targets.append((guild_key, feed, channel, mentions, team_id,
                                           registered_players, all_team_players, result_word, score, discord_names,
                                           squad_members))

                if notify_targets:
                    started = candidate["started"]
                    duration_ms = (detail.get("metadata") or {}).get("game_length_in_ms") or 0
                    finished = started + timedelta(milliseconds=duration_ms)
                    cards_by_roster = {}
                    for (guild_key, feed, channel, mentions, team_id, registered_players, all_team_players,
                         result_word, score, discord_names, squad_members) in notify_targets:
                        try:
                            tone = normalize_tone(feed.get("tone"))
                            for player in registered_players:
                                key = f"{player['name']}#{player['tag']}".casefold()
                                if key in rank_histories:
                                    continue
                                account = linked[key]["account"]
                                region = account.get("region") or app.settings.affinity
                                await asyncio.sleep(2.3)
                                try:
                                    rank_history = await app.api.cached(
                                        f"/valorant/v1/mmr-history/{region}/{quote(account['name'])}/{quote(account['tag'])}",
                                        MATCHFEED_CACHE_SECONDS,
                                    )
                                    rank_histories[key] = rank_history if isinstance(rank_history, list) else []
                                except Exception as exc:
                                    logger.warning(f"Match feed rank history failed for {account['name']}#{account['tag']}: {exc}")
                                    rank_histories[key] = []
                            recap_context = matchfeed_recap_context(
                                registered_players, match_id, started, finished, histories, rank_histories,
                            )
                            facts = recap_facts(detail, registered_players, registered_players[0],
                                                registered_only=True)
                            squad_memory, squad_context, callback_key = prepare_squad_context(
                                feed, squad_members, match_id, started, facts,
                            )
                            counts, footer = next_matchfeed_counts(
                                feed, registered_players, match_id, started, finished,
                            )
                            roster_key = (team_id, tuple(p.get("puuid") for p in registered_players),
                                          tone, footer, tuple(sorted(discord_names.items())),
                                          json.dumps(squad_context, sort_keys=True))
                            if roster_key not in cards_by_roster:
                                card = await app.images.play_match_image(detail, registered_players, all_team_players,
                                                              registered_players[0], summary_players=registered_players,
                                                              tone=tone, footer=footer, recap_context=recap_context,
                                                              discord_names=discord_names, squad_context=squad_context)
                                cards_by_roster[roster_key] = card.fp.getvalue(), getattr(card, "squad_callback_used", False)
                            image, callback_used = cards_by_roster[roster_key]
                            await channel.send(
                                content=format_match_notification(
                                    mentions, result_word, score, map_name
                                ),
                                file=discord.File(io.BytesIO(image), filename="match.png"),
                                allowed_mentions=discord.AllowedMentions(users=True, roles=False, everyone=False),
                            )
                        except discord.HTTPException as exc:
                            logger.warning(f"Could not post match feed {match_id} in guild {guild_key}: {exc}")
                            continue
                        if callback_key and callback_used:
                            remember_squad_callback(squad_memory, callback_key)
                        counts["squad_memory"] = squad_memory
                        feed["match_counts"] = counts
                        feed["seen"] = (list(feed.get("seen", [])) + [str(match_id)])[-1000:]
                        state.save_matchfeed_progress(feeds, guild_key)

            # Let completed match posts go out before checking current ranks.
            for riot_key, entry in linked.items():
                account = entry["account"]
                region = account.get("region") or app.settings.affinity
                await asyncio.sleep(2.3)
                try:
                    rank_data = await app.api.cached(
                        f"/valorant/v3/mmr/{region}/pc/{quote(account['name'])}/{quote(account['tag'])}",
                        MATCHFEED_CACHE_SECONDS,
                    )
                    current = (rank_data.get("current") or {}) if isinstance(rank_data, dict) else {}
                    tier = current.get("tier") or {}
                    if not tier:
                        raise ValueError("Rank response did not include a current tier")
                    tier_id = int(tier.get("id") or 0)
                    tier_name = tier.get("name") or "Unrated"
                    previous = rank_states.get(riot_key)
                    act_record = (previous or {}).get("act")
                    if previous is not None and int(previous.get("tier_id") or 0) != tier_id:
                        from_id = int(previous.get("tier_id") or 0)
                        direction = "up" if tier_id > from_id else "down"
                        context_line = None
                        try:
                            match_text = match_context(histories.get(riot_key), direction,
                                                       datetime.now(timezone.utc), parse_stored, parse_time)
                            count = None
                            if (direction == "up" and rank_group(tier_id) is not None
                                    and rank_group(tier_id) != rank_group(from_id)):
                                history = rank_histories.get(riot_key)
                                if not history:
                                    await asyncio.sleep(2.3)
                                    history = await app.api.cached(
                                        f"/valorant/v1/mmr-history/{region}/{quote(account['name'])}/{quote(account['tag'])}",
                                        MATCHFEED_CACHE_SECONDS,
                                    )
                                    history = history if isinstance(history, list) else []
                                count, act_record = count_rank_entry(act_record, history, tier_id)
                            context_line = rank_card_context(match_text, count, tier_name)
                        except Exception as exc:
                            logger.warning(f"Rank change context unavailable for {account['name']}#{account['tag']}: {exc}")
                        rank_changes.append({
                            "riot_key": riot_key,
                            "user_ids": sorted(entry["user_ids"]),
                            "name": account["name"],
                            "from_id": int(previous.get("tier_id") or 0),
                            "from_name": previous.get("tier_name") or "Unrated",
                            "to_id": tier_id,
                            "to_name": tier_name,
                            "direction": "up" if tier_id > int(previous.get("tier_id") or 0) else "down",
                            "from_rr": previous.get("rr"),
                            "to_rr": current.get("rr"),
                            "rr_change": current.get("last_change"),
                            "context": context_line,
                        })
                    updated_rank = {
                        "tier_id": tier_id, "tier_name": tier_name, "rr": current.get("rr")
                    }
                    if act_record:
                        updated_rank["act"] = act_record
                    if updated_rank != previous:
                        rank_state_updates[riot_key] = updated_rank
                except Exception as exc:
                    logger.warning(f"Match feed rank check failed for {account['name']}#{account['tag']}: {exc}")

            for event in rank_changes:
                try:
                    card = await app.images.rank_change_image(
                        event["name"], event["from_id"], event["from_name"],
                        event["to_id"], event["to_name"], event["direction"],
                        event["from_rr"], event["to_rr"], event["rr_change"],
                        context=event.get("context"),
                    )
                    image_bytes = card.fp.getvalue()
                except Exception as exc:
                    logger.warning(f"Could not render rank change card for {event['name']}: {exc}")
                    continue
                for guild_key, feed in feeds.items():
                    guild = self.client.get_guild(int(guild_key))
                    if guild is None:
                        continue
                    matching_users = []
                    for user_id in event["user_ids"]:
                        if await guild_member(guild, user_id):
                            matching_users.append(user_id)
                    if not matching_users:
                        continue
                    channel = self.client.get_channel(int(feed.get("channel_id", 0)))
                    if channel is None:
                        try:
                            channel = await self.client.fetch_channel(int(feed["channel_id"]))
                        except (discord.NotFound, discord.Forbidden, discord.HTTPException) as exc:
                            logger.warning(f"Could not resolve rank feed channel for guild {guild_key}: {exc}")
                            continue
                    direction_text = "ranked up" if event["direction"] == "up" else "deranked"
                    mention_text = " ".join(f"<@{user_id}>" for user_id in matching_users)
                    try:
                        await channel.send(
                            content=f"{mention_text} {direction_text}!",
                            file=discord.File(io.BytesIO(image_bytes), filename="rank-change.png"),
                            allowed_mentions=discord.AllowedMentions(users=True, roles=False, everyone=False),
                        )
                    except discord.HTTPException as exc:
                        logger.warning(f"Could not post rank change for {event['name']} in guild {guild_key}: {exc}")
            if rank_state_updates:
                rank_states.update(rank_state_updates)
                state.save_rank_states(rank_states)


class WeeklyRecapWorker(Worker):
    """Posts last week's recap on Sunday evening, warming the API cache shortly before the week closes."""
    name = "weekly-recap"
    interval = 60

    def __init__(self, client, app):
        super().__init__(client, app)
        self.prefetched_for = None  # week end whose data is already cached

    async def run_once(self):
        app = self.app
        sources = app.weekly_recap_sources()
        now = datetime.now(timezone.utc)
        upcoming = weekly_stats.next_week_end(now)
        if self.prefetched_for != upcoming:
            accounts = app.state.load_accounts()
            lead = weekly_stats.prefetch_lead(weekly_stats.unique_account_count(accounts))
            if now >= upcoming - lead and app.state.load_matchfeeds():
                self.prefetched_for = upcoming
                await weekly_recap.prefetch_weekly_recap(
                    accounts, cached_api=app.api.cached, is_cached=app.api.is_cached, history=app.history.history,
                    load_summaries=app.premier.load_summaries, affinity=app.settings.affinity,
                    start=weekly_stats.week_start_for(upcoming), end=upcoming)
                now = datetime.now(timezone.utc)
        await weekly_recap.run_weekly_recap(client=self.client, now=now, save_weekly_recaps=app.state.save_weekly_recaps,
                                            **sources)


WORKERS = (QueueReminderWorker, PlaySessionWorker, MatchFeedWorker, WeeklyRecapWorker)

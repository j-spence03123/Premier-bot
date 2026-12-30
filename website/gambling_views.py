"""JSON for the gambling page, from one read of the site store plus the gambling store, and settling bets.

Nothing here makes a HenrikDev request: bets and game-win rewards are settled from the matches the bot has already
published, the first time the page is used after each sync. Discord IDs stay on the server, and so does the dealer's
hidden card.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from website import blackjack, gambling_odds
from website.gambling_state import MAX_OPEN_BETS, STARTING_CREDITS, WIN_REWARD, GamblingStore
from website.premier_state import now_iso
from website.store import SiteReader
from website.views import SiteView, _result, _when

BET_WINDOW = timedelta(days=14)        # a bet on someone who doesn't play for this long is refunded
SCOREBOARD_WAIT = timedelta(days=3)    # so is one that needs a scoreboard the bot couldn't get in this long
CASH_OUT_HOLD = timedelta(hours=1)     # how long a game already under way at a cash out has to finish and count
REWARD_LOOKBACK = timedelta(days=30)   # how far back each settling looks for wins that arrived late
NEVER = datetime.min.replace(tzinfo=timezone.utc)
SETTLED_BETS = 15
RECENT_RESULTS = 5


def _stamp(moment: datetime) -> str:
    """Seconds without a zone, so it sorts before any stored time in the same second, whatever its precision."""
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")


class GamblingView:
    def __init__(self, reader: SiteReader, store: GamblingStore, *, viewer_id: str, viewer_name: str):
        self.reader = reader
        self.store = store
        self.site = SiteView(reader)
        self.viewer_id = viewer_id
        self.viewer_name = viewer_name
        self.ids = {slug: discord_id for slug, discord_id in reader.member_ids().items() if slug in self.site.members}
        self.slug_of = {discord_id: slug for slug, discord_id in self.ids.items()}
        self.puuids: dict[str, list[str]] = {}  # Discord ID -> their linked accounts
        for account in self.site.accounts:
            if account["puuid"] and account["member_slug"] in self.ids:
                self.puuids.setdefault(self.ids[account["member_slug"]], []).append(account["puuid"])
        self.checked = reader.history_checked()  # account -> when its match history was last fetched
        self._documents: dict[str, dict[str, Any] | None] = {}
        self._recent: dict[str, tuple[list[gambling_odds.Facts], list[dict[str, Any]]]] = {}

    @property
    def viewer_member(self) -> str | None:
        return self.slug_of.get(self.viewer_id)

    def name(self, discord_id: str, fallback: str) -> str:
        slug = self.slug_of.get(discord_id)
        return str(self.site.members[slug]["display_name"]) if slug else fallback

    # ---------- Matches ----------
    def facts(self, item: dict[str, Any]) -> gambling_odds.Facts:
        """What a stored match row says for bets, with the play tags when its scoreboard is in."""
        match_id = item["match_id"]
        if match_id not in self._documents:
            match = self.reader.match(match_id) if item["has_detail"] else None
            self._documents[match_id] = match["detail"] if match else None
        return gambling_odds.match_facts(item["row"], self._documents[match_id], item["puuid"])

    def settle(self) -> None:
        """Finish the bets and pay for the game wins the latest sync brought in, once per sync."""
        synced_at = self.reader.meta().get("last_success_at")
        synced = _when(synced_at)
        if not synced_at or synced is None or self.store.settled_sync() == synced_at:
            return
        results = [outcome for bet in self.store.open_bets() if (outcome := self.outcome(bet, synced))]
        picks, cash_outs = self.acca_outcomes(synced)
        self.store.settle_sync(synced_at, results, self.new_wins(synced), picks, cash_outs)

    def first_game(self, player_id: str, placed: datetime) -> tuple[datetime, dict[str, Any]] | None:
        """The game a bet placed then is about, once it has been played and stored."""
        games = [(started, item) for item in self.reader.player_rows(self.puuids.get(player_id, []), since=_stamp(placed))
                 if (started := _when(item["started_at"])) and placed < started <= placed + BET_WINDOW]
        return min(games, key=lambda game: game[0]) if games else None

    def acca_outcomes(self, synced: datetime) -> tuple[list[tuple[int, str, str | None]], list[tuple[int, str]]]:
        """(results for the picks of live accas, earliest game first, the cash outs to pay and when each was asked for).

        A cash out doesn't stop a game that was already under way when it was asked for, which the site only hears about
        once it's over. So it's paid when the match histories of everyone still to play, fetched an hour later, have no
        such game; until then, any result from one counts as usual and calls the cash out off. A sync alone isn't enough:
        it can go through without a history it couldn't get. An account that can't be checked at all, such as one unlinked
        to hide a game, holds the cash out up for as long as an open bet would wait.
        """
        found, cash_outs = [], []
        for acca in self.store.live_accas():
            placed, asked = _when(acca["placed_at"]), _when(acca["cash_at"])
            under_way, seen = False, synced
            for pick in acca["picks"]:
                if pick["status"] != "open":
                    continue
                seen = min([seen, *(_when(self.checked.get(puuid)) or NEVER for puuid in pick["accounts"])])
                game = self.first_game(pick["player_id"], placed) if placed else None
                if asked and (game is None or game[0] > asked):
                    continue
                under_way = True
                if outcome := self.outcome({**pick, "placed_at": acca["placed_at"]}, synced):
                    found.append((game[0] if game else synced, outcome))
            if asked and not under_way and (seen >= asked + CASH_OUT_HOLD or synced >= asked + BET_WINDOW):
                cash_outs.append((acca["id"], acca["cash_at"]))
        return [outcome for _, outcome in sorted(found, key=lambda item: item[0])], cash_outs

    def outcome(self, bet: dict[str, Any], synced: datetime) -> tuple[int, str, str | None] | None:
        """How the player's first game after the bet settles it, or None while there's nothing to go on yet."""
        placed = _when(bet["placed_at"])
        if placed is None:
            return bet["id"], "void", None
        game = self.first_game(bet["player_id"], placed)
        if game is None:
            return (bet["id"], "void", None) if synced > placed + BET_WINDOW else None
        started, item = game
        if gambling_odds.MARKETS[bet["market"]].needs_tags and not item["has_detail"] \
                and synced <= started + SCOREBOARD_WAIT:
            return None
        return bet["id"], gambling_odds.grade(bet["market"], bet["line"], self.facts(item)), item["match_id"]

    def new_wins(self, synced: datetime) -> list[tuple[str, str, str, str]]:
        """Games won since each account's wins started to count; the store pays for each only once."""
        owners = {puuid: discord_id for discord_id, puuids in self.puuids.items() for puuid in puuids}
        since = self.store.reward_since()
        if new := owners.keys() - since.keys():
            self.store.add_reward_accounts(new, now_iso())
        counting = {puuid: start for puuid in owners if (start := _when(since.get(puuid)))}
        if not counting:
            return []
        floor = max(min(counting.values()), synced - REWARD_LOOKBACK)
        return [(item["match_id"], item["puuid"], owners[item["puuid"]], self.name(owners[item["puuid"]], "Member"))
                for item in self.reader.player_rows(counting, since=_stamp(floor))
                if item["row"].get("won") is True and (started := _when(item["started_at"]))
                and started > counting[item["puuid"]]]

    # ---------- Pieces of the page ----------
    def recent(self, discord_id: str) -> tuple[list[gambling_odds.Facts], list[dict[str, Any]]]:
        """(what a member's recent matches say for bets, the matches), newest first, over all their linked accounts."""
        if discord_id not in self._recent:
            rows = self.reader.player_rows(self.puuids.get(discord_id, []), limit=gambling_odds.SAMPLE_GAMES)
            self._recent[discord_id] = [self.facts(item) for item in rows], rows
        return self._recent[discord_id]

    def offers(self, member: str) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        """(the markets on a member's next game, their recent matches)."""
        games, rows = self.recent(self.ids.get(member, ""))
        return gambling_odds.offers(games), rows

    def players(self) -> list[dict[str, Any]]:
        """Everyone who can be bet on, whoever played last first."""
        found = []
        for slug, discord_id in self.ids.items():
            if discord_id not in self.puuids:
                continue
            markets, rows = self.offers(slug)
            newest = rows[0] if rows else None
            found.append({
                "member": slug, "display_name": self.site.members[slug]["display_name"],
                "agent": self.site.agent(newest["row"].get("agent_id"), newest["row"].get("agent")) if newest else None,
                "last_played": newest["started_at"] if newest else None,
                "recent": [_result(item["row"].get("won")) for item in rows[:RECENT_RESULTS]], "markets": markets,
            })
        found.sort(key=lambda player: str(player["display_name"]).casefold())
        found.sort(key=lambda player: player["last_played"] or "", reverse=True)
        return found

    def bet(self, bet: dict[str, Any]) -> dict[str, Any]:
        match_id = bet["match_id"]
        return {
            "id": bet["id"], "player": {"member": self.slug_of.get(bet["player_id"]),
                                        "display_name": self.name(bet["player_id"], bet["player_name"])},
            "label": gambling_odds.label(bet["market"], bet["line"]), "odds": bet["odds"], "stake": bet["stake"],
            "placed_at": bet["placed_at"], "status": bet["status"], "payout": bet["payout"],
            "match_id": match_id if match_id and self.reader.match(match_id) else None,
        }

    def cash_out(self, acca: dict[str, Any]) -> tuple[int | None, str | None]:
        """(what a live acca could be cashed out for now, why it can't be).

        The picks still to come are priced at today's odds, or their old ones if those were longer. So it can be worth
        less than what has landed, if they now look less likely, but never more: a player's own odds can be moved, by
        unlinking an account or by a game the site has yet to see.
        """
        statuses = [pick["status"] for pick in acca["picks"]]
        if acca["status"] != "open" or "won" not in statuses:
            return None, "You can cash out once one of your picks has landed."
        placed = _when(acca["placed_at"])
        groups: dict[str, list[dict[str, Any]]] = {}
        for pick in acca["picks"]:
            if pick["status"] == "open":
                groups.setdefault(pick["player_id"], []).append(pick)
        if placed is None or any(self.first_game(player, placed) for player in groups):
            return None, "No cash out right now: a pick's game has been played and is waiting for its scoreboard."
        for player, picks in groups.items():
            linked, used = set(self.puuids.get(player, [])), set(picks[0]["accounts"])
            if not used or not used <= linked:
                name = self.name(player, picks[0]["player_name"])
                return None, f"No cash out: {name} has unlinked an account since you placed this."
        now = [max(picks[0]["group_odds"], gambling_odds.together_odds(
            self.recent(player)[0], [(pick["market"], pick["line"]) for pick in picks])) for player, picks in groups.items()]
        value = gambling_odds.cash_out_value(acca["stake"], acca["picks"], now)
        return (value, None) if value else (None, "It isn't worth a whole credit to cash out right now.")

    def acca(self, acca: dict[str, Any]) -> dict[str, Any]:
        live = acca["status"] in ("open", "cashing")
        odds = gambling_odds.acca_odds(acca["picks"]) if live or acca["status"] == "won" else acca["odds"]
        asked = _when(acca["cash_at"])
        return {
            "id": acca["id"], "name": gambling_odds.acca_name(len(acca["picks"])), "stake": acca["stake"], "odds": odds,
            "returns": acca["stake"] * odds // 100, "placed_at": acca["placed_at"], "status": acca["status"],
            "payout": acca["payout"], "cash_out": self.cash_out(acca)[0] if live else None,
            "cashing": {"value": acca["cash_value"], "pays_at": _stamp(asked + CASH_OUT_HOLD) + "Z"}
            if acca["status"] == "cashing" and asked else None,
            "picks": [{**self.bet({**pick, "stake": acca["stake"], "placed_at": acca["placed_at"], "payout": 0}),
                       # Nothing rides on a pick that was still to come when the acca was lost or cashed out.
                       "status": pick["status"] if live or pick["status"] != "open" else "off"}
                      for pick in acca["picks"]],
        }

    def leaderboard(self, standings: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
        """Everyone on the site and anyone else who has played, most credits first; equal credits share a place."""
        fresh = {"credits": STARTING_CREDITS, "in_play": 0, "game_wins": 0, "bets": 0, "bets_open": 0, "bets_won": 0,
                 "bets_lost": 0, "hands_won": 0, "hands_lost": 0}
        rows = []
        for user in {**standings, **self.slug_of, self.viewer_id: None}:
            row = {**fresh, **standings.get(user, {})}
            stored = row.pop("name", self.viewer_name)
            rows.append({"member": self.slug_of.get(user), "display_name": self.name(user, stored),
                         "you": user == self.viewer_id, **row})
        rows.sort(key=lambda row: (-row["credits"], str(row["display_name"]).casefold()))
        for row in rows:
            row["place"] = 1 + sum(other["credits"] > row["credits"] for other in rows)
        return rows

    def hand(self, hand: dict[str, Any] | None) -> dict[str, Any] | None:
        """A blackjack hand as its player may see it: the dealer's second card stays hidden until the hand is over."""
        if hand is None:
            return None
        over = hand["result"] is not None
        dealer = hand["dealer"] if over else hand["dealer"][:1]
        return {"id": hand["id"], "stake": hand["stake"], "doubled": hand["doubled"], "player": hand["player"],
                "player_total": blackjack.total(hand["player"]), "dealer": dealer,
                "dealer_total": blackjack.total(dealer), "result": hand["result"], "payout": hand["payout"]}

    def credits(self) -> int:
        return int(self.store.standings().get(self.viewer_id, {}).get("credits", STARTING_CREDITS))

    def page(self, csrf: str) -> dict[str, Any]:
        standings = self.store.standings()
        board = self.leaderboard(standings)
        return {
            "csrf": csrf, "me": next(row for row in board if row["you"]),
            "rules": {"starting_credits": STARTING_CREDITS, "win_reward": WIN_REWARD, "refund_days": BET_WINDOW.days,
                      "max_open_bets": MAX_OPEN_BETS, "min_games": gambling_odds.MIN_GAMES,
                      "sample_games": gambling_odds.SAMPLE_GAMES, "max_picks": gambling_odds.MAX_PICKS,
                      "max_acca_odds": gambling_odds.MAX_ACCA_ODDS},
            "players": self.players(), "bets": [self.bet(bet) for bet in self.store.user_bets(self.viewer_id, SETTLED_BETS)],
            "accas": [self.acca(acca) for acca in self.store.user_accas(self.viewer_id, SETTLED_BETS)],
            "hand": self.hand(self.store.active_hand(self.viewer_id)), "leaderboard": board,
        }

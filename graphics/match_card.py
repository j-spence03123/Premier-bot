import logging
import re

from PIL import Image, ImageDraw

from utils.formatting import parse_time, uk_time
from utils.match_summary import _clutch_rounds, _play_headline, _play_recap
from utils.performance_score import riot_performance
from utils.riot_id import riot_key

from .assets import (
    BACKGROUND,
    BLUE,
    BODY_TEXT,
    DIM,
    GOLD,
    GREEN,
    MUTED,
    PANEL,
    PANEL_EDGE,
    PS_GRADE_COLOURS,
    RED,
    TEXT,
    draw_bar,
    draw_gradient_box,
    draw_map_hero,
    draw_round_bar,
    draw_tag,
    encode_png,
    fit_text,
    match_font,
    paste_contained,
    readable_font,
    tag_width,
    wrap_image_text,
)
from .round_strip import round_results

logger = logging.getLogger(__name__)
_reported_gaps = set()


def _report_missing_fields(detail):
    """Log once per process when match data lacks fields some tags depend on, so a dead tag is noticed."""
    kills = detail.get("kills") or []
    players = detail.get("players") or []
    gaps = []
    if kills and not any("assistants" in event for event in kills):
        gaps.append(("assistants", "kill events have no assist lists; TOURIST counts kills only and "
                                   "KILL STEALER can't be awarded"))
    if players and not any("afk_rounds" in (player.get("behavior") or {}) for player in players):
        gaps.append(("afk_rounds", "player behaviour has no afk_rounds; AFK can't be awarded"))
    for key, message in gaps:
        if key not in _reported_gaps:
            _reported_gaps.add(key)
            logger.warning("Match data: %s", message)


# Tags every eligible player keeps, even when a teammate earned the same one.
SHARED_TAGS = {"ACE", "4K", "3K", "CLUTCH", "VICTIM", "GIGA VICTIM", "PI", "KNIFE", "KNIFED", "AFK"}
PI_KILLS, PI_DEATHS = 3, 14  # a running 3/14 at any point in the match
OPERATOR_MIN_KILLS = 6
EXIT_FARMER_MIN_KILLS = 2
EXIT_FARMER_MIN_SHARE = 0.1  # exit kills as a share of the player's total kills
SPIKE_TIMER_MS = 45_000
KNIFE_WEAPONS = {"knife", "melee"}
KNIFE_WEAPON_ID = "2f59173c-4bed-b6c3-2191-dea9b58be9c7"  # valorant-api.com "Melee"
ECO_LOADOUT_RATIO = 0.5
ECO_MIN_KILLER_LOADOUT = 2500
ECO_FRAUD_MIN_KILLS = 3
ECO_FRAUD_MIN_SHARE = 0.3  # eco kills as a share of the player's total kills
PASSENGER_SCORE_RATIO = 0.8
CHOKER_MIN_LOSSES = 4
KILL_STEALER_MIN_KILLS = 4
MARTYR_MIN_ROUNDS = 3
TOURIST_IDLE_SHARE = 0.6


def _tag_key(tag):
    return tag.split(" x", 1)[0]


def _assign_unique_tags(tracked):
    """Give each tag to one eligible player, balancing tied awards across cards."""
    candidates = {}
    assigned = [[] for _ in tracked]
    for index, item in enumerate(tracked):
        for tag in item["tags"]:
            if _tag_key(tag) in SHARED_TAGS:
                assigned[index].append(tag)
            else:
                candidates.setdefault(_tag_key(tag), []).append((index, tag))
    # Settle uncontested awards before using the current award count for ties.
    for group in sorted(candidates.values(), key=len):
        index, tag = min(group, key=lambda candidate: (len(assigned[candidate[0]]), candidate[0]))
        assigned[index].append(tag)
    for item, tags in zip(tracked, assigned):
        item["tags"] = [tag for tag in item["tags"] if tag in tags]


def _is_knife(weapon):
    """HenrikDev sometimes sends the knife as {"name": None, "type": "Melee"}, so check every field."""
    if not isinstance(weapon, dict):
        return False
    return (str(weapon.get("name") or "").casefold() in KNIFE_WEAPONS
            or str(weapon.get("type") or "").casefold() in KNIFE_WEAPONS
            or str(weapon.get("id") or "").casefold() == KNIFE_WEAPON_ID)


def _round_number(round_data, index):
    number = round_data.get("id")
    return number if isinstance(number, int) else index


def _plants(detail):
    """Count bomb plants per player from the round list."""
    plants = {}
    for round_data in detail.get("rounds") or []:
        planter = ((round_data.get("plant") or {}).get("player") or {}).get("puuid")
        if planter:
            plants[planter] = plants.get(planter, 0) + 1
    return plants


def _loadouts(detail):
    """Map round number -> puuid -> loadout value for that round."""
    loadouts = {}
    for index, round_data in enumerate(detail.get("rounds") or []):
        values = {}
        for row in round_data.get("stats") or []:
            puuid = (row.get("player") or {}).get("puuid")
            value = (row.get("economy") or {}).get("loadout_value")
            if puuid and isinstance(value, (int, float)):
                values[puuid] = value
        if values:
            loadouts[_round_number(round_data, index)] = values
    return loadouts


def _round_winners(detail):
    """Map round number -> casefolded winning team id, for rounds that report one."""
    winners = {}
    for index, round_data in enumerate(detail.get("rounds") or []):
        winner = str(round_data.get("winning_team") or "").casefold()
        if winner:
            winners[_round_number(round_data, index)] = winner
    return winners


def _kill_events(detail):
    """Count Operator, eco, team and knife kills per player."""
    team_by_puuid = {p.get("puuid"): p.get("team_id") for p in detail.get("players") or [] if p.get("puuid")}
    loadouts = _loadouts(detail)
    operator, eco, team_kills, knife = {}, {}, {}, {}
    for event in detail.get("kills") or []:
        killer = (event.get("killer") or {}).get("puuid")
        victim = (event.get("victim") or {}).get("puuid")
        if not killer or not victim or killer == victim:
            continue
        killer_team = team_by_puuid.get(killer) or (event.get("killer") or {}).get("team")
        victim_team = team_by_puuid.get(victim) or (event.get("victim") or {}).get("team")
        if killer_team and killer_team == victim_team:
            team_kills[killer] = team_kills.get(killer, 0) + 1
            continue
        weapon = event.get("weapon") or {}
        weapon_name = str(weapon.get("name") or "").casefold() if isinstance(weapon, dict) else ""
        if weapon_name == "operator":
            operator[killer] = operator.get(killer, 0) + 1
        if _is_knife(weapon):
            knife[killer] = knife.get(killer, 0) + 1
        round_number = event.get("round", 0) or 0
        values = loadouts.get(round_number, {})
        mine, theirs = values.get(killer), values.get(victim)
        # Eco kill: the killer is on a full buy and the victim is on a much cheaper loadout.
        if mine is not None and theirs is not None and mine >= ECO_MIN_KILLER_LOADOUT \
                and theirs <= mine * ECO_LOADOUT_RATIO:
            eco[killer] = eco.get(killer, 0) + 1
    return operator, eco, team_kills, knife


def _number(value):
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) else 0


def _pi_players(detail):
    """Players whose running kills and deaths stood at exactly 3 and 14 at some point in the match (3.14).

    Kill events are replayed in order (round, then time in the round). Every death counts, as on the scoreboard;
    only kills of enemies count as kills.
    """
    team_by_puuid = {p.get("puuid"): p.get("team_id") for p in detail.get("players") or [] if p.get("puuid")}
    events = sorted(enumerate(event for event in detail.get("kills") or [] if isinstance(event, dict)),
                    key=lambda pair: (_number(pair[1].get("round")), _number(pair[1].get("time_in_round_in_ms")),
                                      pair[0]))
    kills, deaths, found = {}, {}, set()
    for _, event in events:
        killer = (event.get("killer") or {}).get("puuid")
        victim = (event.get("victim") or {}).get("puuid")
        if victim:
            deaths[victim] = deaths.get(victim, 0) + 1
        if killer and victim and killer != victim:
            killer_team = team_by_puuid.get(killer) or (event.get("killer") or {}).get("team")
            victim_team = team_by_puuid.get(victim) or (event.get("victim") or {}).get("team")
            if not (killer_team and killer_team == victim_team):
                kills[killer] = kills.get(killer, 0) + 1
        for puuid in (killer, victim):
            if puuid and kills.get(puuid, 0) == PI_KILLS and deaths.get(puuid, 0) == PI_DEATHS:
                found.add(puuid)
    return found


def _round_decided_at(round_data):
    """Time in the round the result was settled: the defuse, or the plant plus the spike timer. None otherwise."""
    result = str(round_data.get("result") or round_data.get("end_type") or "").casefold()
    if "defus" in result:
        moment = (round_data.get("defuse") or {}).get("round_time_in_ms")
    elif "detonat" in result or "exploded" in result:
        moment = (round_data.get("plant") or {}).get("round_time_in_ms")
        moment = moment + SPIKE_TIMER_MS if isinstance(moment, (int, float)) else None
    else:
        moment = None
    return moment if isinstance(moment, (int, float)) else None


def _exit_kills(detail):
    """Count kills per player that had no bearing on a round their team lost.

    That is a kill after the round was already decided (after the defuse or the detonation), or a kill after the
    plant by a player who was still alive when the round ended, i.e. saving and picking off someone who came for them.
    """
    team_by_puuid = {p.get("puuid"): p.get("team_id") for p in detail.get("players") or [] if p.get("puuid")}
    by_round = {}
    for event in detail.get("kills") or []:
        by_round.setdefault(event.get("round", 0) or 0, []).append(event)
    exits = {}
    for index, round_data in enumerate(detail.get("rounds") or []):
        number = _round_number(round_data, index)
        winner = str(round_data.get("winning_team") or "").casefold()
        if not winner:
            continue
        decided = _round_decided_at(round_data)
        planted = (round_data.get("plant") or {}).get("round_time_in_ms")
        events = by_round.get(number, [])
        died = {(event.get("victim") or {}).get("puuid") for event in events}
        for event in events:
            killer = (event.get("killer") or {}).get("puuid")
            victim = (event.get("victim") or {}).get("puuid")
            moment = event.get("time_in_round_in_ms")
            killer_team = team_by_puuid.get(killer) or (event.get("killer") or {}).get("team")
            victim_team = team_by_puuid.get(victim) or (event.get("victim") or {}).get("team")
            if (not killer or not victim or not killer_team or killer_team == victim_team
                    or str(killer_team).casefold() == winner or not isinstance(moment, (int, float))):
                continue
            after_round = decided is not None and moment > decided
            saving = killer not in died and isinstance(planted, (int, float)) and moment > planted
            if after_round or saving:
                exits[killer] = exits.get(killer, 0) + 1
    return exits


def _roast_events(detail, teammate_ids):
    """Per-teammate counts behind the KNIFED, TOURIST, KILL STEALER and MARTYR tags.

    ``knifed``: times knifed by an enemy. ``involved``: rounds with a kill or an assist. ``stolen``: kills
    that two or more other teammates assisted on. ``martyr``: rounds they died first and the team still won.
    """
    team_by_puuid = {p.get("puuid"): p.get("team_id") for p in detail.get("players") or [] if p.get("puuid")}
    winners = _round_winners(detail)
    counts = {"knifed": {}, "involved": {}, "stolen": {}, "martyr": {}}
    by_round = {}
    for event in detail.get("kills") or []:
        number = event.get("round", 0) or 0
        by_round.setdefault(number, []).append(event)
        killer = (event.get("killer") or {}).get("puuid")
        victim = (event.get("victim") or {}).get("puuid")
        helpers = {helper.get("puuid") for helper in event.get("assistants") or [] if isinstance(helper, dict)}
        helpers &= teammate_ids
        for helper in helpers:
            counts["involved"].setdefault(helper, set()).add(number)
        if killer in teammate_ids and victim and victim not in teammate_ids:
            counts["involved"].setdefault(killer, set()).add(number)
            if len(helpers - {killer}) >= 2:
                counts["stolen"][killer] = counts["stolen"].get(killer, 0) + 1
        if victim in teammate_ids and killer and killer not in teammate_ids:
            if _is_knife(event.get("weapon")):
                counts["knifed"][victim] = counts["knifed"].get(victim, 0) + 1
    for number, events in by_round.items():
        if not all(isinstance(event.get("time_in_round_in_ms"), (int, float)) for event in events):
            continue
        first = min(events, key=lambda event: event["time_in_round_in_ms"])
        victim = (first.get("victim") or {}).get("puuid")
        if victim in teammate_ids and winners.get(number) == str(team_by_puuid.get(victim) or "").casefold():
            counts["martyr"][victim] = counts["martyr"].get(victim, 0) + 1
    return counts


def _share_qualified(counts, players, min_count, min_share):
    """``{puuid: count}`` for players with at least ``min_count`` of these kills, making up ``min_share`` of their kills."""
    qualified = {}
    for player in players:
        puuid = player.get("puuid")
        kills = (player.get("stats") or {}).get("kills", 0)
        count = counts.get(puuid, 0)
        if count >= min_count and kills and count / kills >= min_share:
            qualified[puuid] = count
    return qualified


def _friendly_fire(player):
    return ((player.get("behavior") or {}).get("friendly_fire") or {}).get("outgoing") or 0


def _build_tracked(detail, queued_players, all_teammates, round_count, kills_per_round,
                   first_bloods, first_deaths, top_score, low_score):
    """Work out each queued player's stat line and the tags they earned this match."""
    _report_missing_fields(detail)
    clutch_wins, clutch_losses = _clutch_rounds(detail, all_teammates)
    plants = _plants(detail)
    operator_kills, eco_kills, team_kills, knife_kills = _kill_events(detail)
    exit_kills = _exit_kills(detail)
    pi_players = _pi_players(detail)
    teammate_ids = {p.get("puuid") for p in all_teammates}

    def team_max(counts):
        return max((counts.get(puuid, 0) for puuid in teammate_ids), default=0)

    roast = _roast_events(detail, teammate_ids)
    knifed, involved, stolen, martyr = roast["knifed"], roast["involved"], roast["stolen"], roast["martyr"]
    most_clutch_losses, most_stolen, most_martyr = team_max(clutch_losses), team_max(stolen), team_max(martyr)
    # Rounds with no kill or assist. Only meaningful when kill events name at least one teammate.
    idle = {puuid: round_count - len(involved.get(puuid, ())) for puuid in teammate_ids} if involved else {}
    most_idle = max(idle.values(), default=0)

    assists_by_id = {p.get("puuid"): (p.get("stats") or {}).get("assists", 0) for p in all_teammates}
    damage_by_id = {
        p.get("puuid"): round(((p.get("stats") or {}).get("damage") or {}).get("dealt", 0) / round_count)
        for p in all_teammates
    }
    most_assists = max(assists_by_id.values(), default=0)
    highest_adr = max(damage_by_id.values(), default=0)
    most_first_bloods = team_max(first_bloods)
    most_first_deaths = team_max(first_deaths)
    most_plants = team_max(plants)
    eco_qualified = _share_qualified(eco_kills, all_teammates, ECO_FRAUD_MIN_KILLS, ECO_FRAUD_MIN_SHARE)
    most_eco_kills = max(eco_qualified.values(), default=0)
    most_team_kills = team_max(team_kills)
    exit_qualified = _share_qualified(exit_kills, all_teammates, EXIT_FARMER_MIN_KILLS, EXIT_FARMER_MIN_SHARE)
    most_exit_kills = max(exit_qualified.values(), default=0)
    most_friendly_fire = max((_friendly_fire(p) for p in all_teammates), default=0)
    operator_share = {}
    for player in all_teammates:
        puuid = player.get("puuid")
        kills = (player.get("stats") or {}).get("kills", 0)
        if operator_kills.get(puuid, 0) >= OPERATOR_MIN_KILLS and kills:
            share = operator_kills[puuid] / kills
            if share >= 0.4:
                operator_share[puuid] = share
    best_operator = max(operator_share.values(), default=0)
    headshot_rates = {}
    for player in all_teammates:
        stats = player.get("stats") or {}
        shots = sum(stats.get(part, 0) for part in ("headshots", "bodyshots", "legshots"))
        if stats.get("kills", 0) >= 15 and shots:
            headshot_rates[player.get("puuid")] = round(stats.get("headshots", 0) * 100 / shots)
    highest_hs = max(headshot_rates.values(), default=0)
    lowest_hs = min(headshot_rates.values(), default=100)
    lowest_deaths = min(((p.get("stats") or {}).get("deaths", 0) for p in all_teammates), default=0)
    tracked = []
    for p in queued_players:
        st = p.get("stats", {})
        shots = st.get("headshots", 0) + st.get("bodyshots", 0) + st.get("legshots", 0)
        hs = round(st.get("headshots", 0) * 100 / shots) if shots else 0
        tags = []
        puuid = p.get("puuid")
        round_kills = [kills_per_round[r].get(puuid, 0) for r in kills_per_round]
        # Each round counts once, at its own size: an ace and a 4K in another round earn both ACE and 4K.
        if any(kills >= 5 for kills in round_kills): tags.append("ACE")
        if quads := round_kills.count(4): tags.append(f"4K x{quads}")
        if triples := round_kills.count(3): tags.append(f"3K x{triples}")
        if top_score is not None and st.get("score", 0) == top_score: tags.append("MVP")
        if most_first_bloods >= 3 and first_bloods.get(puuid, 0) == most_first_bloods: tags.append("ENTRY")
        if most_first_deaths >= 4 and first_deaths.get(puuid, 0) == most_first_deaths: tags.append("BAITED")
        if best_operator and operator_share.get(puuid) == best_operator: tags.append("OPERATOR")
        if most_plants >= 4 and plants.get(puuid, 0) == most_plants: tags.append("PLANTER")
        if most_eco_kills and eco_qualified.get(puuid) == most_eco_kills: tags.append("ECO FRAUD")
        if most_team_kills and team_kills.get(puuid, 0) == most_team_kills:
            tags.append("TEAM KILLER")
        elif not most_team_kills and most_friendly_fire >= 100 and _friendly_fire(p) == most_friendly_fire:
            tags.append("TEAM KILLER")
        if highest_hs >= 30 and headshot_rates.get(puuid) == highest_hs: tags.append("DINK MACHINE")
        if lowest_hs <= 15 and headshot_rates.get(puuid) == lowest_hs: tags.append("BODY SHOOTER")
        if most_assists >= 8 and assists_by_id.get(puuid, 0) == most_assists: tags.append("ASSIST KING")
        if knife_kills.get(puuid, 0):
            tags.append("KNIFE" if knife_kills[puuid] == 1 else f"KNIFE x{knife_kills[puuid]}")
        if most_exit_kills and exit_qualified.get(puuid) == most_exit_kills:
            tags.append("EXIT FARMER")
        if highest_adr >= 160 and damage_by_id.get(puuid, 0) == highest_adr: tags.append("DAMAGE DEALER")
        if round_count >= 10 and ((st.get("deaths", 0) / round_count) <= 0.45) and st.get("deaths", 0) == lowest_deaths:
            tags.append("SURVIVOR")
        if clutch_wins.get(puuid, 0):
            tags.append(f"CLUTCH x{clutch_wins[puuid]}")
        # Total deaths against rounds played: more deaths than rounds takes a revive and dying again.
        deaths = st.get("deaths", 0)
        if round_count > 0 and deaths > round_count: tags.append("GIGA VICTIM")
        elif round_count > 0 and deaths == round_count: tags.append("VICTIM")
        if puuid in pi_players: tags.append("PI")
        if low_score is not None and st.get("score", 0) == low_score: tags.append("LVP")
        if knifed.get(puuid, 0):
            tags.append("KNIFED" if knifed[puuid] == 1 else f"KNIFED x{knifed[puuid]}")
        if (most_clutch_losses >= CHOKER_MIN_LOSSES and clutch_losses.get(puuid, 0) == most_clutch_losses
                and not clutch_wins.get(puuid)):
            tags.append("CHOKER")
        if round_count >= 10 and most_idle >= TOURIST_IDLE_SHARE * round_count and idle.get(puuid) == most_idle:
            tags.append("TOURIST")
        if most_stolen >= KILL_STEALER_MIN_KILLS and stolen.get(puuid, 0) == most_stolen: tags.append("KILL STEALER")
        if most_martyr >= MARTYR_MIN_ROUNDS and martyr.get(puuid, 0) == most_martyr: tags.append("MARTYR")
        afk_rounds = (p.get("behavior") or {}).get("afk_rounds")
        if isinstance(afk_rounds, (int, float)) and afk_rounds >= 1: tags.append("AFK")
        tracked.append({"p": p, "st": st, "hs": hs, "tags": tags,
                        "fb": first_bloods.get(puuid, 0), "fd": first_deaths.get(puuid, 0),
                        "adr": damage_by_id.get(puuid, 0)})
    _assign_unique_tags(tracked)
    _assign_passenger(tracked, all_teammates, low_score)
    return tracked


def _assign_passenger(tracked, all_teammates, low_score):
    """Tag the next-lowest scorer after the LVP, when they also scored well below the team."""
    scores = {p.get("puuid"): (p.get("stats") or {}).get("score", 0) for p in all_teammates}
    if len(scores) < 3 or low_score is None:
        return
    lvp = next((item["p"].get("puuid") for item in tracked if "LVP" in item["tags"]), None)
    if lvp is None:
        lvp = next(puuid for puuid, score in scores.items() if score == low_score)
    others = {puuid: score for puuid, score in scores.items() if puuid != lvp}
    passenger_score = min(others.values())
    average = sum(scores.values()) / len(scores)
    if passenger_score >= average * PASSENGER_SCORE_RATIO:
        return
    eligible = [item for item in tracked if others.get(item["p"].get("puuid")) == passenger_score]
    if eligible:
        min(eligible, key=lambda item: len(item["tags"]))["tags"].append("PASSENGER")


def _server_names(players, discord_names):
    """``{riot name casefolded: (spelling, server name)}`` for names that map to exactly one player."""
    labels, spellings = {}, {}
    for player in players:
        spelling = " ".join((player.get("name") or "").split())
        name = spelling.casefold()
        if not name:
            continue
        display = " ".join((discord_names or {}).get(riot_key(player), "").split()).lstrip("@").strip()
        labels[name] = "" if name in labels else display
        spellings[name] = spelling
    return {name: (spellings[name], label) for name, label in labels.items() if label}


def _swap_names(text, names, label):
    options = "|".join(re.escape(names[name][0]) for name in sorted(names, key=len, reverse=True))
    return re.sub(rf"(?<![\w@])@?({options})(?!\w)", lambda match: label(names[match[1].casefold()][1]),
                  " ".join(text.split()), flags=re.IGNORECASE)


def _headline_names(headline, players, discord_names):
    """Use server names in the headline too, so it names the same people the recap mentions."""
    names = _server_names(players, discord_names)
    return _swap_names(headline, names, str) if names else headline


def card_recap_text(recap, players, discord_names):
    """A recap's headline and text as the match card shows them, with the server's names for the squad."""
    body, _ = _recap_mentions(" ".join(str((recap or {}).get("recap") or "").split()), players, discord_names)
    headline = _headline_names(str((recap or {}).get("headline") or ""), players, discord_names)
    return {"headline": " ".join(headline.split()), "body": body}


def _recap_mentions(text, players, discord_names):
    """Replace unambiguous Riot names with the server names for this card."""
    names = _server_names(players, discord_names)
    if not names:
        return text, None
    text = _swap_names(text, names, lambda display: "@" + display.replace(" ", "\u00a0"))
    labels = {"@" + display.replace(" ", "\u00a0") for _, display in names.values()}
    mentions = "|".join(re.escape(label) for label in sorted(labels, key=len, reverse=True))
    return text, re.compile(rf"({mentions})(?!\w)")


def _tag_context(detail, all_teammates):
    """Kills per round, first bloods and first deaths by PUUID, and the team's top and lowest combat score."""
    stats_by_id, kills_per_round, first_bloods, first_deaths = {}, {}, {}, {}
    for kill in detail.get("kills") or []:
        killer = (kill.get("killer") or {}).get("puuid")
        round_number = kill.get("round", 0) or 0
        if killer:
            kills_per_round.setdefault(round_number, {}).setdefault(killer, 0)
            kills_per_round[round_number][killer] += 1
    kill_events_by_round = {}
    for event in detail.get("kills") or []:
        kill_events_by_round.setdefault(event.get("round", 0) or 0, []).append(event)
    for events in kill_events_by_round.values():
        if not events:
            continue
        first_event = min(events, key=lambda event: event.get("time_in_round_in_ms", 0))
        first_killer = (first_event.get("killer") or {}).get("puuid")
        first_victim = (first_event.get("victim") or {}).get("puuid")
        if first_killer:
            first_bloods[first_killer] = first_bloods.get(first_killer, 0) + 1
        if first_victim:
            first_deaths[first_victim] = first_deaths.get(first_victim, 0) + 1
    for p in all_teammates:
        st = p.get("stats", {})
        stats_by_id[p.get("puuid")] = st
    scores = [stats.get("score", 0) for stats in stats_by_id.values()]
    top_score = max(scores) if scores else None
    low_score = min(scores) if scores else None
    return kills_per_round, first_bloods, first_deaths, top_score, low_score


def play_tags(detail, team_id):
    """The play tags (MVP, ENTRY, CLUTCH x2...) each player on ``team_id`` earned, by lower-case PUUID.

    The same tags the match card draws, worked out for the whole team, so the website shows what the bot shows.
    """
    players = [p for p in detail.get("players") or []
               if str(p.get("team_id") or "").casefold() == str(team_id).casefold() and p.get("puuid")]
    if not players:
        return {}
    team = next((t for t in detail.get("teams") or []
                 if str(t.get("team_id") or "").casefold() == str(team_id).casefold()), {})
    rounds = team.get("rounds") or {}
    round_count = max((rounds.get("won") or 0) + (rounds.get("lost") or 0), 1)
    kills_per_round, first_bloods, first_deaths, top_score, low_score = _tag_context(detail, players)
    tracked = _build_tracked(detail, players, players, round_count, kills_per_round,
                             first_bloods, first_deaths, top_score, low_score)
    return {str(item["p"].get("puuid")).lower(): item["tags"] for item in tracked}


def draw_play_result(detail, queued_players, all_teammates, representative, map_path, ai_recap=None, summary_players=None, tone="no_filter", footer=None, fallback_context="", discord_names=None):
    meta = detail.get("metadata", {})
    teams = {t.get("team_id"): t for t in detail.get("teams", [])}
    team = teams.get(representative.get("team_id"), {})
    won = bool(team.get("won"))
    rounds = team.get("rounds") or {}
    our_score = rounds.get("won", 0)
    their_score = rounds.get("lost", 0)
    map_data = meta.get("map") or {}
    map_name = map_data.get("name", "Unknown")
    started = parse_time(meta.get("started_at"))
    duration_ms = meta.get("game_length_in_ms") or 0
    duration = f"{duration_ms // 60000} min" if duration_ms else "Competitive"
    kills_per_round, first_bloods, first_deaths, top_score, low_score = _tag_context(detail, all_teammates)
    round_count = max(our_score + their_score, 1)
    tracked = _build_tracked(detail, queued_players, all_teammates, round_count, kills_per_round,
                             first_bloods, first_deaths, top_score, low_score)
    focus = summary_players if summary_players is not None else all_teammates
    registered_only = summary_players is not None
    focus_ids = {p.get("puuid") for p in focus if p.get("puuid")}
    summary_tracked = [item for item in tracked if item["p"].get("puuid") in focus_ids] if registered_only else tracked
    recap = (ai_recap or {}).get("recap") or _play_recap(map_name, won, our_score, their_score, summary_tracked, focus, duration, detail, registered_only, tone)
    if fallback_context:
        recap += " " + fallback_context
    recap, mention_pattern = _recap_mentions(recap, focus, discord_names)
    headline = ((ai_recap or {}).get("headline") or _play_headline(focus, our_score, their_score, registered_only, tone))
    headline = _headline_names(headline, focus, discord_names).upper()
    drawn = "won" in rounds and "lost" in rounds and our_score == their_score and not won
    results = (round_results(detail, representative.get("team_id"), our_score, their_score)
               if type(rounds.get("won")) is int and type(rounds.get("lost")) is int else None)
    return _draw_match_card(map_name, started, duration, won, drawn, our_score, their_score, results, headline, recap,
                            mention_pattern, tracked, detail, round_count, map_path, footer)


# Player row columns: centre x of each stat (K/D/A, PS, K/D, HS%, FB/FD), and the ACS block's left edge and width.
ROW_LEFT, ROW_RIGHT = 24, 1176
STAT_CENTRES = (770, 872, 958, 1040, 1118)
ACS_LEFT, ACS_WIDTH = 520, 190
TAG_ROOM = ACS_LEFT - 40 - 116 - ROW_LEFT


def _tag_rows(draw, tags, tag_font):
    rows, used = 1, 0
    for tag in tags:
        width = tag_width(tag, tag_font) + 6
        if used and used + width > TAG_ROOM:
            rows += 1
            used = 0
        used += width
    return rows if tags else 0


def _row_height(rows):
    return max(88, 14 + 32 + rows * 34 + 10) if rows else 88


def _draw_match_card(map_name, started, duration, won, drawn, our_score, their_score, results, headline, recap,
                     mention_pattern, tracked, detail, round_count, map_path, footer):
    width, side_pad = 1200, 32
    measure = ImageDraw.Draw(Image.new("RGB", (width, 1)))
    recap_font = readable_font(recap, 22)
    recap_lines = wrap_image_text(measure, recap, recap_font, width - 2 * side_pad, 20,
                                  keep_nonbreaking_spaces=mention_pattern is not None)
    tag_font = match_font(14, True)
    # A full five-stack gets one row per player; smaller groups keep the two-column tiles.
    use_tiles = len(tracked) < FULL_SQUAD
    ordered = tracked if use_tiles else sorted(tracked, key=lambda item: item["st"].get("score", 0), reverse=True)
    row_heights = [_row_height(_tag_rows(measure, item["tags"], tag_font)) for item in ordered]
    hero_h = 262 if results else 210
    headline_y = hero_h + 14
    recap_top = headline_y + 52
    header_y = recap_top + len(recap_lines) * 36 + 22
    if use_tiles:
        tile_h = _tile_height(measure, ordered, tag_font)
        tile_rows = max(1, (len(ordered) + 1) // 2)
        rows_top = header_y
        rows_bottom = rows_top + tile_rows * (tile_h + TILE_GAP) - TILE_GAP
    else:
        rows_top = header_y + 30
        rows_bottom = rows_top + sum(row_heights) + 8 * max(len(ordered) - 1, 0)
    height = rows_bottom + (78 if footer else 28)
    image = Image.new("RGB", (width, height), BACKGROUND)
    try:
        draw_map_hero(image, map_path, (0, 0, width, hero_h))
    except Exception as exc:
        logger.warning("Match card map art could not be drawn from %s: %s", map_path, exc)
    draw = ImageDraw.Draw(image)

    # Header: map, match facts and the score.
    result_colour = MUTED if drawn else GREEN if won else RED
    title_bottom = 186
    date_label = uk_time(started).strftime("%a %d %b, %H:%M UK") if started else "Time unavailable"
    draw.text((side_pad, title_bottom - 82), f"COMPETITIVE · {duration.upper()} · {date_label.upper()}",
              font=match_font(14, True), fill=(207, 205, 212), anchor="ls")
    draw.text((side_pad, title_bottom), map_name.upper(), font=match_font(64, True), fill=TEXT, anchor="ls")
    score_font = match_font(72, True)
    theirs = str(their_score)
    draw.text((width - side_pad, title_bottom), theirs, font=score_font, fill=TEXT, anchor="rs")
    x = width - side_pad - draw.textlength(theirs, font=score_font) - 14
    dash_width = 34
    draw.rounded_rectangle((x - dash_width, title_bottom - 32, x, title_bottom - 25), radius=3, fill=DIM)
    x -= dash_width + 14
    draw.text((x, title_bottom), str(our_score), font=score_font, fill=result_colour, anchor="rs")
    label = "DRAW" if drawn else "VICTORY" if won else "DEFEAT"
    draw.text((width - side_pad, title_bottom - 82), label, font=match_font(15, True), fill=result_colour, anchor="rs")
    if results:
        draw = draw_round_bar(image, title_bottom + 22, results, side_pad, width - side_pad)

    # Headline and recap, with server names highlighted.
    headline_colour = (191, 190, 201) if drawn else GREEN if won else RED
    size = 30
    headline_font = readable_font(headline, size, True)
    while size > 22 and draw.textlength(headline, font=headline_font) > width - 2 * side_pad:
        size -= 1
        headline_font = readable_font(headline, size, True)
    headline = fit_text(draw, headline, headline_font, width - 2 * side_pad)
    draw.text((side_pad, headline_y + 20), headline, font=headline_font, fill=headline_colour, anchor="lm")
    for line_index, line in enumerate(recap_lines):
        y = recap_top + line_index * 36 + 14
        parts = mention_pattern.split(line) if mention_pattern else [line]
        prefix = ""
        for index, part in enumerate(parts):
            x = side_pad + draw.textlength(prefix, font=recap_font)
            draw.text((x, y), part, font=recap_font, fill=(149, 190, 255) if index % 2 else (226, 226, 232), anchor="lm")
            prefix += part

    if use_tiles:
        tile_w = (width - 2 * ROW_LEFT - TILE_GAP) // 2
        for index, item in enumerate(ordered):
            column, row = index % 2, index // 2
            if len(ordered) % 2 and row == tile_rows - 1:
                x = (width - tile_w) // 2  # an odd player out sits in the middle
            else:
                x = ROW_LEFT + column * (tile_w + TILE_GAP)
            draw = _draw_player_tile(image, item, x, rows_top + row * (tile_h + TILE_GAP), tile_w, tile_h, round_count,
                                     tag_font)
        _draw_footer(draw, footer, side_pad, rows_bottom)
        return encode_png(image)

    # Column headings, printed once.
    heading_font = match_font(12, True)
    draw.text((ROW_LEFT + 116, header_y + 10), "PLAYER", font=heading_font, fill=MUTED, anchor="lm")
    draw.text((ACS_LEFT, header_y + 10), "ACS", font=heading_font, fill=MUTED, anchor="lm")
    for centre, heading in zip(STAT_CENTRES, ("K / D / A", "PS", "K/D", "HS%", "FB / FD")):
        draw.text((centre, header_y + 10), heading, font=heading_font, fill=MUTED, anchor="mm")

    lobby_scores = sorted(((p.get("stats") or {}).get("score", 0) for p in detail.get("players") or []), reverse=True)
    best_acs = max(round((item["st"].get("score", 0)) / round_count) for item in ordered) if ordered else 1
    top_lobby = max(round(lobby_scores[0] / round_count), best_acs, 1) if lobby_scores else max(best_acs, 1)
    y = rows_top
    for item, row_h in zip(ordered, row_heights):
        draw = _draw_player_row(image, item, y, row_h, round_count, lobby_scores, top_lobby, tag_font)
        y += row_h + 8

    _draw_footer(draw, footer, side_pad, rows_bottom)
    return encode_png(image)


def _draw_footer(draw, footer, side_pad, rows_bottom):
    if not footer:
        return
    footer_font = match_font(14, True)
    text = footer.upper()
    box_w = int(footer_font.getlength(text)) + 28
    draw.rounded_rectangle((side_pad, rows_bottom + 24, side_pad + box_w, rows_bottom + 54), radius=6,
                           fill=(42, 41, 48), outline=(61, 58, 68))
    draw.text((side_pad + box_w / 2, rows_bottom + 39), text, font=footer_font, fill=BODY_TEXT, anchor="mm")


FULL_SQUAD = 5
TILE_GAP = 18


def _tile_height(draw, tracked, tag_font):
    """Every tile is as tall as the one with the most rows of tags."""
    tile_w = (1200 - 2 * ROW_LEFT - TILE_GAP) // 2
    limit = tile_w - 132
    most = 1
    for item in tracked:
        used, rows = 0, 1
        for tag in item["tags"]:
            width = tag_width(tag, tag_font)
            if used and used + width > limit:
                rows += 1
                used = 0
            used += width + 6
        most = max(most, rows)
    return 208 + (most - 1) * 32


def _draw_player_tile(image, item, x, y, tile_w, tile_h, round_count, tag_font):
    """The two-column player tile: icon, name, tags, then KDA / PS / ACS / KD with HS, FB and FD underneath.

    PS is Riot's Performance Score, coloured by its grade; it's left out when the match data has none.
    """
    p, st = item["p"], item["st"]
    right = x + tile_w
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((x, y, right, y + tile_h), radius=14, fill=(28, 27, 31), outline=(42, 40, 45), width=1)
    paste_contained(image, p.get("_play_icon"), (x + 18, y + 18, x + 94, y + 94))
    draw = ImageDraw.Draw(image)
    name = str(p.get("name", "?"))
    name_x = x + 112
    size = 25
    name_font = readable_font(name, size, True)
    while size > 18 and draw.textlength(name, font=name_font) > right - name_x - 20:
        size -= 1
        name_font = readable_font(name, size, True)
    draw.text((name_x, y + 18), fit_text(draw, name, name_font, right - name_x - 20), font=name_font, fill=BLUE,
              anchor="lt")
    tx, tag_row = name_x, 0
    for tag in item["tags"]:
        if tx > name_x and tx + tag_width(tag, tag_font) > right - 20:
            tag_row += 1
            tx = name_x
        tx = draw_tag(image, tx, y + 54 + tag_row * 32, tag, tag_font, height=30)
    draw = ImageDraw.Draw(image)
    label_y = y + 118 + tag_row * 32
    kills, deaths, assists = st.get("kills", 0), st.get("deaths", 0), st.get("assists", 0)
    cells = [("KDA", f"{kills}/{deaths}/{assists}", TEXT)]
    performance = riot_performance(p)
    if performance:
        cells.append(("PS", str(performance[0]), PS_GRADE_COLOURS.get(performance[1], TEXT)))
    cells += [("ACS", str(round(st.get("score", 0) / round_count)), TEXT), ("KD", f"{kills / max(deaths, 1):.2f}", TEXT)]
    cell_w = (tile_w - 44) // len(cells)
    for index, (label, value, colour) in enumerate(cells):
        cx = x + 22 + index * cell_w + cell_w // 2
        draw.text((cx, label_y), label, font=match_font(16), fill=(154, 151, 160), anchor="mm")
        draw.text((cx, label_y + 31), value, font=match_font(24, True), fill=colour, anchor="mm")
    draw.text(((x + right) // 2, label_y + 64), f"HS {item['hs']}% | FB {item['fb']} | FD {item['fd']}",
              font=match_font(15), fill=(155, 152, 161), anchor="mm")
    return draw


def _draw_player_row(image, item, y, row_h, round_count, lobby_scores, top_lobby, tag_font):
    p, st = item["p"], item["st"]
    mvp = "MVP" in item["tags"]
    box = (ROW_LEFT, y, ROW_RIGHT, y + row_h)
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle(box, radius=12, fill=PANEL, outline=(107, 90, 42) if mvp else PANEL_EDGE, width=1)
    if mvp:
        draw_gradient_box(image, (box[0] + 1, box[1] + 1, box[2] - 1, box[3] - 1), GOLD, 34, 0, radius=11, fade_at=0.55)
        draw = ImageDraw.Draw(image)
    icon_top = y + (row_h - 64) // 2
    paste_contained(image, p.get("_play_icon"), (ROW_LEFT + 12, icon_top, ROW_LEFT + 76, icon_top + 64))
    name_x = ROW_LEFT + 116
    name = str(p.get("name", "?"))
    agent_obj = p.get("agent") or p.get("character") or {}
    agent_name = (agent_obj.get("name") or "") if isinstance(agent_obj, dict) else str(agent_obj)
    size = 23
    name_font = readable_font(name, size, True)
    while size > 17 and draw.textlength(name, font=name_font) > TAG_ROOM - 90:
        size -= 1
        name_font = readable_font(name, size, True)
    name = fit_text(draw, name, name_font, TAG_ROOM - 90)
    name_y = y + 30 if item["tags"] else y + row_h // 2
    draw.text((name_x, name_y), name, font=name_font, fill=BLUE, anchor="lm")
    if agent_name:
        agent_x = name_x + draw.textlength(name, font=name_font) + 10
        draw.text((agent_x, name_y + 1), fit_text(draw, agent_name, match_font(15), ACS_LEFT - 40 - agent_x),
                  font=match_font(15), fill=MUTED, anchor="lm")
    tx, ty = name_x, y + 46
    for tag in item["tags"]:
        if tx > name_x and tx + tag_width(tag, tag_font) > name_x + TAG_ROOM:
            tx, ty = name_x, ty + 34
        tx = draw_tag(image, tx, ty, tag, tag_font)
    draw = ImageDraw.Draw(image)

    centre_y = y + row_h // 2
    acs = round(st.get("score", 0) / round_count)
    place = sum(score > st.get("score", 0) for score in lobby_scores) + 1
    draw.text((ACS_LEFT, centre_y - 6), str(acs), font=match_font(24, True), fill=TEXT, anchor="ls")
    draw.text((ACS_LEFT + ACS_WIDTH, centre_y - 8), f"#{place} in lobby", font=match_font(13), fill=MUTED, anchor="rs")
    draw_bar(draw, (ACS_LEFT, centre_y + 4, ACS_LEFT + ACS_WIDTH, centre_y + 12), acs / top_lobby, GOLD if mvp else BLUE)
    kills, deaths, assists = st.get("kills", 0), st.get("deaths", 0), st.get("assists", 0)
    kd = kills / max(deaths, 1)
    kd_colour = GREEN if kd >= 1.1 else RED if kd < 0.9 else TEXT
    value_font, slash_font = match_font(22, True), match_font(22)
    _draw_split(draw, STAT_CENTRES[0], centre_y, [str(kills), str(deaths), str(assists)], "/", value_font, slash_font)
    performance = riot_performance(p)
    if performance:
        draw.text((STAT_CENTRES[1], centre_y), str(performance[0]), font=value_font,
                  fill=PS_GRADE_COLOURS.get(performance[1], TEXT), anchor="mm")
    else:
        draw.text((STAT_CENTRES[1], centre_y), "—", font=value_font, fill=DIM, anchor="mm")
    draw.text((STAT_CENTRES[2], centre_y), f"{kd:.2f}", font=value_font, fill=kd_colour, anchor="mm")
    draw.text((STAT_CENTRES[3], centre_y), f"{item['hs']}%", font=value_font, fill=TEXT, anchor="mm")
    _draw_split(draw, STAT_CENTRES[4], centre_y, [str(item["fb"]), str(item["fd"])], " / ", value_font, slash_font)
    return draw


def _draw_split(draw, centre, y, values, separator, value_font, separator_font):
    """Values joined by a dim separator, centred on ``centre``."""
    pieces = []
    for index, value in enumerate(values):
        if index:
            pieces.append((separator, separator_font, DIM))
        pieces.append((value, value_font, TEXT))
    total = sum(draw.textlength(text, font=piece_font) for text, piece_font, _ in pieces)
    x = centre - total / 2
    for text, piece_font, colour in pieces:
        draw.text((x, y), text, font=piece_font, fill=colour, anchor="lm")
        x += draw.textlength(text, font=piece_font)

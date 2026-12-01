"""Match recaps written without AI, from the same facts the AI writer is given."""

from services.matchfeed_context import recap_callbacks
from services.recap_facts import recap_facts
from utils.recap_tones import normalize_tone


def _featured_rounds(highlights, *, spread_players=False):
    def priority(item):
        kills = max((play["kills"] for play in item.get("multikills", [])), default=0)
        opening = item.get("first_blood") or item.get("first_death") or {}
        return (-kills, "first_blood" not in item, opening.get("seconds", float("inf")), item["round"])

    ranked = sorted(highlights, key=priority)
    if spread_players and len(ranked) > 2:
        def featured_player(item):
            if item.get("multikills"):
                return max(item["multikills"], key=lambda play: play["kills"])["player"]
            opening = item.get("first_blood") or item.get("first_death") or {}
            return opening.get("player") or opening.get("killer")

        lead = featured_player(ranked[0])
        if lead:
            teammate_highlight = next((item for item in ranked[1:] if featured_player(item)
                                       and featured_player(item) != lead), ranked[1])
            return [ranked[0], teammate_highlight]
    return ranked[:2]


def _play_weapon(play):
    weapons = play.get("weapon_kills", {})
    return next((name for name, count in weapons.items() if count == play["kills"]), None)


def _match_result(facts):
    map_name = facts.get("map")
    location = f" on {map_name}" if map_name else ""
    rounds = facts.get("rounds") or {}
    won, lost = rounds.get("won"), rounds.get("lost")
    if type(won) is not int or type(lost) is not int or min(won, lost) < 0 or not (won + lost):
        return f"The team played{location}." if location else "Match details are limited."

    score = f"{won}–{lost}"
    outcome = "won" if won > lost else "lost" if won < lost else "drew"
    halves = facts.get("half_results")
    if halves:
        first, second = halves["first_half"], halves["second_half"]
        margin = first[0] - first[1]
        half_score = f"{first[0]}–{first[1]}"
        if first[0] < first[1] and won > lost:
            return f"The team came back from {half_score} at halftime to win {score}{location}."
        if margin > 0 and won < lost:
            return f"The team led {half_score} at halftime but lost {score}{location}."
        if second[0] == 0 and second[1] >= 3 and won < lost:
            return f"The team lost {score}{location} without winning a round after halftime."
        if second[1] == 0 and second[0] >= 3 and margin > 0 and won > lost:
            return f"The team led {half_score} at halftime and won {score}{location}."
    return f"The team {outcome} {score}{location}."


def _describe_multikill(item, play, winning_round):
    name, kills = play["player"], play["kills"]
    label = "ace" if play.get("ace") else f"{kills}K"
    article = "an" if label == "ace" else "a"
    round_number = item["round"]
    when = "in the final round" if round_number == winning_round else f"in round {round_number}"
    weapon = _play_weapon(play)
    gear = f" with the {weapon}" if weapon else ""
    outcome = ", but the team lost the round" if item.get("team_won_round") is False else ""
    return label, f"{name} dropped {article} {label} {when}{gear}{outcome}."


def _match_story(facts, recap_context, squad_context, tone):
    """Choose the factual sentences that can appear on the card."""
    map_name = facts["map"] or "Match"
    headline = f"{map_name} recap"
    result = _match_result(facts)
    opening = ""
    details = {}
    winning_round = facts.get("match_winning_round")
    plays = [
        (item, play) for item in facts["round_highlights"] for play in item.get("multikills", [])
        if play["player"] != "Unknown"
    ]
    plays.sort(key=lambda row: (
        row[1].get("ace", False), row[1]["kills"], row[0]["round"] == winning_round,
        row[0].get("team_won_round") is True, -row[0]["round"],
    ), reverse=True)

    if plays:
        item, play = plays[0]
        label, opening = _describe_multikill(item, play, winning_round)
        name = play["player"]
        score = facts.get("rounds") or {}
        lost_match = (type(score.get("won")) is int and type(score.get("lost")) is int
                      and score["won"] < score["lost"])
        if item["round"] == winning_round:
            headline = f"{name}'s {label} shuts the door"
        elif lost_match and play["kills"] >= 4 and normalize_tone(tone) in ("harsh", "no_filter"):
            headline = f"{name}'s {label} wasn't enough"
        else:
            headline = f"{name} lands a {label}" if label != "ace" else f"{name} lands an ace"
        lead = next((p for p in facts["teammates"] if p["name"] == name), {})
        kd = lead.get("match_kd")
        if play["kills"] >= 4 and kd is not None and kd < 1:
            details["performance"] = f"{name} still finished the match at {kd:.2f} K/D."
        second = next(((row, other) for row, other in plays[1:]
                       if other["player"] != name or other.get("ace")), None)
        if second:
            details["another_play"] = _describe_multikill(*second, winning_round)[1]
    else:
        standout = max(facts["teammates"], key=lambda p: p.get("acs", 0), default={})
        if standout.get("name") and standout.get("acs", 0) >= 300:
            details["performance"] = f"{standout['name']} finished on {standout['acs']} ACS."

    for item in facts.get("special_round_wins", []):
        if item["round"] == winning_round and not opening:
            kind = item["team_win_type"]
            details["final_round"] = f"The team closed out the match with a {kind} round."
            break

    squad_history = (squad_context or {}).get("history")
    if squad_history:
        details["squad_history"] = squad_history
    for index, callback in enumerate(recap_callbacks(recap_context, facts), start=1):
        details[f"recent_history_{index}"] = callback
    return headline, opening, result, details


def local_matchfeed_recap(detail, teammates, representative, *, recap_context=None, squad_context=None, tone="no_filter"):
    facts = recap_facts(detail, teammates, representative, registered_only=True)
    headline, opening, result, details = _match_story(facts, recap_context, squad_context, tone)
    extra = details.get("squad_history") or next(iter(details.values()), "")
    return {"headline": headline, "recap": " ".join(filter(None, (opening, result, extra)))}

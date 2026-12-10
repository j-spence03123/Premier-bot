import re

import pytest

from services.ai_recap import RECAP_EXAMPLES
from services.recap_facts import recap_facts
from services.recap_story import build_facts_packet, numbers_in, pick_story_angles, player_round_stats, validate_recap

PLAYER = {"puuid": "p1", "name": "Player", "team_id": "Red", "agent": {"name": "Jett"},
          "stats": {"kills": 18, "deaths": 16, "assists": 2, "score": 205 * 18}}
PLAYER2 = {"puuid": "p2", "name": "Player2", "team_id": "Red", "agent": {"name": "Sage"},
       "stats": {"kills": 7, "deaths": 17, "assists": 5, "score": 115 * 18}}
RANDOS = [{"puuid": f"r{i}", "name": f"Rando{i}", "team_id": "Red"} for i in range(3)]
ENEMIES = [{"puuid": f"e{i}", "name": f"Enemy{i}", "team_id": "Blue"} for i in range(5)]


def _kill(round_index, ms, killer, victim, weapon="Vandal"):
    return {"round": round_index, "time_in_round_in_ms": ms, "killer": {"puuid": killer["puuid"]},
            "victim": {"puuid": victim["puuid"]}, "weapon": {"name": weapon, "type": "Weapon"}}


def haven_collapse():
    """5-13 on Haven: Player aces round 1, loses a 1v5 in round 2, Player2 3Ks round 12, 0-6 second half."""
    winners = ["Red"] * 5 + ["Blue"] * 7 + ["Blue"] * 6
    winners[1], winners[5] = "Blue", "Red"  # round 2 is the lost clutch; keep the first half at 5-7
    kills = [_kill(0, 1000 * (i + 1), PLAYER, enemy, "Sheriff") for i, enemy in enumerate(ENEMIES)]
    kills += [_kill(1, 1000 * (i + 1), ENEMIES[0], victim) for i, victim in enumerate([*RANDOS, PLAYER2])]
    kills += [_kill(1, 6000, PLAYER, ENEMIES[0]), _kill(1, 7000, ENEMIES[1], PLAYER)]
    kills += [_kill(11, 1000 * (i + 1), PLAYER2, enemy, "Odin") for i, enemy in enumerate(ENEMIES[:3])]
    return {
        "players": [PLAYER, PLAYER2, *RANDOS, *ENEMIES],
        "metadata": {"map": {"name": "Haven"}},
        "teams": [{"team_id": "Red", "won": False, "rounds": {"won": 5, "lost": 13}}, {"team_id": "Blue"}],
        "rounds": [{"id": index, "winning_team": winner} for index, winner in enumerate(winners)],
        "kills": kills,
    }


def packet_for(detail, recap_context=None, squad_context=None):
    squad = [PLAYER, PLAYER2]
    facts = recap_facts(detail, squad, PLAYER, registered_only=True)
    return build_facts_packet(detail, squad, PLAYER, facts, recap_context, squad_context)


def test_round_stats_count_first_bloods_weapons_and_clutches():
    stats = player_round_stats(haven_collapse(), [PLAYER, PLAYER2])
    assert stats["p1"]["first_bloods"] == 1
    assert stats["p1"]["weapons"]["Sheriff"] == 5
    assert stats["p1"]["clutches"] == [0, 1]
    assert stats["p2"]["clutches"] == [0, 0]
    assert stats["p1"]["duels"] == stats["p2"]["duels"] == [0, 0]
    assert stats["p2"]["round_kills"][12] == 3


def _duel_rounds(detail, results):
    """Add one round per result where Player is left in a 1v1 with Enemy0 after the rest trade off."""
    for result in results:
        index = len(detail["rounds"])
        detail["rounds"].append({"id": index, "winning_team": result})
        detail["kills"] += [_kill(index, 1000 + i, PLAYER, enemy) for i, enemy in enumerate(ENEMIES[1:])]
        detail["kills"] += [_kill(index, 2000 + i, ENEMIES[0], mate) for i, mate in enumerate([*RANDOS, PLAYER2])]
    return detail


def test_1v1s_are_counted_apart_from_clutches():
    stats = player_round_stats(_duel_rounds(haven_collapse(), ["Red", "Red", "Blue"]), [PLAYER, PLAYER2])
    assert stats["p1"]["clutches"] == [0, 1]
    assert stats["p1"]["duels"] == [2, 3]


def test_1v1s_get_their_own_packet_entry_and_angle():
    packet, players = packet_for(_duel_rounds(haven_collapse(), ["Red", "Red", "Red", "Blue"]))
    line = next(row for row in packet.splitlines() if row.startswith("- Player (Jett):"))
    assert "1v1s 3/4" in line and "clutches" not in line
    assert players["Player"]["duels"] == (3, 4)
    assert "Player won 3/4 1v1s" in pick_story_angles({}, players, limit=10)


def test_facts_packet_precomputes_every_number():
    packet, players = packet_for(haven_collapse(), squad_context={"games_together": 62})
    lines = packet.splitlines()
    assert lines[0] == "RESULT: Defeat 5-13 on Haven"
    assert lines[1] == ("STORY_ANGLE: Player aced round 1 with the Sheriff, "
                        "then went 0.81 KD for the rest of the match")
    assert lines[2] == "SECOND_ANGLE: the team won 0 rounds in the second half (0-6)"
    assert "HALVES: first half 5-7, second half 0-6" in lines
    Player = next(line for line in lines if line.startswith("- Player (Jett):"))
    assert "18/16/2 (1.12 KD)" in Player and "205 ACS" in Player and "clutches" not in Player
    assert "after round 1: 13/16 (0.81 KD)" in Player and "best weapon Sheriff (6 kills)" not in Player
    Player2 = next(line for line in lines if line.startswith("- Player2 (Sage):"))
    assert "7/17/5 (0.41 KD)" in Player2 and "115 ACS" in Player2 and "best weapon Odin (3 kills)" in Player2
    assert "- Player ace in round 1 (Sheriff)" in lines and "- Player2 3K in round 12 (Odin)" in lines
    assert "TOGETHER: 62 games" in lines and "SQUAD_AVG_ACS" not in packet
    assert "Rando0" not in packet and "Enemy0" not in packet
    assert players["Player"]["after_big_round"]["kd"] == "0.81"


def test_rank_up_then_loss_outranks_every_other_angle():
    context = [{"player": "Player2", "rank_changes": [
        {"when": "yesterday", "direction": "up", "from_rank": "Platinum 3", "to_rank": "Diamond 1"}]}]
    packet, _ = packet_for(haven_collapse(), recap_context=context)
    assert "STORY_ANGLE: Player2 ranked up to Diamond 1 yesterday, then went 7/17/5 (0.41 KD) in this loss" in packet
    assert "SECOND_ANGLE: Player aced round 1" in packet
    assert "RANK: Player2 ranked up from Platinum 3 to Diamond 1 yesterday" in packet


@pytest.mark.parametrize("halves,score,expected", [
    ({"first_half": [8, 4], "second_half": [2, 9]}, (10, 13), "the team led 8-4 at halftime and still lost 10-13"),
    ({"first_half": [4, 8], "second_half": [9, 3]}, (13, 11), "the team trailed 4-8 at halftime and came back"),
])
def test_half_split_angles(halves, score, expected):
    facts = {"rounds": {"won": score[0], "lost": score[1]}, "half_results": halves}
    assert pick_story_angles(facts, {})[0].startswith(expected)


@pytest.mark.parametrize("halves,expected", [
    (((16, 6), (4, 8)), "One went 16/6 in the first half, then 4/8 in the second"),
    (((3, 9), (13, 10)), "One went 3/9 in the first half, then turned it around with 13/10 in the second"),
])
def test_a_player_whose_halves_tell_opposite_stories_is_an_angle(halves, expected):
    facts = {"rounds": {"won": 13, "lost": 10}}
    players = {"One": {"acs": 240, "kd": "1.10", "halves": halves}}
    assert pick_story_angles(facts, players) == [expected]


def test_quiet_game_falls_back_to_the_top_players_halves():
    facts = {"rounds": {"won": 13, "lost": 9}}
    players = {"One": {"acs": 240, "kd": "1.10", "halves": ((8, 7), (9, 8))}, "Two": {"acs": 190, "kd": "0.95"}}
    assert pick_story_angles(facts, players) == [
        "One topped the squad in a 13-9 win, going 8/7 in the first half and 9/8 in the second"]


def test_quiet_game_falls_back_to_top_acs_angle():
    facts = {"rounds": {"won": 13, "lost": 9}}
    players = {"One": {"acs": 240, "kd": "1.10"}, "Two": {"acs": 190, "kd": "0.95"}}
    assert pick_story_angles(facts, players) == ["One led the squad with 240 ACS in a 13-9 win"]


def test_smurf_and_lore_angles_are_available():
    facts = {"rounds": {"won": 4, "lost": 13}}
    players = {"Alt": {"is_smurf": True, "poor_smurf_performance": True, "kd": "0.50", "deaths": 12,
                       "kda_text": "6/12/2 (0.50 KD)"}}
    lore = {"callback": {"label": "Clutch Allergy", "kind": "inside joke", "player": "Alt",
                         "match_evidence": "The team recorded a loss."}}
    angles = pick_story_angles(facts, players, squad_context=lore)
    assert angles == ["Alt was on a smurf account and still went 6/12/2 (0.50 KD)",
                      'squad lore "Clutch Allergy" applies: The team recorded a loss']


# The examples are copied far more closely than the rules, so they must follow every rule themselves.
@pytest.mark.parametrize("index", range(len(RECAP_EXAMPLES)))
def test_few_shot_examples_follow_the_rules(index):
    packet, answer = RECAP_EXAMPLES[index]
    names = {"Player", "Player2"}
    assert validate_recap(answer, packet, names=names, labels={"Clutch Allergy"})[1] == []
    text = f"{answer['headline']} {answer['body']}"
    assert "@" not in text
    assert not re.search(r"\b(he|him|his|she|her|hers)\b", text, re.IGNORECASE)
    assert "SQUAD_AVG_ACS" not in packet  # the bot never sends this line, so the examples shouldn't either
    assert not re.search(r"\bI\b|\bI'm\b", text)
    assert not re.search(r"\bled the (?:squad|lobby|server)\b", answer["body"])


def test_validator_rejects_first_person_recaps():
    packet = "RESULT: Victory 13-6 on Summit"
    body = ("Summit went about as well as anyone could ask, and the squad never looked worried at any point in "
            "the match. ") * 5
    assert validate_recap({"headline": "SUMMIT", "body": body}, packet)[1] == []
    rejected = {"headline": "SUMMIT", "body": "I am reluctantly impressed. " + body}
    assert validate_recap(rejected, packet)[1] == ["it was written in the first person; never use I, I'm or I'll"]


def test_a_player_name_starting_with_i_is_not_first_person():
    packet = "RESULT: Victory 13-7 on Summit\n- I Love Mangos (Clove): 30/17/9 (1.76 KD), 412 ACS"
    padding = " Nothing else here carries a figure at all, which is exactly the point of this padding." * 7
    names = {"I Love Mangos"}
    named = {"headline": "I LOVE MANGOS OWNS SUMMIT", "body": "I Love Mangos's 30/17/9 ended Summit 13-7." + padding}
    assert validate_recap(named, packet, names=names)[1] == []
    rejected = dict(named, body="I think I Love Mangos went 30/17/9." + padding)
    assert validate_recap(rejected, packet, names=names)[1] == [
        "it was written in the first person; never use I, I'm or I'll"]


def test_player_names_never_count_against_a_check():
    packet = "RESULT: Defeat 11-13 on Bind\n- kitty meow meow (Raze): 23/20/7\n- I Love Mangos (Clove): 21/23/6"
    names = {"kitty meow meow", "I Love Mangos"}
    sentence = " Nothing else here carries a figure at all, which is exactly the point of this padding."
    headline = "KITTY MEOW MEOW'S QUAD COULDN'T SAVE I LOVE MANGOS ON BIND, SADLY"  # 6 words without names
    recap = {"headline": headline, "body": "I Love Mangos and kitty meow meow lost Bind 11-13." + sentence * 12}
    assert validate_recap(recap, packet, names=names)[1] == []  # 196 words without the names, 202 with them

    too_long = dict(recap, headline=headline + " AND THAT IS THAT")
    assert validate_recap(too_long, packet, names=names)[1] == [
        "the headline had 10 words not counting player names; it must be 1-8"]
    long_body = dict(recap, body="Bind ended 11-13 for I Love Mangos." + sentence * 14)
    assert validate_recap(long_body, packet, names=names)[1] == [
        "the body had 228 words not counting player names; it must be 70-200 words"]


def test_packet_lists_adr_and_leaves_smurf_accounts_to_the_story_angle():
    detail = haven_collapse()
    detail["players"][0] = dict(PLAYER, is_smurf=True, stats=dict(PLAYER["stats"], damage={"dealt": 142 * 18}))
    squad = [detail["players"][0], PLAYER2]
    facts = recap_facts(detail, squad, PLAYER, registered_only=True)
    packet, _ = build_facts_packet(detail, squad, PLAYER, facts)
    line = next(line for line in packet.splitlines() if line.startswith("- Player (Jett):"))
    assert "142 ADR" in line and "smurf" not in packet


def test_numbers_include_spelled_out_values_from_three_up():
    assert numbers_in("Sixty-two games, three first bloods, two ranks below, one round") == {62.0, 3.0}
    assert numbers_in("Player2 went 7/18/7 and 0.39 KD", exempt={"Player2"}) == {7.0, 18.0, 0.39}


def test_validator_rejects_invented_numbers_and_strangers():
    packet = "RESULT: Defeat 5-13 on Haven\nPLAYERS:\n- Friend (Sage): 7/17/5 (0.41 KD), 115 ACS"
    padding = " Nothing else here carries a figure at all, which is exactly the point of this padding." * 7
    good = {"headline": "haven eats friend alive", "body": "@Friend went 7/17/5 in a 5-13 loss." + padding}
    recap, problems = validate_recap(good, packet, names={"Friend"})
    assert problems == []
    assert recap["headline"] == "HAVEN EATS FRIEND ALIVE" and recap["recap"].startswith("Friend went")

    invented = dict(good, body="Friend went 7/17/5 with 412 ADR and twenty kills." + padding)
    assert "numbers not in FACTS: 20, 412" in validate_recap(invented, packet, names={"Friend"})[1]
    formerly_banned = dict(good, body="Friend struggled to a 5-13 loss despite everything." + padding)
    assert validate_recap(formerly_banned, packet, names={"Friend"})[1] == []
    stranger = dict(good, body="Friend and Stranger lost 5-13." + padding)
    assert "mentioned players not in FEATURED or ALSO PLAYED" in validate_recap(stranger, packet, names={"Friend"},
                                                                 other_names={"Stranger"})[1]
    long_headline = dict(good, headline="ONE TWO THREE FOUR FIVE SIX SEVEN EIGHT NINE")
    assert any("headline" in p for p in validate_recap(long_headline, packet)[1])
    short = dict(good, body="Friend went 7/17/5.")
    assert any("words" in p for p in validate_recap(short, packet)[1])
    assert validate_recap("not json", packet)[0] is None


def test_validator_rejects_rank_changes_that_did_not_happen():
    packet = ("RESULT: Defeat 9-13 on Haven\n"
              "STORY_ANGLE: Friend ranked up to Diamond 1 earlier today, then went 13/16/6 (0.81 KD) in this loss\n"
              "RANK: Friend ranked up from Platinum 3 to Diamond 1 earlier today")
    padding = " Nothing else here carries a figure at all, which is exactly the point of this padding." * 7
    promoted = {"headline": "FRIEND GOT PROMOTED, THEN GOT COOKED", "body": "Friend ranked up, then lost 9-13." + padding}
    assert validate_recap(promoted, packet, names={"Friend"})[1] == []

    demoted = dict(promoted, headline="FRIEND GOT PROMOTED, THEN GOT DEMOTED ON HAVEN")
    assert validate_recap(demoted, packet, names={"Friend"})[1] == [
        "it said a player ranked down or was demoted, but FACTS has no such rank change"]
    deranked = dict(promoted, body="Friend lost a rank in a 9-13 loss." + padding)
    assert validate_recap(deranked, packet, names={"Friend"})[0] is None
    no_rank = "RESULT: Defeat 9-13 on Haven"
    assert validate_recap(promoted, no_rank, names={"Friend"})[1] == [
        "it said a player ranked up or was promoted, but FACTS has no such rank change"]


def test_body_allows_up_to_200_words():
    packet = "RESULT: Defeat 5-13 on Haven"
    def body(words):
        return " ".join(["Haven"] + ["word"] * (words - 1))
    assert validate_recap({"headline": "HAVEN", "body": body(200)}, packet)[1] == []
    problems = validate_recap({"headline": "HAVEN", "body": body(201)}, packet)[1]
    assert problems == ["the body had 201 words not counting player names; it must be 70-200 words"]


def _summit_squad():
    """The five-stack from the 13-11 Summit card that read like a scoreboard."""
    rows = [("Player", "Clove", 14, 17, 9, 162), ("Player2", "Yoru", 29, 16, 4, 315),
            ("Player3", "Harbor", 13, 18, 12, 160), ("Player4", "Jett", 20, 15, 6, 245),
            ("Player5", "Chamber", 18, 14, 7, 212)]
    return [{"puuid": f"s{i}", "name": name, "team_id": "Red", "agent": {"name": agent},
             "is_smurf": name == "Player4",
             "stats": {"kills": k, "deaths": d, "assists": a, "score": acs * 24}}
            for i, (name, agent, k, d, a, acs) in enumerate(rows)]


def test_five_stack_packet_features_only_the_story_players_and_drops_noise():
    squad = _summit_squad()
    winners = ["Red"] * 5 + ["Blue"] * 7 + ["Red"] * 8 + ["Blue"] * 4
    detail = {"players": squad, "metadata": {"map": {"name": "Summit"}},
              "teams": [{"team_id": "Red", "won": True, "rounds": {"won": 13, "lost": 11}}, {"team_id": "Blue"}],
              "rounds": [{"id": i, "winning_team": w} for i, w in enumerate(winners)], "kills": []}
    facts = recap_facts(detail, squad, squad[0], registered_only=True)
    packet, _ = build_facts_packet(detail, squad, squad[0], facts, squad_context={"games_together": 1})
    lines = packet.splitlines()
    assert lines[1].startswith("STORY_ANGLE: the team trailed 5-7 at halftime and came back to win 13-11")
    featured = [line for line in lines if line.startswith("- ")]
    assert [line.split(" (")[0] for line in featured] == ["- Player2", "- Player3"]
    assert "ALSO PLAYED: Player (Clove), Player4 (Jett), Player5 (Chamber)" in lines
    assert "TOGETHER" not in packet and "SQUAD_AVG_ACS" not in packet


def test_validator_rejects_a_player_by_player_rundown():
    names = {"One", "Two", "Three", "Four"}
    packet = "RESULT: Victory 13-11 on Summit"
    padding = " This padding has no figures and exists only to reach the minimum length for a body." * 6
    rundown = {"headline": "SUMMIT", "body": "One carried, Two helped, Three tried and Four existed." + padding}
    assert validate_recap(rundown, packet, names=names)[1] == [
        "named 4 players; tell one story about at most 3, not a player-by-player rundown"]
    story = dict(rundown, body="One carried while Two watched." + padding)
    assert validate_recap(story, packet, names=names)[1] == []


def _with_enemy(acs, kills, agent="Yoru", twin=False, our_acs=None):
    detail = haven_collapse()
    ours = dict(PLAYER, stats=dict(PLAYER["stats"], score=our_acs * 18)) if our_acs else PLAYER
    star = {"puuid": "e0", "name": "Enemy0", "team_id": "Blue", "agent": {"name": agent},
            "stats": {"kills": kills, "deaths": 12, "assists": 4, "score": acs * 18}}
    others = [dict(enemy, agent={"name": agent if twin and i == 1 else f"Agent{i}"},
                   stats={"kills": 10, "deaths": 15, "assists": 3, "score": 150 * 18})
              for i, enemy in enumerate(ENEMIES[1:], start=1)]
    detail["players"] = [ours, PLAYER2, *RANDOS, star, *others]
    return detail


def test_an_exceptional_enemy_is_named_by_agent_only():
    packet, _ = packet_for(_with_enemy(acs=333, kills=30))
    assert "TOP_ENEMY: the enemy Yoru went 30/12/4 (2.50 KD), 333 ACS" in packet.splitlines()
    assert "Enemy0" not in packet


@pytest.mark.parametrize("acs,kills,twin,our_acs", [
    (290, 30, False, None),  # good, not exceptional
    (333, 19, False, None),  # high ACS on few kills
    (333, 30, False, 340),   # someone on our team outscored them
    (333, 30, True, None),   # two enemy Yorus: "the enemy Yoru" would be ambiguous
])
def test_ordinary_enemies_stay_out_of_the_recap(acs, kills, twin, our_acs):
    packet, _ = packet_for(_with_enemy(acs=acs, kills=kills, twin=twin, our_acs=our_acs))
    assert "TOP_ENEMY" not in packet

from datetime import datetime, timedelta, timezone

from graphics.match_card import card_recap_text
from services.recap_store import RETENTION, pick_recaps, record_recap

NOW = datetime(2026, 12, 11, 12, 0, tzinfo=timezone.utc)


def test_recaps_are_kept_per_server_and_dropped_after_retention():
    store: dict = {}
    record_recap(store, "m1", NOW - timedelta(hours=1), "10", {"headline": "Close one", "body": "Text.", "ai": True},
                 "no_filter", NOW)
    record_recap(store, "m1", NOW - timedelta(hours=1), "20", {"headline": "Other server", "body": "More.", "ai": False},
                 "kind", NOW + timedelta(minutes=1))
    record_recap(store, "m2", NOW, "10", {"headline": "", "body": ""}, "kind", NOW)  # nothing to keep
    assert set(store) == {"m1"} and set(store["m1"]["posts"]) == {"10", "20"}
    assert store["m1"]["posts"]["20"]["tone"] == "kind" and store["m1"]["posts"]["10"]["ai"] is True

    # Only the website's own server's recaps are published, never another server's.
    assert pick_recaps(store, "10") == {"m1": {"headline": "Close one", "body": "Text.", "ai": True}}
    assert pick_recaps(store, "20")["m1"]["headline"] == "Other server"
    assert pick_recaps(store, "99") == {}
    assert pick_recaps({"bad": "entry", "m3": {"posts": {"1": {}}}}, "1") == {} and pick_recaps(None, "1") == {}

    record_recap(store, "m4", NOW + RETENTION, "10", {"headline": "Later", "body": "."}, "kind",
                 NOW + RETENTION + timedelta(hours=2))
    assert set(store) == {"m4"}


def test_card_recap_text_uses_the_servers_names_like_the_card():
    players = [{"name": "AshDemo", "tag": "EU", "puuid": "p1"}]
    text = card_recap_text({"headline": "AshDemo  carries", "recap": "AshDemo  went off.\nAgain."}, players,
                           {"ashdemo#eu": "Ash Gaming"})
    assert text == {"headline": "Ash Gaming carries", "body": "@Ash\u00a0Gaming went off. Again."}
    assert card_recap_text({"headline": "Plain", "recap": "No names."}, players, {}) == {
        "headline": "Plain", "body": "No names."}

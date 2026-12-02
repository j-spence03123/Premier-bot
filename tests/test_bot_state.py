from types import SimpleNamespace

import pytest

from services.bot_state import BotState


@pytest.mark.parametrize("name", ["accounts", "play_sessions", "matchfeeds", "rank_states", "queue_schedules", "agents"])
def test_state_round_trip(tmp_path, name):
    paths = SimpleNamespace(accounts_file=tmp_path / "accounts.json", play_sessions_file=tmp_path / "sessions.json",
                            matchfeeds_file=tmp_path / "feeds.json", rankstates_file=tmp_path / "ranks.json",
                            queue_schedule_file=tmp_path / "queue.json", agents_file=tmp_path / "agents.json")
    state = BotState(paths)
    load = getattr(state, f"load_{name}")
    save = getattr(state, f"save_{name}")
    assert load() == {}
    save({"guild": {"value": 1}})
    assert load() == {"guild": {"value": 1}}


def test_matchfeed_progress_keeps_newer_settings_and_ignores_a_moved_feed(tmp_path):
    state = BotState(SimpleNamespace(matchfeeds_file=tmp_path / "matchfeeds.json"))
    state.save_matchfeeds({"1": {"channel_id": 5, "started_at": "t", "tone": "kind", "seen": []}})
    snapshot = {"1": {"channel_id": 5, "started_at": "t", "tone": "harsh", "seen": ["m1"], "match_counts": {"n": 1}}}

    assert state.save_matchfeed_progress(snapshot, "1") is True
    assert state.load_matchfeeds()["1"] == {"channel_id": 5, "started_at": "t", "tone": "kind", "seen": ["m1"],
                                            "match_counts": {"n": 1}}
    snapshot["1"]["channel_id"] = 6
    assert state.save_matchfeed_progress(snapshot, "1") is False
    assert state.save_matchfeed_progress(snapshot, "2") is False


def test_queue_reminder_dates_are_saved_unless_an_admin_changed_the_schedule(tmp_path):
    state = BotState(SimpleNamespace(queue_schedule_file=tmp_path / "queue.json"))
    original = {"1": {"time": "20:00"}, "2": {"time": "19:00"}, "3": {"time": "18:00"}}
    state.save_queue_schedules({"1": {"time": "20:00"}, "2": {"time": "21:00"}})  # 2 edited, 3 removed meanwhile
    updated = {key: {**value, "last_reminder_date": "2026-11-20"} for key, value in original.items()}

    state.save_queue_reminder_dates(updated, original)

    assert state.load_queue_schedules() == {"1": {"time": "20:00", "last_reminder_date": "2026-11-20"},
                                            "2": {"time": "21:00"}}


def test_play_session_progress_is_not_saved_onto_a_restarted_session(tmp_path):
    state = BotState(SimpleNamespace(play_sessions_file=tmp_path / "sessions.json"))
    polled = {"a": {"owner_id": 1, "started_at": "t1", "players": [1]},
              "b": {"owner_id": 2, "started_at": "t1", "players": [2]}}
    identities = {key: state.play_session_identity(session) for key, session in polled.items()}
    state.save_play_sessions({"a": {**polled["a"], "note": "kept"}, "b": {**polled["b"], "started_at": "t2"}})
    polled["a"]["seen"] = ["m1"]
    polled["b"]["seen"] = ["m2"]

    state.save_play_session_progress(polled, identities)

    saved = state.load_play_sessions()
    assert saved["a"]["seen"] == ["m1"] and saved["a"]["note"] == "kept"
    assert "seen" not in saved["b"] and saved["b"]["started_at"] == "t2"

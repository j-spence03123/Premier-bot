from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from utils.queue_schedule import next_queue_start

LONDON = {"timezone": "Europe/London", "time": "20:00", "days": [0, 2]}  # Monday and Wednesday


def utc(*args):
    return datetime(*args, tzinfo=timezone.utc)


def test_later_today_when_the_queue_time_has_not_passed():
    start = next_queue_start(LONDON, utc(2026, 11, 30, 12))  # Monday noon
    assert start == datetime(2026, 11, 30, 20, tzinfo=ZoneInfo("Europe/London"))


def test_the_next_queue_day_once_today_has_started():
    assert next_queue_start(LONDON, utc(2026, 11, 30, 20)).day == 2  # exactly at the start: Wednesday next
    assert next_queue_start(LONDON, utc(2026, 12, 3, 9)).day == 7  # Thursday: the following Monday


def test_a_single_weekly_day_wraps_to_the_same_weekday_next_week():
    config = {**LONDON, "days": [0]}
    assert next_queue_start(config, utc(2026, 11, 30, 21)).date().isoformat() == "2026-12-07"


def test_no_days_means_no_queue():
    assert next_queue_start({**LONDON, "days": []}, utc(2026, 11, 30, 12)) is None


def test_local_time_follows_daylight_saving():
    summer = next_queue_start(LONDON, utc(2026, 7, 6, 12))  # BST, UTC+1
    winter = next_queue_start(LONDON, utc(2026, 11, 30, 12))  # GMT
    assert summer.astimezone(timezone.utc).hour == 19 and winter.astimezone(timezone.utc).hour == 20


def test_the_day_is_judged_in_the_schedule_time_zone():
    # 23:30 UTC on Sunday is already Monday 08:30 in Tokyo.
    tokyo = {"timezone": "Asia/Tokyo", "time": "21:00", "days": [0]}
    start = next_queue_start(tokyo, utc(2026, 11, 29, 23, 30))
    assert start.date().isoformat() == "2026-11-30" and start.hour == 21

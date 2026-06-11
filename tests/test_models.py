"""Tests for Alarm domain logic.

All tests are pure: no I/O, no threading, no patching.  should_fire() accepts
an explicit datetime, so we just inject the moment we want to test.
"""

from __future__ import annotations

from datetime import datetime, timedelta

import pytest

from alarm_clock.models import Alarm, Repeat, _parse_duration


def make(time_str: str, repeat: Repeat = Repeat.DAILY, enabled: bool = True) -> Alarm:
    alarm = Alarm.create(time_str, repeat=repeat)
    alarm.enabled = enabled
    return alarm


# ---------------------------------------------------------------------------
# should_fire
# ---------------------------------------------------------------------------


class TestShouldFire:
    def test_fires_at_exact_time(self):
        assert make("07:30").should_fire(datetime(2024, 6, 3, 7, 30)) is True

    def test_does_not_fire_wrong_minute(self):
        assert make("07:30").should_fire(datetime(2024, 6, 3, 7, 31)) is False

    def test_does_not_fire_wrong_hour(self):
        assert make("07:30").should_fire(datetime(2024, 6, 3, 8, 30)) is False

    def test_does_not_fire_when_disabled(self):
        assert make("07:30", enabled=False).should_fire(datetime(2024, 6, 3, 7, 30)) is False

    def test_weekdays_fires_on_monday(self):
        assert make("07:30", Repeat.WEEKDAYS).should_fire(datetime(2024, 6, 3, 7, 30)) is True

    def test_weekdays_fires_on_friday(self):
        assert make("07:30", Repeat.WEEKDAYS).should_fire(datetime(2024, 6, 7, 7, 30)) is True

    def test_weekdays_skips_saturday(self):
        assert make("07:30", Repeat.WEEKDAYS).should_fire(datetime(2024, 6, 8, 7, 30)) is False

    def test_weekdays_skips_sunday(self):
        assert make("07:30", Repeat.WEEKDAYS).should_fire(datetime(2024, 6, 9, 7, 30)) is False

    def test_weekends_fires_on_saturday(self):
        assert make("07:30", Repeat.WEEKENDS).should_fire(datetime(2024, 6, 8, 7, 30)) is True

    def test_weekends_fires_on_sunday(self):
        assert make("07:30", Repeat.WEEKENDS).should_fire(datetime(2024, 6, 9, 7, 30)) is True

    def test_weekends_skips_monday(self):
        assert make("07:30", Repeat.WEEKENDS).should_fire(datetime(2024, 6, 3, 7, 30)) is False

    def test_does_not_double_fire_same_minute(self):
        alarm = make("07:30")
        now = datetime(2024, 6, 3, 7, 30)
        alarm.mark_fired(now)
        assert alarm.should_fire(now) is False

    def test_fires_again_next_day(self):
        alarm = make("07:30")
        alarm.mark_fired(datetime(2024, 6, 3, 7, 30))
        assert alarm.should_fire(datetime(2024, 6, 4, 7, 30)) is True

    def test_once_disables_after_firing(self):
        alarm = make("07:30", Repeat.ONCE)
        alarm.mark_fired(datetime(2024, 6, 3, 7, 30))
        assert alarm.enabled is False
        assert alarm.should_fire(datetime(2024, 6, 4, 7, 30)) is False

    def test_daily_stays_enabled_after_firing(self):
        alarm = make("07:30", Repeat.DAILY)
        alarm.mark_fired(datetime(2024, 6, 3, 7, 30))
        assert alarm.enabled is True


# ---------------------------------------------------------------------------
# Input validation (via public factory, not private helper)
# ---------------------------------------------------------------------------


class TestCreateValidation:
    def test_accepts_midnight(self):
        Alarm.create("00:00")  # must not raise

    def test_accepts_last_minute_of_day(self):
        Alarm.create("23:59")

    def test_accepts_noon(self):
        Alarm.create("12:00")

    def test_rejects_seconds_field(self):
        with pytest.raises(ValueError, match="HH:MM"):
            Alarm.create("7:30:00")

    def test_rejects_hour_out_of_range(self):
        with pytest.raises(ValueError):
            Alarm.create("25:00")

    def test_rejects_minute_out_of_range(self):
        with pytest.raises(ValueError):
            Alarm.create("07:60")

    def test_rejects_non_numeric(self):
        with pytest.raises(ValueError):
            Alarm.create("ab:cd")

    def test_normalises_single_digit_hour(self):
        alarm = Alarm.create("7:05")
        assert alarm.time == "07:05"


# ---------------------------------------------------------------------------
# minutes_until
# ---------------------------------------------------------------------------


class TestMinutesUntil:
    def test_returns_none_when_disabled(self):
        alarm = make("07:30", enabled=False)
        assert alarm.minutes_until(datetime(2024, 6, 3, 7, 0)) is None

    def test_30_minutes_ahead(self):
        alarm = make("08:00")
        assert alarm.minutes_until(datetime(2024, 6, 3, 7, 30)) == 30

    def test_1_minute_ahead(self):
        alarm = make("07:31")
        assert alarm.minutes_until(datetime(2024, 6, 3, 7, 30)) == 1

    def test_wraps_midnight(self):
        alarm = make("01:00")
        assert alarm.minutes_until(datetime(2024, 6, 3, 23, 0)) == 2 * 60

    def test_same_minute_wraps_to_24h(self):
        alarm = make("07:30")
        # diff is 0 → wraps to next day
        assert alarm.minutes_until(datetime(2024, 6, 3, 7, 30)) == 24 * 60


# ---------------------------------------------------------------------------
# display_time
# ---------------------------------------------------------------------------


class TestDisplayTime:
    def test_morning(self):
        assert Alarm.create("07:30").display_time == "07:30 AM"

    def test_noon(self):
        assert Alarm.create("12:00").display_time == "12:00 PM"

    def test_midnight_is_12_am(self):
        assert Alarm.create("00:00").display_time == "12:00 AM"

    def test_afternoon(self):
        assert Alarm.create("15:45").display_time == "03:45 PM"


# ---------------------------------------------------------------------------
# Serialisation round-trip
# ---------------------------------------------------------------------------


class TestSerialisation:
    def test_to_dict_and_back(self):
        original = Alarm.create("07:30", label="Morning", repeat=Repeat.WEEKDAYS)
        restored = Alarm.from_dict(original.to_dict())
        assert restored.id == original.id
        assert restored.time == original.time
        assert restored.label == original.label
        assert restored.repeat == Repeat.WEEKDAYS
        assert restored.enabled is True

    def test_repeat_serialises_as_string(self):
        d = Alarm.create("07:30", repeat=Repeat.WEEKENDS).to_dict()
        assert d["repeat"] == "weekends"

    def test_last_fired_at_roundtrips(self):
        alarm = Alarm.create("07:30")
        alarm.mark_fired(datetime(2024, 6, 3, 7, 30))
        restored = Alarm.from_dict(alarm.to_dict())
        assert restored.last_fired_at == alarm.last_fired_at


# ---------------------------------------------------------------------------
# _parse_duration
# ---------------------------------------------------------------------------


class TestParseDuration:
    def test_minutes_only(self):
        assert _parse_duration("30m") == timedelta(minutes=30)

    def test_hours_only(self):
        assert _parse_duration("2h") == timedelta(hours=2)

    def test_hours_and_minutes(self):
        assert _parse_duration("1h30m") == timedelta(hours=1, minutes=30)

    def test_seconds_only(self):
        assert _parse_duration("90s") == timedelta(seconds=90)

    def test_full_hms(self):
        assert _parse_duration("1h30m45s") == timedelta(hours=1, minutes=30, seconds=45)

    def test_leading_plus_ignored(self):
        assert _parse_duration("+25m") == timedelta(minutes=25)

    def test_leading_plus_with_hours(self):
        assert _parse_duration("+1h") == timedelta(hours=1)

    def test_invalid_format_raises(self):
        with pytest.raises(ValueError, match="Invalid duration"):
            _parse_duration("abc")

    def test_empty_string_raises(self):
        with pytest.raises(ValueError):
            _parse_duration("")

    def test_zero_duration_raises(self):
        with pytest.raises(ValueError, match="positive"):
            _parse_duration("0m")

    def test_just_plus_raises(self):
        with pytest.raises(ValueError):
            _parse_duration("+")

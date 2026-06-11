"""Tests for Scheduler.

Uses freezegun to freeze datetime.now() so tests are deterministic regardless
of when they run.  time.monotonic() is NOT frozen (freezegun intentionally
leaves it alone), so the thread's real-time sleep and the test's deadline poll
still work correctly.
"""

from __future__ import annotations

import time

from freezegun import freeze_time

from alarm_clock.models import Alarm, Repeat
from alarm_clock.scheduler import Scheduler
from alarm_clock.store import AlarmStore

# `store` fixture is provided by conftest.py

_TIMEOUT = 5.0  # seconds to wait for an alarm to fire before failing
_POLL = 0.05  # poll interval for test assertions


def _wait_for_alarm(scheduler: Scheduler, timeout: float = _TIMEOUT) -> Alarm | None:
    """Poll scheduler.poll() until an alarm appears or timeout expires."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        fired = scheduler.poll()
        if fired:
            return fired
        time.sleep(_POLL)
    return None


class TestSchedulerFiring:
    @freeze_time("2024-06-03 07:30:00")
    def test_fires_alarm_whose_time_matches_now(self, store: AlarmStore):
        alarm = Alarm.create("07:30")
        store.save(alarm)

        scheduler = Scheduler(store)
        scheduler.start()
        try:
            fired = _wait_for_alarm(scheduler)
        finally:
            scheduler.stop()

        assert fired is not None
        assert fired.id == alarm.id

    @freeze_time("2024-06-03 07:30:00")
    def test_does_not_fire_alarm_set_for_future(self, store: AlarmStore):
        alarm = Alarm.create("09:00")  # 90 minutes from frozen "now"
        store.save(alarm)

        scheduler = Scheduler(store)
        scheduler.start()
        try:
            time.sleep(1.5)
            fired = scheduler.poll()
        finally:
            scheduler.stop()

        assert fired is None

    @freeze_time("2024-06-03 07:30:00")
    def test_does_not_fire_disabled_alarm(self, store: AlarmStore):
        alarm = Alarm.create("07:30")
        alarm.enabled = False
        store.save(alarm)

        scheduler = Scheduler(store)
        scheduler.start()
        try:
            time.sleep(1.5)
            fired = scheduler.poll()
        finally:
            scheduler.stop()

        assert fired is None

    @freeze_time("2024-06-03 07:30:00")
    def test_once_alarm_disabled_after_firing(self, store: AlarmStore):
        alarm = Alarm.create("07:30", repeat=Repeat.ONCE)
        store.save(alarm)

        scheduler = Scheduler(store)
        scheduler.start()
        try:
            _wait_for_alarm(scheduler)
        finally:
            scheduler.stop()

        assert store.get(alarm.id).enabled is False  # type: ignore[union-attr]

    @freeze_time("2024-06-03 07:30:00")
    def test_last_fired_at_persisted(self, store: AlarmStore):
        alarm = Alarm.create("07:30")
        store.save(alarm)

        scheduler = Scheduler(store)
        scheduler.start()
        try:
            _wait_for_alarm(scheduler)
        finally:
            scheduler.stop()

        refreshed = store.get(alarm.id)
        assert refreshed is not None
        assert refreshed.last_fired_at is not None

    @freeze_time("2024-06-08 07:30:00")  # Saturday
    def test_weekdays_alarm_skips_saturday(self, store: AlarmStore):
        alarm = Alarm.create("07:30", repeat=Repeat.WEEKDAYS)
        store.save(alarm)

        scheduler = Scheduler(store)
        scheduler.start()
        try:
            time.sleep(1.5)
            fired = scheduler.poll()
        finally:
            scheduler.stop()

        assert fired is None

    @freeze_time("2024-06-03 07:30:00")  # Monday
    def test_weekdays_alarm_fires_on_monday(self, store: AlarmStore):
        alarm = Alarm.create("07:30", repeat=Repeat.WEEKDAYS)
        store.save(alarm)

        scheduler = Scheduler(store)
        scheduler.start()
        try:
            fired = _wait_for_alarm(scheduler)
        finally:
            scheduler.stop()

        assert fired is not None

    @freeze_time("2024-06-03 07:30:00")
    def test_multiple_alarms_all_fire(self, store: AlarmStore):
        a1 = Alarm.create("07:30", label="first")
        a2 = Alarm.create("07:30", label="second")
        store.save(a1)
        store.save(a2)

        scheduler = Scheduler(store)
        scheduler.start()
        try:
            fired_ids = set()
            deadline = time.monotonic() + _TIMEOUT
            while time.monotonic() < deadline and len(fired_ids) < 2:
                f = scheduler.poll()
                if f:
                    fired_ids.add(f.id)
                time.sleep(_POLL)
        finally:
            scheduler.stop()

        assert fired_ids == {a1.id, a2.id}

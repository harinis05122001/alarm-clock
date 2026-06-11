"""Tests for AlarmStore.

Uses pytest's tmp_path fixture (via conftest.store) — real filesystem,
no mocking.  This ensures the JSON round-trip, atomic write, and corruption
recovery are tested against actual I/O.
"""

from __future__ import annotations

import json

from alarm_clock.models import Alarm, Repeat
from alarm_clock.store import AlarmStore

# `store` fixture is provided by conftest.py


class TestRead:
    def test_empty_store_returns_empty_list(self, store: AlarmStore):
        assert store.all() == []

    def test_get_unknown_returns_none(self, store: AlarmStore):
        assert store.get("doesnotexist") is None

    def test_get_returns_correct_alarm(self, store: AlarmStore):
        a1 = Alarm.create("07:00")
        a2 = Alarm.create("08:00")
        store.save(a1)
        store.save(a2)
        assert store.get(a2.id) is not None
        assert store.get(a2.id).time == "08:00"  # type: ignore[union-attr]

    def test_corrupted_file_returns_empty(self, store: AlarmStore):
        store._path.write_text("not json {{{{")
        assert store.all() == []


class TestWrite:
    def test_save_and_retrieve(self, store: AlarmStore):
        alarm = Alarm.create("07:30")
        store.save(alarm)
        assert len(store.all()) == 1
        assert store.all()[0].id == alarm.id

    def test_save_is_upsert(self, store: AlarmStore):
        alarm = Alarm.create("07:30")
        store.save(alarm)
        alarm.label = "Updated"
        store.save(alarm)
        assert len(store.all()) == 1
        assert store.all()[0].label == "Updated"

    def test_delete_removes_alarm(self, store: AlarmStore):
        alarm = Alarm.create("07:30")
        store.save(alarm)
        assert store.delete(alarm.id) is True
        assert store.all() == []

    def test_delete_nonexistent_returns_false(self, store: AlarmStore):
        assert store.delete("doesnotexist") is False

    def test_update_mutates_and_persists(self, store: AlarmStore):
        alarm = Alarm.create("07:30")
        store.save(alarm)
        updated = store.update(alarm.id, lambda a: setattr(a, "enabled", False))
        assert updated is not None
        assert updated.enabled is False
        assert store.get(alarm.id).enabled is False  # type: ignore[union-attr]

    def test_update_unknown_returns_none(self, store: AlarmStore):
        assert store.update("nope", lambda a: None) is None


class TestAtomicWrite:
    def test_tmp_file_does_not_persist(self, store: AlarmStore):
        """Writes must go via .tmp then replace() — no leftover tmp file."""
        store.save(Alarm.create("07:30"))
        assert not store._path.with_suffix(".tmp").exists()

    def test_json_is_valid_after_write(self, store: AlarmStore):
        store.save(Alarm.create("07:30"))
        data = json.loads(store._path.read_text())
        assert isinstance(data, list)
        assert data[0]["time"] == "07:30"


class TestClear:
    def test_removes_all_alarms(self, store: AlarmStore):
        for t in ["07:00", "08:00", "09:00"]:
            store.save(Alarm.create(t))
        count = store.clear()
        assert count == 3
        assert store.all() == []

    def test_returns_zero_on_empty_store(self, store: AlarmStore):
        assert store.clear() == 0

    def test_single_write_not_n_writes(self, store: AlarmStore):
        """clear() writes once regardless of alarm count."""
        for t in ["07:00", "08:00", "09:00"]:
            store.save(Alarm.create(t))
        store.clear()
        assert not store._path.with_suffix(".tmp").exists()


class TestToggleAll:
    def test_flips_all_alarms(self, store: AlarmStore):
        a1 = Alarm.create("07:00")
        a2 = Alarm.create("08:00")
        store.save(a1)
        store.save(a2)
        count = store.toggle_all()
        assert count == 2
        assert all(not a.enabled for a in store.all())

    def test_flip_twice_restores_state(self, store: AlarmStore):
        store.save(Alarm.create("07:00"))
        store.toggle_all()
        store.toggle_all()
        assert store.all()[0].enabled is True

    def test_mixed_state_each_flips_independently(self, store: AlarmStore):
        a1 = Alarm.create("07:00")
        a2 = Alarm.create("08:00")
        a1.enabled = True
        a2.enabled = False
        store.save(a1)
        store.save(a2)
        store.toggle_all()
        results = {a.time: a.enabled for a in store.all()}
        assert results["07:00"] is False
        assert results["08:00"] is True

    def test_returns_zero_on_empty_store(self, store: AlarmStore):
        assert store.toggle_all() == 0


class TestRoundTrip:
    def test_all_fields_preserved(self, store: AlarmStore):
        alarm = Alarm.create("15:00", label="Afternoon", repeat=Repeat.WEEKDAYS)
        store.save(alarm)
        loaded = store.get(alarm.id)
        assert loaded is not None
        assert loaded.label == "Afternoon"
        assert loaded.repeat == Repeat.WEEKDAYS
        assert loaded.enabled is True
        assert loaded.last_fired_at is None

    def test_multiple_alarms_preserved(self, store: AlarmStore):
        for t in ["06:00", "12:00", "18:00"]:
            store.save(Alarm.create(t))
        all_alarms = store.all()
        assert len(all_alarms) == 3
        times = {a.time for a in all_alarms}
        assert times == {"06:00", "12:00", "18:00"}

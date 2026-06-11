"""JSON-backed alarm store persisted at ~/.alarm_clock/alarms.json.

Write path uses tmp-then-replace for atomicity: a crash mid-write leaves the
previous file intact rather than producing a half-written JSON document.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path

from alarm_clock.models import Alarm

_DEFAULT_PATH = Path.home() / ".alarm_clock" / "alarms.json"


class AlarmStore:
    def __init__(self, path: Path | None = None) -> None:
        self._path = path or _DEFAULT_PATH
        self._path.parent.mkdir(parents=True, exist_ok=True)

    # ------------------------------------------------------------------
    # Read
    # ------------------------------------------------------------------

    def all(self) -> list[Alarm]:
        if not self._path.exists():
            return []
        try:
            data = json.loads(self._path.read_text())
            return [Alarm.from_dict(d) for d in data]
        except (json.JSONDecodeError, KeyError, TypeError):
            return []

    def get(self, alarm_id: str) -> Alarm | None:
        return next((a for a in self.all() if a.id == alarm_id), None)

    # ------------------------------------------------------------------
    # Write
    # ------------------------------------------------------------------

    def save(self, alarm: Alarm) -> None:
        alarms = self.all()
        idx = next((i for i, a in enumerate(alarms) if a.id == alarm.id), None)
        if idx is None:
            alarms.append(alarm)
        else:
            alarms[idx] = alarm
        self._write(alarms)

    def delete(self, alarm_id: str) -> bool:
        alarms = self.all()
        filtered = [a for a in alarms if a.id != alarm_id]
        if len(filtered) == len(alarms):
            return False
        self._write(filtered)
        return True

    def update(self, alarm_id: str, mutate: Callable[[Alarm], None]) -> Alarm | None:
        """Load alarm, apply mutate() in place, persist, return updated object."""
        alarm = self.get(alarm_id)
        if alarm is None:
            return None
        mutate(alarm)
        self.save(alarm)
        return alarm

    def clear(self) -> int:
        """Delete all alarms. Returns the number removed. Single write."""
        count = len(self.all())
        if count:
            self._write([])
        return count

    def toggle_all(self) -> int:
        """Flip enabled state on every alarm. Returns the number affected. Single write."""
        alarms = self.all()
        for alarm in alarms:
            alarm.enabled = not alarm.enabled
        if alarms:
            self._write(alarms)
        return len(alarms)

    # ------------------------------------------------------------------
    # Internal
    # ------------------------------------------------------------------

    def _write(self, alarms: list[Alarm]) -> None:
        tmp = self._path.with_suffix(".tmp")
        tmp.write_text(json.dumps([a.to_dict() for a in alarms], indent=2))
        tmp.replace(self._path)  # atomic rename on POSIX; safe on Windows Vista+

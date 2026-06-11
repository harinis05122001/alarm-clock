from __future__ import annotations

import re
import uuid
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta
from enum import Enum


class Repeat(str, Enum):
    """Repeat schedule for an alarm.

    Inherits str so values serialise directly to/from JSON without a converter.
    """

    ONCE = "once"
    DAILY = "daily"
    WEEKDAYS = "weekdays"
    WEEKENDS = "weekends"

    def display(self) -> str:
        return self.value.capitalize()


@dataclass
class Alarm:
    """Core domain object.  Intentionally free of I/O and side-effects so that
    should_fire() can be exercised with plain datetime values in unit tests.
    """

    id: str
    time: str  # "HH:MM" 24-hour; never changes after construction
    label: str
    enabled: bool
    repeat: Repeat
    created_at: str  # ISO-format naive local time
    last_fired_at: str | None = None  # guards against double-fire mid-minute

    # ------------------------------------------------------------------
    # Factory
    # ------------------------------------------------------------------

    @classmethod
    def create(
        cls,
        time_str: str,
        label: str = "",
        repeat: Repeat = Repeat.DAILY,
    ) -> Alarm:
        _validate_time(time_str)
        return cls(
            id=uuid.uuid4().hex[:8],
            time=_normalise_time(time_str),
            label=label,
            enabled=True,
            repeat=repeat,
            created_at=datetime.now().isoformat(),
        )

    # ------------------------------------------------------------------
    # Firing logic — pure, side-effect-free, trivially unit-testable
    # ------------------------------------------------------------------

    def should_fire(self, now: datetime) -> bool:
        """Return True iff this alarm should fire at *now*.

        Design note: accepts an explicit datetime so tests can inject any
        moment without patching the clock globally.
        """
        if not self.enabled:
            return False

        alarm_h, alarm_m = map(int, self.time.split(":"))
        if now.hour != alarm_h or now.minute != alarm_m:
            return False

        weekday = now.weekday()  # 0 = Mon … 6 = Sun
        if self.repeat == Repeat.WEEKDAYS and weekday >= 5:
            return False
        if self.repeat == Repeat.WEEKENDS and weekday < 5:
            return False

        # Idempotency guard: don't fire twice in the same minute
        # (handles process restart during the firing minute).
        if self.last_fired_at:
            last = datetime.fromisoformat(self.last_fired_at)
            if last.date() == now.date() and last.hour == now.hour and last.minute == now.minute:
                return False

        return True

    def mark_fired(self, at: datetime) -> None:
        self.last_fired_at = at.isoformat()
        if self.repeat == Repeat.ONCE:
            self.enabled = False

    # ------------------------------------------------------------------
    # Serialisation
    # ------------------------------------------------------------------

    def to_dict(self) -> dict:
        d = asdict(self)
        d["repeat"] = self.repeat.value
        return d

    @classmethod
    def from_dict(cls, d: dict) -> Alarm:
        d = d.copy()
        d["repeat"] = Repeat(d["repeat"])
        return cls(**d)

    # ------------------------------------------------------------------
    # Display helpers
    # ------------------------------------------------------------------

    @property
    def display_time(self) -> str:
        """Convert internal HH:MM to 12-hour format."""
        h, m = map(int, self.time.split(":"))
        suffix = "AM" if h < 12 else "PM"
        return f"{h % 12 or 12:02d}:{m:02d} {suffix}"

    def minutes_until(self, now: datetime) -> int | None:
        """Minutes until next firing (wraps midnight).

        Returns None if the alarm is disabled; callers should guard.
        """
        if not self.enabled:
            return None
        alarm_h, alarm_m = map(int, self.time.split(":"))
        diff = (alarm_h * 60 + alarm_m) - (now.hour * 60 + now.minute)
        return diff if diff > 0 else diff + 24 * 60


# ------------------------------------------------------------------
# Module-private helpers (validated boundary)
# ------------------------------------------------------------------


def _validate_time(t: str) -> None:
    parts = t.split(":")
    if len(parts) != 2:
        raise ValueError(f"Invalid time format '{t}'. Expected HH:MM (24-hour).")
    try:
        h, m = int(parts[0]), int(parts[1])
    except ValueError as exc:
        raise ValueError(f"Invalid time format '{t}'. Expected HH:MM (24-hour).") from exc
    if not (0 <= h <= 23 and 0 <= m <= 59):
        raise ValueError(f"Time out of range: '{t}'.")


def _normalise_time(t: str) -> str:
    h, m = map(int, t.split(":"))
    return f"{h:02d}:{m:02d}"


def _parse_duration(s: str) -> timedelta:
    """Parse a duration string into a timedelta.

    Formats accepted: 30m  1h30m  90s  2h  1h30m45s  (leading + ignored).
    Raises ValueError for unrecognised formats or zero/negative duration.
    """
    clean = s.lstrip("+").strip()
    m = re.fullmatch(r"(?:(\d+)h)?(?:(\d+)m)?(?:(\d+)s)?", clean)
    if not m or not any(m.groups()):
        raise ValueError(f"Invalid duration '{s}'. Use formats like 30m, 1h30m, 90s.")
    hours = int(m.group(1) or 0)
    minutes = int(m.group(2) or 0)
    seconds = int(m.group(3) or 0)
    total = hours * 3600 + minutes * 60 + seconds
    if total <= 0:
        raise ValueError(f"Duration must be positive, got '{s}'.")
    return timedelta(seconds=total)

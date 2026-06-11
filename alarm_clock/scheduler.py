"""Background thread that polls the store every second and queues firing alarms."""

from __future__ import annotations

import queue
import threading
import time
from datetime import datetime

from alarm_clock.models import Alarm
from alarm_clock.store import AlarmStore


class Scheduler:
    def __init__(self, store: AlarmStore) -> None:
        self._store = store
        self._queue: queue.Queue[Alarm] = queue.Queue()
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._loop, daemon=True, name="alarm-scheduler")

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._thread.join(timeout=2)

    # ------------------------------------------------------------------
    # Consumer API
    # ------------------------------------------------------------------

    def poll(self) -> Alarm | None:
        """Return a fired alarm if one is ready, else None. Non-blocking."""
        try:
            return self._queue.get_nowait()
        except queue.Empty:
            return None

    # ------------------------------------------------------------------
    # Background loop
    # ------------------------------------------------------------------

    def _loop(self) -> None:
        while not self._stop.is_set():
            now = datetime.now().replace(microsecond=0)
            for alarm in self._store.all():
                if alarm.should_fire(now):
                    alarm.mark_fired(now)
                    self._store.save(alarm)
                    self._queue.put(alarm)
            # Sleep until the next whole second to keep timing tight.
            sleep_s = 1.0 - (time.monotonic() % 1.0)
            self._stop.wait(sleep_s)

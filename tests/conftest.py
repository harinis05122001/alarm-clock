"""Shared pytest fixtures."""

from __future__ import annotations

from pathlib import Path

import pytest

from alarm_clock.store import AlarmStore


@pytest.fixture()
def store(tmp_path: Path) -> AlarmStore:
    """Isolated AlarmStore backed by a temp file. Safe to use in parallel."""
    return AlarmStore(path=tmp_path / "alarms.json")

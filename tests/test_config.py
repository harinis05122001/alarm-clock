"""Tests for ConfigStore — real filesystem via tmp_path, no mocking."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from alarm_clock.config import Config, ConfigStore


@pytest.fixture()
def cfg_store(tmp_path: Path) -> ConfigStore:
    return ConfigStore(path=tmp_path / "config.json")


class TestDefaults:
    def test_missing_file_returns_defaults(self, cfg_store: ConfigStore):
        cfg = cfg_store.load()
        assert cfg.snooze_minutes == 5

    def test_corrupted_file_returns_defaults(self, cfg_store: ConfigStore, tmp_path: Path):
        (tmp_path / "config.json").write_text("{{not json}}")
        cfg = cfg_store.load()
        assert cfg.snooze_minutes == 5

    def test_unknown_keys_ignored(self, cfg_store: ConfigStore, tmp_path: Path):
        (tmp_path / "config.json").write_text('{"snooze_minutes": 10, "future_key": 99}')
        cfg = cfg_store.load()
        assert cfg.snooze_minutes == 10


class TestSaveLoad:
    def test_roundtrip(self, cfg_store: ConfigStore):
        cfg = Config(snooze_minutes=15)
        cfg_store.save(cfg)
        loaded = cfg_store.load()
        assert loaded.snooze_minutes == 15

    def test_file_is_valid_json(self, cfg_store: ConfigStore, tmp_path: Path):
        cfg_store.save(Config(snooze_minutes=7))
        data = json.loads((tmp_path / "config.json").read_text())
        assert data["snooze_minutes"] == 7

    def test_atomic_write_no_tmp_leftover(self, cfg_store: ConfigStore, tmp_path: Path):
        cfg_store.save(Config())
        assert not (tmp_path / "config.tmp").exists()


class TestKnownKeys:
    def test_snooze_minutes_is_registered(self):
        keys = ConfigStore.known_keys()
        assert "snooze-minutes" in keys

    def test_field_name_maps_correctly(self):
        field_name, coerce, _ = ConfigStore.known_keys()["snooze-minutes"]
        assert field_name == "snooze_minutes"
        assert coerce is int

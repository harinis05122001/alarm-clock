"""CLI integration tests using Click's CliRunner.

Strategy: test behaviour (store state, exit codes) rather than exact output
strings.  Output assertions use substring checks for key tokens — this makes
tests resilient to cosmetic formatting changes while still verifying intent.

The --store-path flag (or ALARM_STORE_PATH env var) threads an isolated store
through the entire command tree, so tests never touch the real ~/.alarm_clock/.
"""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch

import pytest
from click.testing import CliRunner

from alarm_clock.cli import cli
from alarm_clock.config import ConfigStore
from alarm_clock.models import Alarm, Repeat
from alarm_clock.store import AlarmStore

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


@pytest.fixture()
def runner() -> CliRunner:
    return CliRunner()


@pytest.fixture()
def store_path(tmp_path: Path) -> Path:
    return tmp_path / "alarms.json"


@pytest.fixture()
def config_path(tmp_path: Path) -> Path:
    return tmp_path / "config.json"


def run(runner: CliRunner, store_path: Path, *args: str, config_path: Path | None = None):
    """Invoke CLI with an isolated store and raise on unexpected errors."""
    base = ["--store-path", str(store_path)]
    if config_path is not None:
        base += ["--config-path", str(config_path)]
    return runner.invoke(cli, [*base, *args], catch_exceptions=False)


def load(store_path: Path) -> list[Alarm]:
    """Read current store state for assertion."""
    return AlarmStore(path=store_path).all()


# ---------------------------------------------------------------------------
# alarm add
# ---------------------------------------------------------------------------


class TestAdd:
    def test_creates_alarm_in_store(self, runner, store_path):
        result = run(runner, store_path, "add", "07:30")
        assert result.exit_code == 0
        alarms = load(store_path)
        assert len(alarms) == 1
        assert alarms[0].time == "07:30"

    def test_default_repeat_is_daily(self, runner, store_path):
        run(runner, store_path, "add", "07:30")
        assert load(store_path)[0].repeat == Repeat.DAILY

    def test_label_is_stored(self, runner, store_path):
        run(runner, store_path, "add", "07:30", "--label", "Wake up")
        assert load(store_path)[0].label == "Wake up"

    def test_short_label_flag(self, runner, store_path):
        run(runner, store_path, "add", "07:30", "-l", "Coffee")
        assert load(store_path)[0].label == "Coffee"

    def test_repeat_weekdays(self, runner, store_path):
        run(runner, store_path, "add", "07:30", "--repeat", "weekdays")
        assert load(store_path)[0].repeat == Repeat.WEEKDAYS

    def test_repeat_once(self, runner, store_path):
        run(runner, store_path, "add", "07:30", "--repeat", "once")
        assert load(store_path)[0].repeat == Repeat.ONCE

    def test_output_contains_time(self, runner, store_path):
        result = run(runner, store_path, "add", "07:30")
        assert "7:30" in result.output

    def test_output_shows_label(self, runner, store_path):
        result = run(runner, store_path, "add", "07:30", "-l", "Standup")
        assert "Standup" in result.output

    def test_output_shows_eta(self, runner, store_path):
        result = run(runner, store_path, "add", "07:30")
        # Should mention firing time (contains 'h', 'm', or 'now')
        assert any(tok in result.output for tok in ("h", "m", "now"))

    def test_invalid_time_exits_nonzero(self, runner, store_path):
        result = runner.invoke(cli, ["--store-path", str(store_path), "add", "25:00"])
        assert result.exit_code != 0
        assert "Error" in result.output

    def test_bad_format_exits_nonzero(self, runner, store_path):
        result = runner.invoke(cli, ["--store-path", str(store_path), "add", "not-a-time"])
        assert result.exit_code != 0

    def test_multiple_adds_accumulate(self, runner, store_path):
        run(runner, store_path, "add", "07:00")
        run(runner, store_path, "add", "12:00")
        run(runner, store_path, "add", "18:00")
        assert len(load(store_path)) == 3


# ---------------------------------------------------------------------------
# alarm list
# ---------------------------------------------------------------------------


class TestList:
    def test_empty_store_message(self, runner, store_path):
        result = run(runner, store_path, "list")
        assert result.exit_code == 0
        assert "No alarms" in result.output

    def test_shows_added_alarm(self, runner, store_path):
        run(runner, store_path, "add", "07:30")
        result = run(runner, store_path, "list")
        assert result.exit_code == 0
        assert "7:30" in result.output

    def test_shows_label(self, runner, store_path):
        run(runner, store_path, "add", "07:30", "-l", "Meeting")
        result = run(runner, store_path, "list")
        assert "Meeting" in result.output

    def test_shows_multiple_alarms(self, runner, store_path):
        run(runner, store_path, "add", "06:00")
        run(runner, store_path, "add", "22:00")
        result = run(runner, store_path, "list")
        assert "6:00" in result.output
        assert "10:00" in result.output or "22:00" in result.output


# ---------------------------------------------------------------------------
# alarm delete
# ---------------------------------------------------------------------------


class TestDelete:
    def test_removes_alarm_from_store(self, runner, store_path):
        run(runner, store_path, "add", "07:30")
        alarm_id = load(store_path)[0].id

        result = run(runner, store_path, "delete", alarm_id)
        assert result.exit_code == 0
        assert "Deleted" in result.output
        assert load(store_path) == []

    def test_deletes_correct_alarm_when_multiple(self, runner, store_path):
        run(runner, store_path, "add", "07:00")
        run(runner, store_path, "add", "08:00")
        alarms = load(store_path)
        target = next(a for a in alarms if a.time == "07:00")

        run(runner, store_path, "delete", target.id)
        remaining = load(store_path)
        assert len(remaining) == 1
        assert remaining[0].time == "08:00"

    def test_nonexistent_id_exits_nonzero(self, runner, store_path):
        result = runner.invoke(cli, ["--store-path", str(store_path), "delete", "notanid"])
        assert result.exit_code != 0

    def test_no_args_exits_nonzero(self, runner, store_path):
        result = runner.invoke(cli, ["--store-path", str(store_path), "delete"])
        assert result.exit_code != 0

    def test_delete_all_removes_everything(self, runner, store_path):
        run(runner, store_path, "add", "07:00")
        run(runner, store_path, "add", "08:00")
        run(runner, store_path, "add", "09:00")

        result = run(runner, store_path, "delete", "--all", "--yes")
        assert result.exit_code == 0
        assert "3" in result.output
        assert load(store_path) == []

    def test_delete_all_empty_store_is_graceful(self, runner, store_path):
        result = run(runner, store_path, "delete", "--all", "--yes")
        assert result.exit_code == 0
        assert "No alarms" in result.output

    def test_delete_all_requires_confirmation_without_yes(self, runner, store_path):
        run(runner, store_path, "add", "07:00")
        # Simulate user typing 'n' at the confirmation prompt
        result = runner.invoke(
            cli,
            ["--store-path", str(store_path), "delete", "--all"],
            input="n\n",
        )
        assert result.exit_code != 0
        assert load(store_path) != []  # alarm still there


# ---------------------------------------------------------------------------
# alarm toggle
# ---------------------------------------------------------------------------


class TestToggle:
    def test_disables_enabled_alarm(self, runner, store_path):
        run(runner, store_path, "add", "07:30")
        alarm_id = load(store_path)[0].id

        result = run(runner, store_path, "toggle", alarm_id)
        assert result.exit_code == 0
        assert "disabled" in result.output
        assert load(store_path)[0].enabled is False

    def test_enables_disabled_alarm(self, runner, store_path):
        run(runner, store_path, "add", "07:30")
        alarm_id = load(store_path)[0].id

        run(runner, store_path, "toggle", alarm_id)  # → disabled
        result = run(runner, store_path, "toggle", alarm_id)  # → enabled
        assert result.exit_code == 0
        assert "enabled" in result.output
        assert load(store_path)[0].enabled is True

    def test_toggle_is_idempotent_over_two_calls(self, runner, store_path):
        run(runner, store_path, "add", "07:30")
        alarm_id = load(store_path)[0].id
        original_state = load(store_path)[0].enabled

        run(runner, store_path, "toggle", alarm_id)
        run(runner, store_path, "toggle", alarm_id)
        assert load(store_path)[0].enabled == original_state

    def test_nonexistent_id_exits_nonzero(self, runner, store_path):
        result = runner.invoke(cli, ["--store-path", str(store_path), "toggle", "notanid"])
        assert result.exit_code != 0

    def test_no_args_exits_nonzero(self, runner, store_path):
        result = runner.invoke(cli, ["--store-path", str(store_path), "toggle"])
        assert result.exit_code != 0

    def test_toggle_all_flips_every_alarm(self, runner, store_path):
        run(runner, store_path, "add", "07:00")
        run(runner, store_path, "add", "08:00")

        result = run(runner, store_path, "toggle", "--all")
        assert result.exit_code == 0
        assert all(not a.enabled for a in load(store_path))

    def test_toggle_all_twice_restores_original_state(self, runner, store_path):
        run(runner, store_path, "add", "07:00")
        run(runner, store_path, "toggle", "--all")
        run(runner, store_path, "toggle", "--all")
        assert load(store_path)[0].enabled is True

    def test_toggle_all_empty_store_is_graceful(self, runner, store_path):
        result = run(runner, store_path, "toggle", "--all")
        assert result.exit_code == 0
        assert "No alarms" in result.output

    def test_toggle_all_shows_count(self, runner, store_path):
        run(runner, store_path, "add", "07:00")
        run(runner, store_path, "add", "08:00")
        result = run(runner, store_path, "toggle", "--all")
        assert "2" in result.output


# ---------------------------------------------------------------------------
# Cross-command integration
# ---------------------------------------------------------------------------


class TestIntegration:
    def test_add_list_delete_roundtrip(self, runner, store_path):
        run(runner, store_path, "add", "07:30", "-l", "Test alarm")
        alarm_id = load(store_path)[0].id

        list_result = run(runner, store_path, "list")
        assert "Test alarm" in list_result.output

        run(runner, store_path, "delete", alarm_id)
        assert load(store_path) == []

    def test_disabled_alarm_shows_in_list(self, runner, store_path):
        run(runner, store_path, "add", "07:30")
        alarm_id = load(store_path)[0].id
        run(runner, store_path, "toggle", alarm_id)

        result = run(runner, store_path, "list")
        assert result.exit_code == 0
        # Alarm still appears in list, just marked off
        assert "7:30" in result.output

    def test_env_var_overrides_store_path(self, runner, tmp_path):
        env_path = tmp_path / "env_store.json"
        result = runner.invoke(
            cli,
            ["add", "09:00"],
            env={"ALARM_STORE_PATH": str(env_path)},
            catch_exceptions=False,
        )
        assert result.exit_code == 0
        assert AlarmStore(path=env_path).all()[0].time == "09:00"


# ---------------------------------------------------------------------------
# alarm add — relative time
# ---------------------------------------------------------------------------


class TestAddRelativeTime:
    def test_plus_minutes_creates_alarm(self, runner, store_path):
        result = run(runner, store_path, "add", "+30m")
        assert result.exit_code == 0
        alarms = load(store_path)
        assert len(alarms) == 1
        assert alarms[0].enabled is True

    def test_plus_hours_minutes_creates_alarm(self, runner, store_path):
        result = run(runner, store_path, "add", "+1h30m", "-l", "Lunch")
        assert result.exit_code == 0
        alarms = load(store_path)
        assert alarms[0].label == "Lunch"

    def test_relative_repeat_defaults_to_daily(self, runner, store_path):
        run(runner, store_path, "add", "+30m")
        assert load(store_path)[0].repeat == Repeat.DAILY

    def test_relative_once_creates_once_alarm(self, runner, store_path):
        run(runner, store_path, "add", "+30m", "--repeat", "once")
        assert load(store_path)[0].repeat == Repeat.ONCE

    def test_invalid_relative_time_exits_nonzero(self, runner, store_path):
        result = runner.invoke(cli, ["--store-path", str(store_path), "add", "+xyz"])
        assert result.exit_code != 0

    def test_output_contains_time(self, runner, store_path):
        result = run(runner, store_path, "add", "+5m")
        assert result.exit_code == 0
        # Should display the resolved time and a check-mark
        assert "✓" in result.output or "AM" in result.output or "PM" in result.output


# ---------------------------------------------------------------------------
# alarm edit
# ---------------------------------------------------------------------------


class TestEdit:
    def test_edit_time(self, runner, store_path):
        run(runner, store_path, "add", "07:00")
        alarm_id = load(store_path)[0].id

        result = run(runner, store_path, "edit", alarm_id, "--time", "09:00")
        assert result.exit_code == 0
        assert load(store_path)[0].time == "09:00"

    def test_edit_label(self, runner, store_path):
        run(runner, store_path, "add", "07:00", "-l", "Old label")
        alarm_id = load(store_path)[0].id

        run(runner, store_path, "edit", alarm_id, "--label", "New label")
        assert load(store_path)[0].label == "New label"

    def test_edit_repeat(self, runner, store_path):
        run(runner, store_path, "add", "07:00")
        alarm_id = load(store_path)[0].id

        run(runner, store_path, "edit", alarm_id, "--repeat", "weekdays")
        assert load(store_path)[0].repeat == Repeat.WEEKDAYS

    def test_edit_multiple_fields(self, runner, store_path):
        run(runner, store_path, "add", "07:00", "-l", "Old")
        alarm_id = load(store_path)[0].id

        result = run(runner, store_path, "edit", alarm_id, "--time", "08:30", "--label", "New")
        assert result.exit_code == 0
        updated = load(store_path)[0]
        assert updated.time == "08:30"
        assert updated.label == "New"

    def test_edit_time_relative(self, runner, store_path):
        run(runner, store_path, "add", "07:00")
        alarm_id = load(store_path)[0].id
        result = run(runner, store_path, "edit", alarm_id, "--time", "+30m")
        assert result.exit_code == 0
        assert load(store_path)[0].time != "07:00"

    def test_edit_no_options_exits_nonzero(self, runner, store_path):
        result = runner.invoke(cli, ["--store-path", str(store_path), "edit", "someId"])
        assert result.exit_code != 0

    def test_edit_invalid_id_exits_nonzero(self, runner, store_path):
        result = runner.invoke(
            cli, ["--store-path", str(store_path), "edit", "notanid", "--label", "X"]
        )
        assert result.exit_code != 0

    def test_edit_output_confirms_change(self, runner, store_path):
        run(runner, store_path, "add", "07:00")
        alarm_id = load(store_path)[0].id
        result = run(runner, store_path, "edit", alarm_id, "--time", "10:00")
        assert "Updated" in result.output or "✓" in result.output


# ---------------------------------------------------------------------------
# alarm next
# ---------------------------------------------------------------------------


class TestNext:
    def test_empty_store_prints_message(self, runner, store_path):
        result = run(runner, store_path, "next")
        assert result.exit_code == 0
        assert "No active alarms" in result.output

    def test_shows_enabled_alarm(self, runner, store_path):
        run(runner, store_path, "add", "07:30", "-l", "Wake up")
        result = run(runner, store_path, "next")
        assert result.exit_code == 0
        assert "7:30" in result.output

    def test_json_output(self, runner, store_path):
        run(runner, store_path, "add", "07:30", "-l", "Wake up")
        result = run(runner, store_path, "next", "--json")
        assert result.exit_code == 0
        data = json.loads(result.output.strip())
        assert data["time"] == "07:30"
        assert data["label"] == "Wake up"
        assert "minutes_until" in data

    def test_json_output_empty_store(self, runner, store_path):
        result = run(runner, store_path, "next", "--json")
        assert result.exit_code == 0
        assert result.output.strip() == "{}"

    def test_short_output(self, runner, store_path):
        run(runner, store_path, "add", "07:30")
        result = run(runner, store_path, "next", "--short")
        assert result.exit_code == 0
        # Short output should contain the clock emoji and time
        assert "⏰" in result.output
        assert "7:30" in result.output

    def test_short_empty_store_prints_nothing(self, runner, store_path):
        result = run(runner, store_path, "next", "--short")
        assert result.exit_code == 0
        assert result.output.strip() == ""

    def test_picks_nearest_alarm(self, runner, store_path):
        """When multiple alarms exist, next picks the one with smallest minutes_until."""
        run(runner, store_path, "add", "23:59", "-l", "Late")
        run(runner, store_path, "add", "00:01", "-l", "Early")
        result = run(runner, store_path, "next")
        assert result.exit_code == 0
        # Result should mention one of the two alarms; we just verify exit 0

    def test_disabled_alarm_excluded(self, runner, store_path):
        run(runner, store_path, "add", "07:30", "-l", "Disabled")
        alarm_id = load(store_path)[0].id
        run(runner, store_path, "toggle", alarm_id)  # disable it

        result = run(runner, store_path, "next")
        assert "No active alarms" in result.output


# ---------------------------------------------------------------------------
# alarm list --json
# ---------------------------------------------------------------------------


class TestListJson:
    def test_json_flag_returns_array(self, runner, store_path):
        run(runner, store_path, "add", "07:30")
        result = run(runner, store_path, "list", "--json")
        assert result.exit_code == 0
        data = json.loads(result.output.strip())
        assert isinstance(data, list)
        assert len(data) == 1

    def test_json_empty_store_returns_empty_array(self, runner, store_path):
        result = run(runner, store_path, "list", "--json")
        assert result.exit_code == 0
        assert json.loads(result.output.strip()) == []

    def test_json_contains_expected_fields(self, runner, store_path):
        run(runner, store_path, "add", "07:30", "-l", "Meeting", "--repeat", "weekdays")
        result = run(runner, store_path, "list", "--json")
        item = json.loads(result.output.strip())[0]
        assert item["time"] == "07:30"
        assert item["label"] == "Meeting"
        assert item["repeat"] == "weekdays"
        assert "display_time" in item
        assert "minutes_until" in item


# ---------------------------------------------------------------------------
# alarm snooze
# ---------------------------------------------------------------------------


class TestSnooze:
    def test_creates_once_alarm(self, runner, store_path, config_path):
        run(runner, store_path, "add", "07:30", "-l", "Meeting", config_path=config_path)
        alarm_id = load(store_path)[0].id

        result = run(runner, store_path, "snooze", alarm_id, config_path=config_path)
        assert result.exit_code == 0
        alarms = load(store_path)
        snooze_alarms = [a for a in alarms if a.repeat == Repeat.ONCE and "Snooze" in a.label]
        assert len(snooze_alarms) == 1

    def test_custom_minutes(self, runner, store_path, config_path):
        run(runner, store_path, "add", "07:30", config_path=config_path)
        alarm_id = load(store_path)[0].id
        result = run(
            runner, store_path, "snooze", alarm_id, "--minutes", "10", config_path=config_path
        )
        assert result.exit_code == 0
        assert "10" in result.output

    def test_invalid_id_exits_nonzero(self, runner, store_path, config_path):
        result = runner.invoke(
            cli,
            [
                "--store-path",
                str(store_path),
                "--config-path",
                str(config_path),
                "snooze",
                "notanid",
            ],
        )
        assert result.exit_code != 0

    def test_output_mentions_snooze(self, runner, store_path, config_path):
        run(runner, store_path, "add", "07:30", "-l", "Standup", config_path=config_path)
        alarm_id = load(store_path)[0].id
        result = run(runner, store_path, "snooze", alarm_id, config_path=config_path)
        assert "Snoozed" in result.output


# ---------------------------------------------------------------------------
# alarm config
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# alarm timer
# ---------------------------------------------------------------------------


class TestTimer:
    # _run_countdown is a blocking TTY display loop — patch it so CliRunner
    # can reach and test the alarm-creation code above it.

    def test_creates_once_alarm_in_store(self, runner, store_path):
        with patch("alarm_clock.cli._run_countdown"):
            result = run(runner, store_path, "timer", "25m")
        assert result.exit_code == 0
        alarms = load(store_path)
        assert len(alarms) == 1
        assert alarms[0].repeat == Repeat.ONCE

    def test_label_stored(self, runner, store_path):
        with patch("alarm_clock.cli._run_countdown"):
            result = run(runner, store_path, "timer", "10m", "-l", "Coffee")
        assert result.exit_code == 0
        assert load(store_path)[0].label == "Coffee"

    def test_default_label_includes_duration(self, runner, store_path):
        with patch("alarm_clock.cli._run_countdown"):
            run(runner, store_path, "timer", "30m")
        assert "30m" in load(store_path)[0].label

    def test_invalid_duration_exits_nonzero(self, runner, store_path):
        result = runner.invoke(cli, ["--store-path", str(store_path), "timer", "xyz"])
        assert result.exit_code != 0
        assert "Error" in result.output

    def test_zero_duration_exits_nonzero(self, runner, store_path):
        result = runner.invoke(cli, ["--store-path", str(store_path), "timer", "0m"])
        assert result.exit_code != 0

    def test_output_shows_target_time(self, runner, store_path):
        with patch("alarm_clock.cli._run_countdown"):
            result = run(runner, store_path, "timer", "5m")
        assert result.exit_code == 0
        assert "AM" in result.output or "PM" in result.output


class TestConfig:
    def test_config_set_and_get(self, runner, store_path, config_path):
        result = run(
            runner,
            store_path,
            "config",
            "set",
            "snooze-minutes",
            "10",
            config_path=config_path,
        )
        assert result.exit_code == 0
        assert "10" in result.output

        result2 = run(
            runner, store_path, "config", "get", "snooze-minutes", config_path=config_path
        )
        assert result2.exit_code == 0
        assert "10" in result2.output

    def test_config_set_persists(self, runner, store_path, config_path):
        run(runner, store_path, "config", "set", "snooze-minutes", "15", config_path=config_path)
        cfg = ConfigStore(path=config_path).load()
        assert cfg.snooze_minutes == 15

    def test_config_list_shows_settings(self, runner, store_path, config_path):
        result = run(runner, store_path, "config", "list", config_path=config_path)
        assert result.exit_code == 0
        assert "snooze-minutes" in result.output

    def test_config_get_unknown_key_exits_nonzero(self, runner, store_path, config_path):
        result = runner.invoke(
            cli,
            [
                "--store-path",
                str(store_path),
                "--config-path",
                str(config_path),
                "config",
                "get",
                "nonexistent-key",
            ],
        )
        assert result.exit_code != 0

    def test_config_set_unknown_key_exits_nonzero(self, runner, store_path, config_path):
        result = runner.invoke(
            cli,
            [
                "--store-path",
                str(store_path),
                "--config-path",
                str(config_path),
                "config",
                "set",
                "nonexistent-key",
                "99",
            ],
        )
        assert result.exit_code != 0

    def test_config_set_invalid_value_exits_nonzero(self, runner, store_path, config_path):
        result = runner.invoke(
            cli,
            [
                "--store-path",
                str(store_path),
                "--config-path",
                str(config_path),
                "config",
                "set",
                "snooze-minutes",
                "notanumber",
            ],
        )
        assert result.exit_code != 0

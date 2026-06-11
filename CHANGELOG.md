# Changelog

All notable changes are documented here.

## [0.1.0] — 2026-06-11

Initial release — take-home engineering exercise.

### Added
- `alarm add HH:MM [--label TEXT] [--repeat daily|once|weekdays|weekends]`
- `alarm list` — sorted by next firing time with live countdown
- `alarm toggle <id>` — enable / disable without deleting
- `alarm delete <id>`
- `alarm run` — blocking live display with alarm firing, snooze, dismiss
- JSON persistence at `~/.alarm_clock/alarms.json` (atomic writes)
- Cross-platform sound: macOS afplay → Linux paplay/aplay/beep → terminal bell
- `--store-path` / `ALARM_STORE_PATH` for store isolation (enables clean testing)
- 83-test suite: unit (models), integration (store + CLI), thread (scheduler)
- ruff + mypy + pytest-cov toolchain
- GitHub Actions CI (Python 3.10, 3.11, 3.12)
- Pre-commit hooks (ruff lint + format)

### Engineering notes
- `should_fire()` is a pure function — accepts explicit `datetime` for testability
- `last_fired_at` guard prevents double-fire on process restart during alarm minute
- Display state machine uses clean context entry/exit rather than `live.stop()/start()`
- Dependency injection via Click context — no module-level store singleton

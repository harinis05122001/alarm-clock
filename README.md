# alarm-clock

A Python CLI alarm clock built as a take-home engineering exercise.

The goal was not to build the most feature-rich alarm clock. The goal was to
make every engineering decision deliberate and defensible — and to document
those decisions so a reviewer can evaluate the *thinking*, not just the output.

```
$ alarm add 07:30 --label "Morning standup" --repeat weekdays
✓ Alarm 3a9f2b1c set for 07:30 AM (Weekdays) — Morning standup — fires in 9h 12m

$ alarm add +25m --label "Coffee break"    # relative time
$ alarm timer 25m -l "Pomodoro"            # live countdown, fires once

$ alarm list --json | jq '.[].label'       # machine-readable output
$ alarm next --short                       # PS1 integration: ⏰ 07:30 AM (9h 12m)

$ alarm run   # live countdown display + fires at the right time
```

---

## Features

| Feature | Notes |
|---|---|
| Add alarms | `HH:MM` (24-hour) **or** relative time (`+25m`, `+1h30m`) |
| Repeat modes | `daily`, `once`, `weekdays`, `weekends` |
| **Edit alarms** | `alarm edit <id> --time --label --repeat` — no delete+recreate |
| List alarms | Sorted by next firing time with live countdown |
| **JSON output** | `alarm list --json`, `alarm next --json` for scripting |
| **Next alarm** | `alarm next --short` for shell prompts / PS1 / tmux |
| **Timer mode** | `alarm timer 25m` — live countdown, fires once |
| Toggle | Enable / disable by ID or `--all` |
| Delete | By ID or `--all` |
| **Standalone snooze** | `alarm snooze <id>` — snooze from any terminal |
| Monitor | Blocking `alarm run` with live Rich display |
| Sound | Platform probe chain: macOS → Linux → Windows → terminal bell |
| **Desktop notifications** | `notify-send` (Linux), `osascript` (macOS), `plyer` (Windows) |
| **Config** | `alarm config set snooze-minutes 10` — persistent user settings |
| Persistence | JSON file at `~/.alarm_clock/alarms.json`; survives restarts |

---

## Quick Start

```bash
git clone <repo>
cd alarm_clock

python3 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -e ".[dev]"

alarm --help
```

Or via Make:

```bash
make install   # creates venv + installs
make run       # starts alarm monitor
```

---

## Usage

```bash
# ── Add alarms ────────────────────────────────────────────────────────────────
alarm add 07:30                                    # daily, no label
alarm add 07:30 --label "Standup" --repeat weekdays
alarm add 09:00 --label "One-off"  --repeat once
alarm add +25m  --label "Coffee break"             # relative: 25 minutes from now
alarm add +1h30m --repeat once                     # 1h30m from now, fire once

# ── Edit alarms ───────────────────────────────────────────────────────────────
alarm edit <id> --time 08:00                       # change time
alarm edit <id> --label "New label"                # change label
alarm edit <id> --repeat weekdays                  # change schedule
alarm edit <id> --time +30m --label "Rescheduled"  # multiple fields at once

# ── Timer (live countdown) ────────────────────────────────────────────────────
alarm timer 25m                                    # 25-minute Pomodoro
alarm timer 25m -l "Coffee break"                  # with a label
alarm timer 1h30m -l "Lunch"                       # 90-minute timer
alarm timer 90s  -l "Quick stretch"                # seconds also accepted

# ── Inspect ───────────────────────────────────────────────────────────────────
alarm list                                         # rich table
alarm list --json                                  # machine-readable JSON array
alarm next                                         # next alarm to fire
alarm next --short                                 # compact: ⏰ 07:30 AM (9h 12m)
alarm next --json                                  # JSON object

# ── Manage ────────────────────────────────────────────────────────────────────
alarm toggle <id>                                  # enable / disable
alarm toggle --all                                 # flip all at once
alarm delete <id>                                  # delete by ID
alarm delete --all --yes                           # delete all, skip confirmation
alarm snooze <id>                                  # snooze from another terminal
alarm snooze <id> --minutes 10                     # custom duration

# ── Configuration ─────────────────────────────────────────────────────────────
alarm config list                                  # show all settings
alarm config get snooze-minutes                    # get a value
alarm config set snooze-minutes 10                 # set snooze duration

# ── Monitor (blocking — keep in a terminal or tmux pane) ──────────────────────
alarm run
```

**During a firing alarm:** press **Enter** to dismiss, **s + Enter** to snooze (uses configured duration).

### PS1 / shell prompt integration

```bash
# Add to ~/.zshrc or ~/.bashrc:
export PS1='$(alarm next --short 2>/dev/null) \$ '
```

### Repeat modes

| Value | Behaviour |
|---|---|
| `daily` *(default)* | Every day |
| `once` | Fires once, then self-disables |
| `weekdays` | Mon–Fri |
| `weekends` | Sat–Sun |

### Override storage and config paths

```bash
alarm --store-path /tmp/test.json add 07:30   # flag
ALARM_STORE_PATH=/tmp/test.json alarm list    # env var

alarm --config-path /tmp/test-config.json config set snooze-minutes 10
ALARM_CONFIG_PATH=/tmp/config.json alarm run
```

Primarily for testing, but also lets you maintain separate alarm files
(work, personal) and alias them.

---

## Architecture

```
alarm_clock/
├── models.py      Domain — Alarm dataclass, Repeat enum, firing logic,
│                  _parse_duration() for relative time input
├── store.py       Persistence — JSON CRUD, atomic writes via tmp+rename
├── scheduler.py   Background thread — polls store, queues fired alarms
├── sound.py       Platform audio — probe chain with terminal bell fallback
├── notify.py      Desktop notifications — osascript/notify-send/plyer
├── config.py      User settings — ConfigStore, Config dataclass
└── cli.py         Click commands + Rich live display
```

**Dependency flow (no cycles):**

```
cli.py
 ├── models.py    (no deps)
 ├── store.py     → models.py
 ├── scheduler.py → store.py → models.py
 ├── sound.py     (no deps)
 ├── notify.py    (no deps)
 └── config.py    (no deps)
```

### Why this structure?

The module split maps to testability zones:

- `models.py` — zero I/O, zero threading. `should_fire()` takes an explicit
  `datetime` so tests inject any moment without patching the clock globally.
- `store.py` — only filesystem. Tests use `tmp_path`, no mocking.
- `scheduler.py` — threading + time. Tests use `freezegun` to freeze
  `datetime.now()` so scheduler behaviour is deterministic regardless of
  when tests run.
- `cli.py` — Click layer. Tests use `CliRunner` with `--store-path` injection
  so no test ever touches `~/.alarm_clock/`.

---

## Design Decisions

### Dependency injection over module singletons

Early draft had `store = AlarmStore()` at module level, instantiated on import.
Replaced with `@click.pass_context` threading the store through the command
tree. Two reasons:

1. **Testability** — `CliRunner` tests can pass any store path without
   monkey-patching.
2. **Flexibility** — `--store-path` / `ALARM_STORE_PATH` work naturally;
   multiple alarm files become trivial.

### Display state machine (no `live.stop()/live.start()`)

The `alarm run` display loop uses a two-state machine:

```
WATCHING → (alarm fires) → FIRING → (user dismisses) → WATCHING → …
```

Each state is a separate `with Live(...)` block that exits cleanly. The
alternative — calling `live.stop()` and `live.start()` on the same object —
is undocumented Rich API that relies on internal state not being reset between
calls. Avoiding it makes the code both correct and forward-compatible.

### `should_fire()` is a pure function

It takes `datetime` explicitly, touches no global state, and returns a bool.
This is the most important design choice in the codebase: it makes the alarm
firing logic testable with plain `datetime(2024, 6, 3, 7, 30, 0)` values
rather than needing time mocking. See `tests/test_models.py`.

### `last_fired_at` idempotency guard

If the process starts at 07:30:30 (30 seconds into the alarm minute), a naive
implementation would miss it. The `last_fired_at` field lets the scheduler
detect "this alarm already fired this minute" and skip it cleanly. Without
this, a process restart during the firing window causes either a miss or a
double-fire.

### Atomic writes via `tmp` → `replace()`

`store._write()` writes to a `.tmp` file then calls `Path.replace()`, which is
an atomic `rename(2)` on POSIX. A crash mid-write leaves the old file intact
rather than a half-written JSON document. Corruption recovery (`except
JSONDecodeError: return []`) handles the edge case where the old file was
already corrupted before we started.

---

## Tradeoffs

### JSON vs SQLite

**Chose JSON.** For a personal alarm clock with tens of alarms, the advantages
of SQLite (indexed queries, concurrent writes, transactions) don't justify the
added complexity. JSON can be inspected with `cat`, edited with any text editor,
and backed up with `cp`. The atomic-rename write path gives sufficient
crash-safety.

**Would switch to SQLite if:** multiple processes need to write simultaneously,
or alarms number in the thousands and list performance degrades.

### Polling (1 s) vs Event-driven scheduling

**Chose 1-second polling.** Event-driven alternatives (Python `sched`, APScheduler,
or sleeping until the exact firing time) add significant complexity around
edge cases: what if the alarm is modified while sleeping? What if the system
clock jumps? The 1-second poll is CPU-negligible (a JSON file read per second),
deterministic, and easy to test. The scheduler sleeps to the next whole second
(`1.0 - monotonic() % 1.0`) to align wakeups to wall-clock seconds and avoid
cumulative drift.

### Threading vs Asyncio

**Chose threading.** The blocking `input()` call in the alarm-firing UX doesn't
compose with asyncio's event loop without significant workarounds (`loop.run_in_executor`
or a separate thread for stdin anyway). Threading gives us a naturally blocking
`input()`, a daemon scheduler thread, and a sound thread — all clean and
straightforward. The GIL is not a concern here since the threads are I/O-bound
(filesystem read, stdin, audio).

### Foreground process vs Daemon

**Kept foreground-only.** A daemon mode (systemd unit, launchd plist, or
`nohup`) would make alarms fire even when no terminal is open, but requires
platform-specific setup outside the scope of a 30-minute exercise. Documented
as a known limitation below.

---

## Testing Strategy

```
tests/
├── conftest.py          Shared fixtures (isolated AlarmStore via tmp_path)
├── test_models.py       Pure unit tests — no I/O, no mocking, deterministic
├── test_store.py        Integration — real filesystem via tmp_path
├── test_scheduler.py    Thread integration — freezegun for determinism
├── test_cli.py          End-to-end via CliRunner + isolated store
└── test_config.py       ConfigStore unit tests
```

**Philosophy:** test the layer that makes sense for each module.

- `test_models.py` — inject `datetime` directly, no patching needed. Includes
  `_parse_duration` tests with explicit timedelta assertions (pure, no clock).
- `test_store.py` — real filesystem is the right level here; mocking `open()`
  would hide the very bugs we care about (encoding, atomic write, corruption).
- `test_scheduler.py` — uses `freezegun` to freeze `datetime.now()` globally
  (including in the background thread). `time.monotonic()` is intentionally
  left unfrozen so the real-time deadline poll in tests still works.
- `test_cli.py` — tests behaviour (store state, exit codes) over presentation
  (exact Rich output strings). All commands use `--store-path` + `--config-path`
  so no test ever touches `~/.alarm_clock/`.
- `test_config.py` — ConfigStore load/save roundtrip, defaults, corruption
  recovery.

```bash
make test       # run suite
make cov        # run with coverage report
```

---

## Reliability Considerations

### Known edge cases handled

| Scenario | Handling |
|---|---|
| Process starts mid-minute | `last_fired_at` idempotency guard |
| Alarm fires while `run` is not active | Alarm skipped; fires next scheduled time |
| JSON file corrupted | `store.all()` returns `[]`; no crash |
| Write interrupted mid-way | Atomic rename; old file preserved |
| Two alarms at same minute | Both go into Queue; handled sequentially |
| Snooze at 23:55 → 00:00 | `datetime + timedelta` handles midnight wrap |

### Known limitations

| Limitation | Severity | Notes |
|---|---|---|
| **Timezone-naive** | Medium | All times are local naive. If the host timezone changes while `alarm run` is active, alarms fire at wrong wall time. Fix: store UTC + convert on display. |
| **No file locking** | Low | Two concurrent `alarm run` processes can both fire the same alarm. `last_fired_at` prevents double-fire within a process but not across processes. Fix: `fcntl.flock` or SQLite. |
| **No daemon mode** | Low | Alarms don't fire if no terminal is open. Fix: systemd unit or launchd plist. |
| **Snooze accumulation** | Low | Each snooze creates a new ONCE alarm. Old snooze alarms accumulate in the store if never fired. Fix: tag snooze alarms and GC on startup. |
| **Single-minute granularity** | Low | Alarms fire at HH:MM, not HH:MM:SS. By design — second-level granularity adds complexity with no real-world benefit. |

---

## AI-Assisted Development Process

See [REVIEW_AI_USAGE.md](REVIEW_AI_USAGE.md) for the detailed account.

**Summary:** AI was used for scaffolding, cross-platform sound research, and
boilerplate. Every generated file was reviewed before commit. The AI produced
5 dead imports across 4 files, suggested `live.stop()/live.start()` (fragile),
and generated a module-level singleton that broke testability. All three were
caught in code review and corrected. The review process is documented with
specific before/after examples.

---

## Development Workflow

```bash
make install    # first-time setup
make check      # lint + typecheck + test (run before every commit)
make cov        # coverage report
make format     # auto-format with ruff
make clean      # remove all build artefacts
```

### Pre-commit hooks (optional)

```bash
pip install pre-commit
pre-commit install
# now runs ruff lint + format on every git commit
```

### Linting

```bash
ruff check alarm_clock/ tests/        # lint
ruff check alarm_clock/ tests/ --fix  # auto-fix
ruff format alarm_clock/ tests/       # format
```

### Type checking

```bash
mypy alarm_clock/
```

### CI

GitHub Actions runs on every push and PR:
- Lint (`ruff check`)
- Format check (`ruff format --check`)
- Type check (`mypy`)
- Tests on Python 3.10, 3.11, 3.12

See [.github/workflows/ci.yml](.github/workflows/ci.yml).

---

## Future Improvements

Ordered by real-world value, not complexity:

1. **Daemon mode** — systemd unit file or launchd plist so alarms fire headlessly
2. **Timezone support** — store UTC, convert to local on display; `--timezone` flag
3. **File locking** — `fcntl.flock` or SQLite to support multiple concurrent writers
4. **Custom day repeat** — `--repeat mon,wed,fri` for arbitrary day patterns
5. **Snooze GC** — clean up expired ONCE snooze alarms on startup
6. **`alarm history`** — log fired times to a JSONL file; `alarm history` command
7. **Shell completion** — `alarm --install-completion` via click-completion
8. **`--exec` hooks** — run a command when an alarm fires (`alarm add 07:30 --exec "dunstify 'wake up'"`)

Items 1–4 from the original list (`alarm edit`, `alarm next`, `alarm timer`, configurable snooze)
have been implemented in this version.

---

## Lessons Learned

**On AI collaboration:** AI is excellent at scaffolding well-known patterns
(Click groups, Rich layouts, threading.Event). It is unreliable at reviewing
its own output for dead imports, subtle API misuse, and testability concerns.
The review layer — not the generation layer — is where engineering judgment
matters.

**On scope:** A 30-minute take-home is a scope problem, not a features problem.
The decisions about what to *not* build (daemon mode, timezone support, edit
command) matter as much as the decisions about what to build. See
[DECISIONS.md](DECISIONS.md) for the full reasoning.

# Engineering Decisions

This document explains the *why* behind every significant choice in this
project. It is written for a technical reviewer who wants to evaluate
engineering judgment, not just code output.

---

## Requirement Refinement

The brief said: "Build an alarm clock as a Python CLI application."

That is intentionally underspecified. A senior engineer's first move is
clarifying the problem space before writing code. Questions I resolved before
touching the keyboard:

**What persistence model?**
Alarms need to survive process restarts. The brief says "no database" — I
interpreted this as "no external database server" (PostgreSQL, MySQL). A local
SQLite file is technically a database; JSON is a flat file. I chose JSON because
it satisfies the spirit of the constraint and has advantages for a personal tool
(see JSON vs SQLite below).

**What does "alarm fires" mean on a CLI?**
Options: terminal bell, system notification (`notify-send`), audio file, a
blinking display. I chose audio with a visual terminal overlay, falling back to
terminal bell if no audio player is found. This covers all platforms without
requiring any additional user-installed dependencies.

**What is the minimum viable repeat model?**
Real alarm clocks have: once, daily, weekdays, weekends. That's the set that
covers 90% of real use cases without needing a full cron expression parser.
Added all four; scoped out custom day selection (Mon+Wed+Fri) as
disproportionately complex for a 30-minute exercise.

**What granularity for time?**
Minutes, not seconds. Nobody sets an alarm for 07:30:15. Second-level
precision adds implementation complexity (more frequent polling, second-aware
`should_fire`) with zero real-world benefit.

**What about timezones?**
Deliberately left as a known limitation (see below). Getting timezone handling
right — DST transitions, "fire at 7:30 local time even if we travelled" — is
non-trivial and would consume the entire 30-minute budget. The current
implementation uses naive local time consistently, which is correct for the
common case of "a person sitting at one computer."

---

## Scope Decisions

Items **explicitly not built** and why:

| Not built | Reason |
|---|---|
| Daemon mode | Requires platform-specific setup (systemd/launchd). Out of scope for 30 min; documented as limitation. |
| `alarm edit` | Delete + re-add covers the same need with less code. Simpler is better when time is constrained. |
| Custom day selection | "Mon+Wed+Fri" needs a mini-parser. The four repeat modes cover most real use cases. |
| Second-level granularity | No real-world benefit; minute-level is what every consumer alarm clock uses. |
| Timezone support | Correct DST-aware timezone handling deserves its own feature with careful testing. |
| Remote notifications | Scope creep; the brief said CLI only. |
| Multiple sound files / custom sounds | Nice-to-have; the platform defaults are sufficient. |

Decisions about exclusion are as important as decisions about inclusion.
Trying to build everything in 30 minutes produces a project that is 20%
complete across 10 features rather than 100% complete across 4 features.

---

## Architecture Alternatives Considered

### JSON vs SQLite

**Decision: JSON.**

| Dimension | JSON | SQLite |
|---|---|---|
| Human-readable | ✓ (`cat ~/.alarm_clock/alarms.json`) | ✗ (binary) |
| Shell-scriptable | ✓ (`jq`) | ✓ (`sqlite3 CLI`) |
| Zero deps | ✓ (stdlib `json`) | ✓ (stdlib `sqlite3`) |
| Concurrent writes | ✗ (last-write-wins) | ✓ (WAL mode) |
| Queries/filtering | ✗ (load all, filter in Python) | ✓ |
| Crash safety | ✓ (atomic rename) | ✓ (WAL + journal) |
| Schema migration | ✗ (manual) | ✓ (ALTER TABLE) |

For this use case: tens of alarms, single user, single writer at a time.
JSON wins because it's simpler, inspectable, and the concurrent-write
disadvantage doesn't apply. If the project evolved to a shared/multi-user
alarm server, SQLite would be the right migration target.

---

### Polling vs Event-driven scheduling

**Decision: 1-second polling.**

The alternative is to sleep until the next alarm's exact firing time:

```python
# Event-driven sketch
next_alarm = min(alarms, key=lambda a: a.next_firing_datetime())
sleep_duration = (next_alarm.next_firing_datetime() - datetime.now()).total_seconds()
time.sleep(sleep_duration)
```

Problems with this approach:
1. **Modification during sleep** — if a new alarm is added while sleeping,
   the scheduler doesn't wake up. Requires a `threading.Event` that's reset
   on every write.
2. **System clock adjustments** — NTP corrections, DST transitions, or
   `settimeofday()` can make `sleep_duration` wrong. Polling is self-correcting.
3. **Testing complexity** — sleeping for hours in tests requires mocking
   `time.sleep` in addition to `datetime.now`, increasing test fragility.
4. **`should_fire()` purity** — the polling model lets `should_fire()` stay
   a pure `(Alarm, datetime) → bool` function. The event-driven model pushes
   scheduling logic into a datetime computation that's harder to test.

CPU cost of 1-second polling: one JSON file read per second (~microseconds).
On a modern laptop this is negligible. Battery impact: the thread sleeps
to the next whole second (`1.0 - monotonic() % 1.0`), so it wakes up exactly
once per second rather than busywaiting.

---

### Threading vs Asyncio

**Decision: threading.**

The key constraint is `input()` in `_handle_fired_alarm`. When an alarm fires,
the user must be able to type "s" to snooze or Enter to dismiss. In asyncio,
blocking stdin requires `loop.run_in_executor()`, adding indirection.
With threading:

- The scheduler runs in a daemon thread (non-blocking relative to main)
- The sound plays in a daemon thread
- `input()` blocks the main thread naturally — exactly what we want

The GIL is not a concern: all three threads are I/O-bound (JSON read, audio
subprocess, stdin read). CPU contention is negligible.

**Would choose asyncio if:** the project needed to handle many concurrent alarms
with complex async I/O (e.g., pushing notifications to a web service). For a
local terminal tool, threading is simpler and the code is easier to reason about.

---

### Single file vs Modular architecture

**Decision: five modules with strict dependency direction.**

A single-file implementation (`alarm.py`, ~200 lines) would have been faster
to write. The modular split was chosen because:

1. **Testability zones** — each module can be tested at the right level of
   abstraction. `models.py` needs no fixtures; `store.py` needs only
   `tmp_path`; `scheduler.py` needs `freezegun`; `cli.py` needs `CliRunner`.
   A single file forces either integration tests for everything or extensive
   mocking.

2. **Cognitive load** — a reviewer can understand `should_fire()` in 20 lines
   without parsing 200 lines of Click and Rich first.

3. **Dependency direction** — the one-way dependency graph (`cli → scheduler
   → store → models`) prevents circular imports and makes the architecture
   explicitly layered.

---

## Display State Machine

The `alarm run` command has two states: WATCHING (displaying countdown) and
FIRING (alarm active, waiting for user response).

**Initial approach (rejected):**
```python
live.stop()
_handle_fired_alarm(fired)
live.start()  # ← undocumented Rich API
```

`live.start()` after `live.stop()` on the same `Live` object is not documented
by the Rich library. It works in current Rich versions but depends on internal
state not being reset between calls.

**Chosen approach:**
```python
def _monitor_loop(...):
    while True:
        fired = _watching(...)    # exits Live context cleanly on alarm
        if fired is None: return  # Ctrl-C
        _handle_fired_alarm(fired, ...)  # runs outside any Live context
        # next iteration creates a fresh Live context
```

Each `_watching()` call is a complete `with Live(...) as live:` block that
exits cleanly — either because an alarm fired (returns the alarm) or because
the user pressed Ctrl-C (raises KeyboardInterrupt, caught and returns None).
No undocumented API, no shared state between Live instances.

---

## Time Allocation (30 minutes)

| Task | Time | Reason |
|---|---|---|
| Requirement refinement | 5 min | Answered the underspecified questions before writing code |
| Architecture plan | 5 min | Module split + dependency flow + state machine design |
| Core modules (models, store, scheduler, sound) | 10 min | Scaffolded with AI, reviewed carefully |
| CLI (cli.py) | 5 min | Click commands + Rich display, AI-assisted |
| Tests | 5 min | Critical cases: pure model logic, store CRUD, scheduler trigger |
| README | Skipped in initial draft | Added post-review once issues were identified |

**What was prioritised:** The core firing logic (`should_fire`, `last_fired_at`,
atomic writes) because these are the parts most likely to have subtle bugs
that only appear in production.

**What was initially under-invested:** CLI-layer tests (added post-review),
linting configuration (added post-review), and documentation of tradeoffs
(this document).

The post-review additions were the result of explicitly asking: "what would a
senior engineering reviewer look for that's missing?" That question is itself
a senior-level engineering habit.

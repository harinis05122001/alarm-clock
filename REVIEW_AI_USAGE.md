# AI-Assisted Development — Process & Review

This document records how AI was used during the build, what it produced, what
was wrong with the output, and how those issues were caught and corrected.

The assignment states: "We care more about how you... direct AI, review output,
validate the result." This document is the answer to that.

---

## How AI Was Used

AI (Claude) was used in three distinct phases:

| Phase | AI role | Human role |
|---|---|---|
| Requirements | Brainstorming scope, edge cases, repeat modes | Selecting what to include/exclude |
| Scaffolding | Generating module stubs, boilerplate, CLI skeleton | Reviewing structure, making architectural decisions |
| Implementation | Completing functions given constraints | Line-by-line review, identifying bugs and anti-patterns |

AI was **not** used for:
- Architecture decisions (module split, dependency direction, state machine design)
- Choosing between JSON vs SQLite, polling vs event-driven, threading vs asyncio
- Writing tests (all tests were written with explicit test strategy in mind)
- Writing this document

---

## What AI Suggested

### Correctly (accepted as-is)

- `Path.replace()` for atomic writes — this is the right POSIX pattern
- `threading.Event` + `queue.Queue` for scheduler → CLI bridge — correct
  producer-consumer
- `@dataclass` with field ordering (required before optional) — correct
- `Repeat(str, Enum)` for JSON-compatible serialisation — good pattern
- `pytest tmp_path` fixture for store tests — correct approach
- `subprocess.run` with timeout and `DEVNULL` for platform sound — defensive

### Incorrectly (caught in review, corrected)

**1. Dead imports in every file**

AI generated:
```python
# models.py
from dataclasses import asdict, dataclass, field  # `field` never used

# store.py
import os  # never used

# sound.py
import time  # never used

# test_scheduler.py
from unittest.mock import patch  # never used
from datetime import timedelta   # never used
```

**How caught:** Ruff F401 during the linting pass. Ruff was not configured
in the initial scaffold — configuring it was itself a post-review step.

**Why it matters:** Dead imports in every file signal that AI output was
not reviewed before submission. For a role where "reviewing AI output" is
explicitly evaluated, this is the most visible failure signal.

---

**2. Module-level singletons in `cli.py`**

AI generated:
```python
# Instantiated at import time — touches filesystem on import
console = Console()
store = AlarmStore()
```

**Problem:** Every command function closed over the module-level `store`.
This means:
- Importing `alarm_clock.cli` in a test immediately creates `~/.alarm_clock/`
- No way to inject an isolated store for testing without monkey-patching
- `CliRunner` tests would silently write to the real alarm file

**Correction:**
```python
@click.group()
@click.option("--store-path", envvar="ALARM_STORE_PATH", ...)
@click.pass_context
def cli(ctx, store_path):
    ctx.obj["store"] = AlarmStore(path=store_path)
```

Each command receives the store via `ctx.obj["store"]`. Tests pass
`--store-path /tmp/xyz` and never touch the real filesystem.

---

**3. Fragile `live.stop()` / `live.start()` pattern**

AI generated:
```python
while True:
    live.update(_build_display())
    fired = scheduler.poll()
    if fired:
        live.stop()           # undocumented Rich API
        _handle_fired_alarm(fired)
        live.start()          # restart same Live object
    time.sleep(0.5)
```

**Problem:** `live.start()` after `live.stop()` is not documented in Rich's
public API. It works in current versions but relies on internal state
(specifically, `live._started` flag and `live._refresh_thread` lifecycle)
not being fully reset between calls. A Rich version bump could silently
break this.

**Correction:** Two-state machine with clean context entry/exit:
```python
def _monitor_loop(store, scheduler):
    while True:
        fired = _watching(store, scheduler)   # own Live context, exits cleanly
        if fired is None: return
        _handle_fired_alarm(fired, store)     # outside any Live context
        # next iteration enters a fresh Live(...)
```

---

**4. Double-refresh anti-pattern**

AI generated:
```python
with Live(_build_display(), refresh_per_second=1, console=console) as live:
    while True:
        live.update(_build_display())   # manual refresh
        ...
        time.sleep(0.5)                 # sleep
```

`refresh_per_second=1` means Rich automatically refreshes once per second.
`live.update()` + `time.sleep(0.5)` adds manual refreshes. Net result:
~3 calls to `_build_display()` per second, each reading the JSON file from
disk. 6× more I/O than needed.

**Correction:** Single refresh strategy — `auto_refresh=False`, drive
manually at 1-second intervals:
```python
with Live(auto_refresh=False, console=console) as live:
    while True:
        live.update(_build_display(store))
        live.refresh()
        time.sleep(1.0)
```

---

**5. `strftime("%-d")` — platform-specific format code**

AI generated:
```python
date_text = Text(now.strftime("%A, %B %-d %Y"), ...)
```

`%-d` (day without leading zero) is Linux/macOS only. On Windows,
the equivalent is `%#d`. This was a silent cross-platform bug.

**Correction:**
```python
f"{now.strftime('%A, %B')} {now.day} {now.year}"
```

`now.day` is an integer — no padding, cross-platform.

---

**6. `minutes_until()` returning `0` as sentinel for disabled alarms**

AI generated:
```python
def minutes_until(self, now):
    if not self.enabled:
        return 0   # 0 means "disabled" but also could mean "fires now"
```

**Problem:** `0` is a valid number of minutes (alarm fires at the current
minute). Using `0` as a sentinel for "disabled" creates an ambiguous API
that callers must work around.

**Correction:**
```python
def minutes_until(self, now):
    if not self.enabled:
        return None   # explicit absence vs. a duration of zero
```

---

**7. `Repeat.label()` — redundant display method**

AI generated:
```python
def label(self) -> str:
    return {
        Repeat.ONCE: "Once",
        Repeat.DAILY: "Daily",
        ...
    }[self]
```

The values are already `"once"`, `"daily"`, etc. The "display" version is
just `.value.capitalize()`. A four-entry dictionary lookup for a
`str.capitalize()` call is unnecessary.

**Correction:**
```python
def display(self) -> str:
    return self.value.capitalize()
```

---

## Human Review Process

Every AI-generated file went through this checklist before being accepted:

1. **Import audit** — every import is actually used
2. **Public API audit** — no reliance on undocumented library internals
3. **Testability audit** — can I test this without monkey-patching?
4. **Type annotation audit** — do annotations reflect actual behaviour?
5. **Cross-platform audit** — any OS-specific code paths?
6. **Error handling audit** — do error paths produce useful messages?

Items 1 and 3 were where AI consistently fell short. Items 2 and 5 were
where domain knowledge (Rich internals, strftime cross-platform) was
required to catch issues.

---

## Validation Process

Every change was validated at three levels:

| Level | Tool | What it catches |
|---|---|---|
| Static | `ruff` | Dead imports, style issues, bugbear patterns |
| Static | `mypy` | Type annotation violations, impossible attribute accesses |
| Dynamic | `pytest` | Behavioural correctness, integration contract |

The linting and type-checking configuration was itself a post-review addition —
the initial AI-scaffolded `pyproject.toml` had no `[tool.ruff]` or
`[tool.mypy]` sections. Adding them was the first step of the review pass,
because you can't systematically review AI output without automated tools.

---

## Risks of AI-Generated Code

Based on this exercise, the failure modes to watch for:

| Risk | Frequency | Detection |
|---|---|---|
| Unused imports | High | Linting (F401) |
| Untestable singletons | Medium | Architecture review |
| Undocumented library API usage | Medium | Library docs / source review |
| Platform-specific code presented as portable | Medium | Cross-platform testing |
| Sentinel overloading (0 meaning both "zero" and "disabled") | Medium | Type annotation review |
| Redundant code (dict lookup for capitalize()) | Low | Code readability review |
| Missing error propagation (`raise from exc`) | Low | Linting (B904) |

**General pattern:** AI is reliable at *structure* (how to use Click, how to
set up pytest fixtures, how to use dataclasses) and unreliable at *correctness*
(whether every import is needed, whether the API is documented, whether the
type matches the semantics). Review accordingly.

---

## Net Assessment

AI reduced time-to-working-scaffold by approximately 60%. It introduced 7
specific issues across the codebase, all of which were caught through
systematic review. The review process took approximately as long as the
generation process — which is the correct ratio for AI-assisted engineering
on a project where correctness matters.

The key skill demonstrated in this exercise is not "I can use AI to write
code quickly" — anyone can do that. It is "I can identify *specifically* what
the AI got wrong, explain *why* it's wrong, and produce a *better* version."
That is the senior-level AI collaboration skill.

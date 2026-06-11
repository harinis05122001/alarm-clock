# Contributing

## Setup

```bash
git clone <repo>
cd alarm_clock
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
```

## Before every commit

```bash
make check   # ruff + mypy + pytest
```

Or individually:

```bash
make lint        # ruff check
make typecheck   # mypy
make test        # pytest
```

## Pre-commit hooks (recommended)

```bash
pip install pre-commit
pre-commit install
```

Hooks: ruff lint + format, trailing whitespace, YAML/TOML validation.

## Running the app locally

```bash
alarm add 07:30 --label "Test"
alarm list
alarm run
```

Use `ALARM_STORE_PATH=/tmp/dev.json alarm ...` to isolate from your
real alarm store during development.

## Adding a new command

1. Add a new `@cli.command()` in `alarm_clock/cli.py`
2. Accept the store via `@click.pass_context` → `ctx.obj["store"]`
3. Add tests in `tests/test_cli.py` using `CliRunner`
4. Document the command in `README.md`

## Coding standards

- Type annotations on all public functions (mypy enforced)
- No dead imports (ruff F401 enforced)
- `raise ... from exc` in except blocks (ruff B904 enforced)
- Tests for any new logic in `models.py` or `store.py`

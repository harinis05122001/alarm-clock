"""Click CLI entry-point.

Dependency injection: AlarmStore and ConfigStore are constructed once in the
root group and threaded through Click's context object (ctx.obj).  This means:

  1. Tests can pass isolated stores via --store-path / --config-path without
     monkey-patching.
  2. No module-level side-effects on import.
"""

from __future__ import annotations

import json as _json
import sys
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path

import click
from rich.align import Align
from rich.columns import Columns
from rich.console import Console
from rich.live import Live
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from alarm_clock.config import ConfigStore
from alarm_clock.models import Alarm, Repeat, _normalise_time, _parse_duration, _validate_time
from alarm_clock.notify import send as _notify
from alarm_clock.scheduler import Scheduler
from alarm_clock.sound import play_loop
from alarm_clock.store import AlarmStore

console = Console()


# ---------------------------------------------------------------------------
# Root group — builds the shared stores and injects them via ctx.obj
# ---------------------------------------------------------------------------


@click.group()
@click.option(
    "--store-path",
    envvar="ALARM_STORE_PATH",
    type=click.Path(dir_okay=False, path_type=Path),
    default=None,
    help="Override alarm storage file (default: ~/.alarm_clock/alarms.json).",
)
@click.option(
    "--config-path",
    envvar="ALARM_CONFIG_PATH",
    type=click.Path(dir_okay=False, path_type=Path),
    default=None,
    help="Override config file (default: ~/.alarm_clock/config.json).",
)
@click.pass_context
def cli(ctx: click.Context, store_path: Path | None, config_path: Path | None) -> None:
    """Alarm Clock — a Python CLI alarm manager."""
    ctx.ensure_object(dict)
    ctx.obj["store"] = AlarmStore(path=store_path)
    ctx.obj["config"] = ConfigStore(path=config_path)


# ---------------------------------------------------------------------------
# alarm add
# ---------------------------------------------------------------------------


@cli.command()
@click.argument("time", metavar="HH:MM or +DURATION")
@click.option("--label", "-l", default="", help="Human-readable label.")
@click.option(
    "--repeat",
    "-r",
    type=click.Choice([r.value for r in Repeat], case_sensitive=False),
    default=Repeat.DAILY.value,
    show_default=True,
    help="Repeat schedule.",
)
@click.pass_context
def add(ctx: click.Context, time: str, label: str, repeat: str) -> None:
    """Add an alarm at HH:MM (24-hour) or a relative time (+30m, +1h30m)."""
    store: AlarmStore = ctx.obj["store"]

    if time.startswith("+"):
        try:
            fire_at = datetime.now() + _parse_duration(time)
            time = f"{fire_at.hour:02d}:{fire_at.minute:02d}"
        except ValueError as exc:
            console.print(f"[red]Error:[/red] {exc}")
            sys.exit(1)

    try:
        alarm = Alarm.create(time, label=label, repeat=Repeat(repeat))
    except ValueError as exc:
        console.print(f"[red]Error:[/red] {exc}")
        sys.exit(1)

    store.save(alarm)

    mins = alarm.minutes_until(datetime.now())
    eta = f" — fires in [green]{_fmt_duration(mins)}[/green]" if mins is not None else ""
    console.print(
        f"[green]✓[/green] Alarm [bold]{alarm.id}[/bold] set for "
        f"[bold cyan]{alarm.display_time}[/bold cyan] "
        f"([yellow]{alarm.repeat.display()}[/yellow])"
        + (f" — {alarm.label}" if alarm.label else "")
        + eta
    )


# ---------------------------------------------------------------------------
# alarm list
# ---------------------------------------------------------------------------


@cli.command("list")
@click.option("--json", "as_json", is_flag=True, help="Output as JSON.")
@click.pass_context
def list_alarms(ctx: click.Context, as_json: bool) -> None:
    """List all alarms."""
    store: AlarmStore = ctx.obj["store"]
    alarms = store.all()

    if as_json:
        now = datetime.now()
        data = [
            {**a.to_dict(), "display_time": a.display_time, "minutes_until": a.minutes_until(now)}
            for a in alarms
        ]
        click.echo(_json.dumps(data, indent=2, default=str))
        return

    if not alarms:
        console.print("[dim]No alarms configured. Run 'alarm add HH:MM' to create one.[/dim]")
        return

    table = Table(title="Alarms", show_header=True, header_style="bold magenta")
    table.add_column("ID", style="cyan", no_wrap=True)
    table.add_column("Time", style="bold")
    table.add_column("Label")
    table.add_column("Repeat", style="yellow")
    table.add_column("Status")

    now = datetime.now()
    for alarm in sorted(alarms, key=lambda a: a.time):
        if alarm.enabled:
            mins = alarm.minutes_until(now)
            eta = f"in {_fmt_duration(mins)}" if mins is not None else ""
            status = f"[green]●  on[/green] [dim]({eta})[/dim]"
        else:
            status = "[red]○ off[/red]"
        table.add_row(
            alarm.id,
            alarm.display_time,
            alarm.label or "—",
            alarm.repeat.display(),
            status,
        )

    console.print(table)


# ---------------------------------------------------------------------------
# alarm edit
# ---------------------------------------------------------------------------


@cli.command()
@click.argument("alarm_id")
@click.option(
    "--time", "new_time", default=None, metavar="HH:MM or +DURATION", help="New alarm time."
)
@click.option("--label", "new_label", default=None, help="New label.")
@click.option(
    "--repeat",
    "new_repeat",
    default=None,
    type=click.Choice([r.value for r in Repeat], case_sensitive=False),
    help="New repeat schedule.",
)
@click.pass_context
def edit(
    ctx: click.Context,
    alarm_id: str,
    new_time: str | None,
    new_label: str | None,
    new_repeat: str | None,
) -> None:
    """Edit an alarm's time, label, or repeat schedule."""
    store: AlarmStore = ctx.obj["store"]

    if new_time is None and new_label is None and new_repeat is None:
        console.print("[red]Error:[/red] Provide at least one of --time, --label, --repeat.")
        sys.exit(1)

    def mutate(a: Alarm) -> None:
        if new_time is not None:
            if new_time.startswith("+"):
                delta = _parse_duration(new_time)
                fire_at = datetime.now() + delta
                a.time = f"{fire_at.hour:02d}:{fire_at.minute:02d}"
            else:
                _validate_time(new_time)
                a.time = _normalise_time(new_time)
        if new_label is not None:
            a.label = new_label
        if new_repeat is not None:
            a.repeat = Repeat(new_repeat)

    try:
        alarm = store.update(alarm_id, mutate)
    except ValueError as exc:
        console.print(f"[red]Error:[/red] {exc}")
        sys.exit(1)

    if alarm is None:
        console.print(f"[red]No alarm with ID '{alarm_id}'.[/red]")
        sys.exit(1)

    console.print(
        f"[green]✓[/green] Updated [bold]{alarm_id}[/bold]: "
        f"[bold cyan]{alarm.display_time}[/bold cyan] "
        f"([yellow]{alarm.repeat.display()}[/yellow])"
        + (f" — {alarm.label}" if alarm.label else "")
    )


# ---------------------------------------------------------------------------
# alarm delete
# ---------------------------------------------------------------------------


@cli.command()
@click.argument("alarm_id", required=False)
@click.option("--all", "delete_all", is_flag=True, help="Delete every alarm.")
@click.option("--yes", "-y", is_flag=True, help="Skip confirmation when using --all.")
@click.pass_context
def delete(ctx: click.Context, alarm_id: str | None, delete_all: bool, yes: bool) -> None:
    """Delete an alarm by ID, or all alarms with --all."""
    store: AlarmStore = ctx.obj["store"]

    if delete_all:
        alarms = store.all()
        if not alarms:
            console.print("[dim]No alarms to delete.[/dim]")
            return
        if not yes:
            click.confirm(f"Delete all {len(alarms)} alarm(s)?", abort=True)
        count = store.clear()
        console.print(f"[green]✓[/green] Deleted [bold]{count}[/bold] alarm(s).")
        return

    if not alarm_id:
        console.print("[red]Error:[/red] Provide an alarm ID or use --all.")
        sys.exit(1)

    if store.delete(alarm_id):
        console.print(f"[green]✓[/green] Deleted alarm [bold]{alarm_id}[/bold].")
    else:
        console.print(f"[red]No alarm with ID '{alarm_id}'.[/red]")
        sys.exit(1)


# ---------------------------------------------------------------------------
# alarm toggle
# ---------------------------------------------------------------------------


@cli.command()
@click.argument("alarm_id", required=False)
@click.option("--all", "toggle_all", is_flag=True, help="Toggle every alarm.")
@click.pass_context
def toggle(ctx: click.Context, alarm_id: str | None, toggle_all: bool) -> None:
    """Enable or disable an alarm by ID, or all alarms with --all."""
    store: AlarmStore = ctx.obj["store"]

    if toggle_all:
        count = store.toggle_all()
        if count == 0:
            console.print("[dim]No alarms to toggle.[/dim]")
            return
        for alarm in store.all():
            state = "[green]enabled[/green]" if alarm.enabled else "[red]disabled[/red]"
            label = f" — {alarm.label}" if alarm.label else ""
            console.print(f"  {alarm.id}  {alarm.display_time}{label} → {state}")
        console.print(f"\n[bold]{count}[/bold] alarm(s) toggled.")
        return

    if not alarm_id:
        console.print("[red]Error:[/red] Provide an alarm ID or use --all.")
        sys.exit(1)
    updated = store.update(alarm_id, lambda a: setattr(a, "enabled", not a.enabled))
    if updated is None:
        console.print(f"[red]No alarm with ID '{alarm_id}'.[/red]")
        sys.exit(1)
    state = "[green]enabled[/green]" if updated.enabled else "[red]disabled[/red]"
    console.print(f"Alarm [bold]{alarm_id}[/bold] is now {state}.")


# ---------------------------------------------------------------------------
# alarm next
# ---------------------------------------------------------------------------


@cli.command("next")
@click.option("--short", is_flag=True, help="Compact one-line output for shell prompts / PS1.")
@click.option("--json", "as_json", is_flag=True, help="Machine-readable JSON.")
@click.pass_context
def next_alarm(ctx: click.Context, short: bool, as_json: bool) -> None:
    """Show the next alarm to fire."""
    store: AlarmStore = ctx.obj["store"]
    now = datetime.now()
    enabled = [a for a in store.all() if a.enabled]

    if not enabled:
        if as_json:
            click.echo("{}")
        elif not short:
            console.print("[dim]No active alarms.[/dim]")
        return

    nearest = min(enabled, key=lambda a: a.minutes_until(now) or (24 * 60))
    mins = nearest.minutes_until(now)

    if as_json:
        data = {
            "id": nearest.id,
            "time": nearest.time,
            "display_time": nearest.display_time,
            "label": nearest.label,
            "repeat": nearest.repeat.value,
            "minutes_until": mins,
            "eta": _fmt_duration(mins),
        }
        click.echo(_json.dumps(data))
        return

    eta = _fmt_duration(mins)
    if short:
        label = f" {nearest.label}" if nearest.label else ""
        console.print(f"⏰ {nearest.display_time}{label} ({eta})")
    else:
        console.print(
            f"[bold cyan]{nearest.display_time}[/bold cyan]"
            + (f"  {nearest.label}" if nearest.label else "")
            + f"  [dim]in {eta}[/dim]"
            + f"  [yellow]{nearest.repeat.display()}[/yellow]"
        )


# ---------------------------------------------------------------------------
# alarm timer
# ---------------------------------------------------------------------------


@cli.command()
@click.argument("duration", metavar="DURATION")
@click.option("--label", "-l", default="", help="Timer label.")
@click.pass_context
def timer(ctx: click.Context, duration: str, label: str) -> None:
    """Start a countdown timer (e.g. alarm timer 25m 'Coffee break').

    Creates a one-time alarm at now + DURATION and shows a live countdown.
    Press Ctrl-C to cancel.  DURATION formats: 30m, 1h30m, 90s, 2h.
    """
    store: AlarmStore = ctx.obj["store"]
    config_store: ConfigStore = ctx.obj["config"]
    try:
        delta = _parse_duration(duration)
    except ValueError as exc:
        console.print(f"[red]Error:[/red] {exc}")
        sys.exit(1)

    fire_at = datetime.now() + delta
    time_str = f"{fire_at.hour:02d}:{fire_at.minute:02d}"
    alarm = Alarm.create(time_str, label=label or f"Timer ({duration})", repeat=Repeat.ONCE)
    store.save(alarm)

    total_mins = int(delta.total_seconds() // 60) or 1
    console.print(
        f"[green]✓[/green] Timer set for [bold cyan]{alarm.display_time}[/bold cyan] "
        f"[dim](in {_fmt_duration(total_mins)})[/dim]\n"
    )
    _run_countdown(alarm, fire_at, store, config_store)  # pragma: no cover


# ---------------------------------------------------------------------------
# alarm snooze
# ---------------------------------------------------------------------------


@cli.command()
@click.argument("alarm_id")
@click.option(
    "--minutes",
    "-m",
    default=None,
    type=int,
    help="Snooze duration (default: from config, initially 5).",
)
@click.pass_context
def snooze(ctx: click.Context, alarm_id: str, minutes: int | None) -> None:
    """Snooze an alarm — re-fires in N minutes as a one-time alarm."""
    store: AlarmStore = ctx.obj["store"]
    config_store: ConfigStore = ctx.obj["config"]
    snooze_mins = minutes if minutes is not None else config_store.load().snooze_minutes

    alarm = store.get(alarm_id)
    if alarm is None:
        console.print(f"[red]No alarm with ID '{alarm_id}'.[/red]")
        sys.exit(1)

    _snooze(alarm, store, minutes=snooze_mins)
    console.print(
        f"[yellow]Snoozed[/yellow] '[bold]{alarm.label or alarm.display_time}[/bold]' "
        f"for [bold]{snooze_mins}[/bold] minute(s)."
    )


# ---------------------------------------------------------------------------
# alarm run
# ---------------------------------------------------------------------------


@cli.command()
@click.pass_context
def run(ctx: click.Context) -> None:
    """Start the alarm monitor (blocking). Press Ctrl-C to quit."""
    store: AlarmStore = ctx.obj["store"]
    config_store: ConfigStore = ctx.obj["config"]
    scheduler = Scheduler(store)
    scheduler.start()
    console.print("[dim]Alarm monitor started. Press Ctrl-C to stop.[/dim]\n")

    try:
        _monitor_loop(store, scheduler, config_store)
    except KeyboardInterrupt:
        console.print("\n[dim]Alarm monitor stopped.[/dim]")
    finally:
        scheduler.stop()


# ---------------------------------------------------------------------------
# alarm config
# ---------------------------------------------------------------------------


@cli.group("config")
def config_grp() -> None:
    """View and update alarm clock settings."""


@config_grp.command("list")
@click.pass_context
def config_list(ctx: click.Context) -> None:
    """Show all settings."""
    config_store: ConfigStore = ctx.obj["config"]
    cfg = config_store.load()
    table = Table(show_header=True, header_style="bold magenta", box=None)
    table.add_column("Setting", style="cyan")
    table.add_column("Value", style="bold")
    table.add_column("Description", style="dim")
    for cli_key, (field_name, _, description) in ConfigStore.known_keys().items():
        table.add_row(cli_key, str(getattr(cfg, field_name)), description)
    console.print(table)


@config_grp.command("get")
@click.argument("key")
@click.pass_context
def config_get(ctx: click.Context, key: str) -> None:
    """Get a configuration value."""
    config_store: ConfigStore = ctx.obj["config"]
    known = ConfigStore.known_keys()
    if key not in known:
        console.print(f"[red]Unknown setting '{key}'.[/red]  Known: {', '.join(known)}")
        sys.exit(1)
    field_name, _, _ = known[key]
    value = getattr(config_store.load(), field_name)
    console.print(f"{key} = {value}")


@config_grp.command("set")
@click.argument("key")
@click.argument("value")
@click.pass_context
def config_set(ctx: click.Context, key: str, value: str) -> None:
    """Set a configuration value."""
    config_store: ConfigStore = ctx.obj["config"]
    known = ConfigStore.known_keys()
    if key not in known:
        console.print(f"[red]Unknown setting '{key}'.[/red]  Known: {', '.join(known)}")
        sys.exit(1)
    field_name, coerce, _ = known[key]
    try:
        typed = coerce(value)
    except (ValueError, TypeError):
        console.print(f"[red]Invalid value '{value}' for {key}.[/red]")
        sys.exit(1)
    cfg = config_store.load()
    setattr(cfg, field_name, typed)
    config_store.save(cfg)
    console.print(f"[green]✓[/green] {key} = {typed}")


# ---------------------------------------------------------------------------
# Display state machine
# ---------------------------------------------------------------------------


def _monitor_loop(
    store: AlarmStore, scheduler: Scheduler, config_store: ConfigStore
) -> None:  # pragma: no cover
    while True:
        fired = _watching(store, scheduler)
        if fired is None:
            return
        _handle_fired_alarm(fired, store, config_store)


def _watching(store: AlarmStore, scheduler: Scheduler) -> Alarm | None:  # pragma: no cover
    try:
        with Live(auto_refresh=False, console=console) as live:
            while True:
                live.update(_build_display(store))
                live.refresh()
                fired = scheduler.poll()
                if fired:
                    return fired
                time.sleep(1.0)
    except KeyboardInterrupt:
        return None


def _build_display(store: AlarmStore) -> Columns:  # pragma: no cover
    now = datetime.now()
    day = str(now.day)
    clock_panel = Panel(
        Align.center(
            Text.assemble(
                Text(now.strftime("%H:%M:%S"), style="bold white"),
                Text(f"\n{now.strftime('%A, %B')} {day} {now.year}", style="dim"),
            )
        ),
        title="[bold cyan]Alarm Clock[/bold cyan]",
        border_style="cyan",
        padding=(1, 4),
    )

    enabled = [a for a in store.all() if a.enabled]
    if not enabled:
        alarm_panel = Panel(
            "[dim]No active alarms.\nRun 'alarm add HH:MM' in another terminal.[/dim]",
            title="Alarms",
            border_style="dim",
        )
    else:
        table = Table(show_header=True, box=None, padding=(0, 1))
        table.add_column("Time", style="bold cyan")
        table.add_column("Label")
        table.add_column("Repeat", style="yellow")
        table.add_column("In", style="green")

        for alarm in sorted(enabled, key=lambda a: a.minutes_until(now) or 0):
            mins = alarm.minutes_until(now)
            table.add_row(
                alarm.display_time,
                alarm.label or "—",
                alarm.repeat.display(),
                _fmt_duration(mins) if mins is not None else "—",
            )
        alarm_panel = Panel(table, title="[bold]Active Alarms[/bold]", border_style="green")

    return Columns([clock_panel, alarm_panel], equal=True)


def _handle_fired_alarm(  # pragma: no cover
    alarm: Alarm, store: AlarmStore, config_store: ConfigStore | None = None
) -> None:
    snooze_mins = config_store.load().snooze_minutes if config_store else 5

    _notify(
        title="⏰ Alarm",
        body=f"{alarm.display_time}" + (f" — {alarm.label}" if alarm.label else ""),
    )

    stop_sound = threading.Event()
    threading.Thread(target=play_loop, args=(stop_sound,), daemon=True).start()

    console.print()
    console.print(
        Panel(
            Align.center(
                Text.assemble(
                    Text("\U0001f514  ALARM  \U0001f514\n\n", style="bold red"),
                    Text(alarm.display_time + "\n", style="bold white"),
                    Text(alarm.label or "", style="italic"),
                )
            ),
            border_style="red",
            padding=(1, 6),
        )
    )
    console.print(
        f"[dim]Press [bold]Enter[/bold] to dismiss  •  "
        f"[bold]s + Enter[/bold] to snooze {snooze_mins} min.[/dim]"
    )

    try:
        response = input().strip().lower()
    except (EOFError, KeyboardInterrupt):
        response = ""
    finally:
        stop_sound.set()

    if response == "s":
        _snooze(alarm, store, minutes=snooze_mins)
        console.print(f"[yellow]Snoozed for {snooze_mins} minutes.[/yellow]")
    else:
        console.print("[green]Alarm dismissed.[/green]")
    console.print()


def _run_countdown(  # pragma: no cover
    alarm: Alarm, fire_at: datetime, store: AlarmStore, config_store: ConfigStore | None = None
) -> None:
    scheduler = Scheduler(store)
    scheduler.start()
    fired_alarm: Alarm | None = None
    try:
        with Live(auto_refresh=False, console=console) as live:
            while True:
                remaining = fire_at - datetime.now()
                secs = max(0, int(remaining.total_seconds()))
                hh, rem = divmod(secs, 3600)
                mm, ss = divmod(rem, 60)
                countdown = f"{hh:02d}:{mm:02d}:{ss:02d}" if hh else f"{mm:02d}:{ss:02d}"

                live.update(
                    Panel(
                        Align.center(
                            Text.assemble(
                                Text("⏱  TIMER  ⏱\n\n", style="bold yellow"),
                                Text(countdown + "\n", style="bold white"),
                                Text(alarm.label, style="italic dim"),
                            )
                        ),
                        border_style="yellow",
                        padding=(1, 6),
                        title="[bold yellow]Countdown[/bold yellow]",
                    )
                )
                live.refresh()

                candidate = scheduler.poll()
                if candidate:
                    fired_alarm = candidate
                    break
                if secs == 0:
                    break
                time.sleep(1.0)
    except KeyboardInterrupt:
        store.delete(alarm.id)
        console.print("\n[dim]Timer cancelled.[/dim]")
        return
    finally:
        scheduler.stop()

    _handle_fired_alarm(fired_alarm or alarm, store, config_store)


# ---------------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------------


def _snooze(alarm: Alarm, store: AlarmStore, minutes: int = 5) -> None:
    snooze_at = datetime.now() + timedelta(minutes=minutes)
    store.save(
        Alarm.create(
            f"{snooze_at.hour:02d}:{snooze_at.minute:02d}",
            label=f"Snooze: {alarm.label or alarm.display_time}",
            repeat=Repeat.ONCE,
        )
    )


def _fmt_duration(minutes: int | None) -> str:
    if minutes is None or minutes == 0:
        return "now"
    h, m = divmod(minutes, 60)
    return f"{h}h {m}m" if h else f"{m}m"

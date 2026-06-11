"""Cross-platform alarm sound with graceful fallback to terminal bell.

Probe order per platform:
  macOS  → afplay (built-in, no deps)
  Linux  → paplay → aplay → beep → terminal bell
  Windows → winsound → terminal bell
"""

from __future__ import annotations

import subprocess
import sys
import threading


def play_once() -> None:
    """Play the alarm sound exactly once."""
    if sys.platform == "darwin":
        _macos_beep()
    elif sys.platform.startswith("linux"):
        _linux_beep()
    elif sys.platform == "win32":
        _windows_beep()
    else:
        _terminal_bell()


def play_loop(stop_event: threading.Event, interval: float = 1.5) -> None:
    """Play alarm sound repeatedly until stop_event is set."""
    while not stop_event.is_set():
        play_once()
        stop_event.wait(interval)


# ------------------------------------------------------------------
# Platform implementations — each falls back to terminal bell
# ------------------------------------------------------------------


def _macos_beep() -> None:
    for snd in (
        "/System/Library/Sounds/Glass.aiff",
        "/System/Library/Sounds/Ping.aiff",
        "/System/Library/Sounds/Sosumi.aiff",
    ):
        try:
            subprocess.run(
                ["afplay", snd],
                check=False,
                timeout=5,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            return
        except (FileNotFoundError, subprocess.TimeoutExpired):
            continue
    _terminal_bell()


def _linux_beep() -> None:
    candidates = [
        ["paplay", "/usr/share/sounds/freedesktop/stereo/alarm-clock-elapsed.oga"],
        ["paplay", "/usr/share/sounds/freedesktop/stereo/bell.oga"],
        ["aplay", "-q", "/usr/share/sounds/alsa/Front_Center.wav"],
        ["beep"],
    ]
    for cmd in candidates:
        try:
            subprocess.run(
                cmd,
                check=False,
                timeout=5,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            return
        except (FileNotFoundError, subprocess.TimeoutExpired):
            continue
    _terminal_bell()


def _windows_beep() -> None:
    # importlib.import_module avoids mypy attribute-resolution errors for
    # winsound, which only exists on Windows and has no cross-platform stubs.
    try:
        import importlib

        winsound = importlib.import_module("winsound")
        winsound.MessageBeep(winsound.MB_ICONEXCLAMATION)
    except Exception:
        _terminal_bell()


def _terminal_bell() -> None:
    print("\a", end="", flush=True)

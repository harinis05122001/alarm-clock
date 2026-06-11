"""Cross-platform desktop notifications.

Each platform implementation is best-effort: failures are silently swallowed
so a missing notification daemon never crashes the alarm clock.
"""

from __future__ import annotations

import subprocess
import sys


def send(title: str, body: str) -> None:
    """Send a desktop notification.  Silent on any failure."""
    if sys.platform == "darwin":
        _macos(title, body)
    elif sys.platform.startswith("linux"):
        _linux(title, body)
    elif sys.platform == "win32":
        _windows(title, body)


def _macos(title: str, body: str) -> None:
    # Escape double-quotes inside title/body to avoid osascript injection.
    t = title.replace('"', '\\"')
    b = body.replace('"', '\\"')
    script = f'display notification "{b}" with title "{t}" sound name "Glass"'
    try:
        subprocess.run(
            ["osascript", "-e", script],
            check=False,
            timeout=5,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except (FileNotFoundError, subprocess.TimeoutExpired, OSError):
        pass


def _linux(title: str, body: str) -> None:
    for cmd in (
        ["notify-send", "--urgency=critical", "--expire-time=10000", title, body],
        ["dunstify", "--urgency=critical", title, body],
    ):
        try:
            subprocess.run(
                cmd,
                check=False,
                timeout=5,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            return
        except (FileNotFoundError, subprocess.TimeoutExpired, OSError):
            continue


def _windows(title: str, body: str) -> None:
    try:
        import importlib

        plyer = importlib.import_module("plyer")
        plyer.notification.notify(title=title, message=body, timeout=10)
    except Exception:
        pass

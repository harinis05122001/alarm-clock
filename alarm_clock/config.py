"""User configuration stored at ~/.alarm_clock/config.json."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from pathlib import Path

_DEFAULT_PATH = Path.home() / ".alarm_clock" / "config.json"

_SETTINGS: dict[str, tuple[str, type, str]] = {
    "snooze-minutes": ("snooze_minutes", int, "Default snooze duration in minutes."),
}


@dataclass
class Config:
    snooze_minutes: int = 5


class ConfigStore:
    def __init__(self, path: Path | None = None) -> None:
        self._path = path or _DEFAULT_PATH
        self._path.parent.mkdir(parents=True, exist_ok=True)

    def load(self) -> Config:
        if not self._path.exists():
            return Config()
        try:
            data = json.loads(self._path.read_text())
            valid = set(Config.__dataclass_fields__)
            return Config(**{k: v for k, v in data.items() if k in valid})
        except Exception:
            return Config()

    def save(self, config: Config) -> None:
        tmp = self._path.with_suffix(".tmp")
        tmp.write_text(json.dumps(asdict(config), indent=2))
        tmp.replace(self._path)

    @staticmethod
    def known_keys() -> dict[str, tuple[str, type, str]]:
        """Return {cli-key: (field_name, type, description)}."""
        return _SETTINGS

# Per-server settings from /setup. .env has the defaults, this only keeps what a server changed.

import json
import logging
import os
from dataclasses import dataclass, fields, replace
from pathlib import Path

log = logging.getLogger(__name__)

FEATURES = {"commands": "?commands", "auto_reply": "auto-answers", "dlc": "/dlc"}
MAX_CHANNELS = 25


@dataclass(frozen=True)
class GuildSettings:
    channels: frozenset[int]  # auto-answer channels
    min_score: float
    answer_cooldown: float  # per channel
    user_cooldown: float
    commands: bool = True
    auto_reply: bool = True
    dlc: bool = True


_FIELDS = {f.name for f in fields(GuildSettings)}
_RANGES = {"min_score": (0.1, 1.0), "answer_cooldown": (0, 86400), "user_cooldown": (0, 86400)}


def _check(values: dict) -> dict:
    # the file is ours, but don't trust it after someone hand-edits it
    clean = {}
    for key, value in values.items():
        if key == "channels":
            if not isinstance(value, list) or not all(isinstance(c, int) and not isinstance(c, bool) for c in value):
                raise ValueError(f"bad {key}")
            clean[key] = frozenset(value)
        elif key in _RANGES:
            low, high = _RANGES[key]
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not low <= value <= high:
                raise ValueError(f"bad {key}")
            clean[key] = value
        elif key in _FIELDS:
            if not isinstance(value, bool):
                raise ValueError(f"bad {key}")
            clean[key] = value
    return clean


class SettingsStore:
    def __init__(self, path: Path, defaults: GuildSettings):
        self.defaults = defaults
        self._path = path
        self._changed: dict[int, dict] = {}

    def load(self) -> None:
        try:
            data = json.loads(self._path.read_text(encoding="utf-8"))
            changed = {}
            for guild, values in data["guilds"].items():
                changed[int(guild)] = _check(values)
            self._changed = changed
        except FileNotFoundError:
            pass
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
            log.error("Ignoring unreadable settings %s: %s", self._path, exc)
        else:
            log.info("Loaded settings for %d servers", len(self._changed))

    def get(self, guild_id: int | None) -> GuildSettings:
        return replace(self.defaults, **self._changed.get(guild_id, {}))

    def changed(self, guild_id: int) -> set[str]:
        return set(self._changed.get(guild_id, {}))

    def update(self, guild_id: int, **values) -> GuildSettings:
        self._changed.setdefault(guild_id, {}).update(values)
        self._save()
        return self.get(guild_id)

    def reset(self, guild_id: int) -> GuildSettings:
        self._changed.pop(guild_id, None)
        self._save()
        return self.get(guild_id)

    def _save(self) -> None:
        guilds = {str(g): {k: sorted(v) if k == "channels" else v for k, v in values.items()}
                  for g, values in self._changed.items() if values}
        tmp = self._path.with_suffix(".tmp")
        try:
            tmp.write_text(json.dumps({"guilds": guilds}), encoding="utf-8")
            os.replace(tmp, self._path)
        except OSError as exc:
            log.error("Could not save settings %s: %s", self._path, exc)

"""Local UI preferences stored outside config.yaml."""

from __future__ import annotations

import json
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field


class Preferences(BaseModel):
    model_config = ConfigDict(extra="forbid")

    default_statuses: list[str] = Field(default_factory=lambda: ["previewed", "queued"])
    min_score: float | None = None
    notification_preset: str = "redacted"  # title-only | redacted | full


def preferences_path(data_dir: str | Path) -> Path:
    return Path(data_dir).expanduser() / "preferences.json"


def load_preferences(data_dir: str | Path) -> Preferences:
    path = preferences_path(data_dir)
    if not path.exists():
        return Preferences()
    return Preferences.model_validate_json(path.read_text(encoding="utf-8"))


def save_preferences(data_dir: str | Path, preferences: Preferences) -> Preferences:
    path = preferences_path(data_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(preferences.model_dump(), ensure_ascii=False, indent=2), encoding="utf-8")
    try:
        path.chmod(0o600)
    except OSError:
        pass
    return preferences

"""Persist per-camera settings (currently resolution) across launches.

Settings live in a small JSON file, by default
``$XDG_CONFIG_HOME/multitrack-video/settings.json`` (falling back to
``~/.config/multitrack-video/settings.json``). The format is::

    {"resolutions": {"<camera name>": "<width>x<height>"}}
"""
from __future__ import annotations

import json
import os
from pathlib import Path

from .models import Resolution


def default_settings_path() -> Path:
    base = os.environ.get("XDG_CONFIG_HOME")
    root = Path(base) if base else Path.home() / ".config"
    return root / "multitrack-video" / "settings.json"


def parse_resolution(text: str) -> Resolution | None:
    parts = text.lower().split("x")
    if len(parts) != 2:
        return None
    try:
        width, height = int(parts[0]), int(parts[1])
    except ValueError:
        return None
    if width <= 0 or height <= 0:
        return None
    return Resolution(width, height)


def load_resolutions(path: Path) -> dict[str, Resolution]:
    try:
        raw = json.loads(Path(path).read_text())
    except (OSError, json.JSONDecodeError):
        return {}
    resolutions = raw.get("resolutions") if isinstance(raw, dict) else None
    if not isinstance(resolutions, dict):
        return {}
    result: dict[str, Resolution] = {}
    for name, value in resolutions.items():
        if isinstance(value, str):
            res = parse_resolution(value)
            if res is not None:
                result[name] = res
    return result


def save_resolution(
    path: Path, camera_name: str, resolution: Resolution | None
) -> None:
    """Persist (or, when ``resolution`` is None, clear) one camera's resolution."""
    path = Path(path)
    current = load_resolutions(path)
    if resolution is None:
        current.pop(camera_name, None)
    else:
        current[camera_name] = resolution
    path.parent.mkdir(parents=True, exist_ok=True)
    data = {"resolutions": {name: str(res) for name, res in sorted(current.items())}}
    path.write_text(json.dumps(data, indent=2) + "\n")

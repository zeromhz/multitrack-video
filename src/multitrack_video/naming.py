from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path

_UNSAFE = re.compile(r"[^A-Za-z0-9._-]+")


def sanitize_name(name: str) -> str:
    cleaned = _UNSAFE.sub("_", name).strip("_")
    return cleaned or "camera"


def output_path(directory: Path, camera_name: str, now: datetime) -> Path:
    stamp = now.strftime("%Y%m%d-%H%M%S")
    return directory / f"{sanitize_name(camera_name)}_{stamp}.mov"

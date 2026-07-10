from datetime import datetime
from pathlib import Path

from multitrack_video.naming import sanitize_name, output_path


def test_sanitize_replaces_unsafe_chars():
    assert sanitize_name("Logitech BRIO / 4K") == "Logitech_BRIO_4K"


def test_sanitize_collapses_and_trims():
    assert sanitize_name("  **weird**  ") == "weird"


def test_sanitize_empty_falls_back():
    assert sanitize_name("///") == "camera"


def test_output_path_format():
    now = datetime(2026, 7, 9, 14, 5, 30)
    p = output_path(Path("/rec"), "FaceTime HD Camera", now)
    assert p == Path("/rec/FaceTime_HD_Camera_20260709-140530.mov")

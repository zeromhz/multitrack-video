from multitrack_video.models import Resolution
from multitrack_video.settings_store import (
    default_settings_path,
    parse_resolution,
    load_resolutions,
    save_resolution,
)


def test_parse_resolution_valid():
    assert parse_resolution("1920x1080") == Resolution(1920, 1080)


def test_parse_resolution_invalid():
    assert parse_resolution("bad") is None
    assert parse_resolution("0x0") is None
    assert parse_resolution("100x") is None


def test_load_missing_file_returns_empty(tmp_path):
    assert load_resolutions(tmp_path / "nope.json") == {}


def test_load_ignores_malformed_json(tmp_path):
    p = tmp_path / "s.json"
    p.write_text("{ not json")
    assert load_resolutions(p) == {}


def test_save_and_load_roundtrip(tmp_path):
    p = tmp_path / "cfg" / "settings.json"  # parent dir created on save
    save_resolution(p, "Cam A", Resolution(1280, 720))
    assert load_resolutions(p) == {"Cam A": Resolution(1280, 720)}


def test_save_updates_existing_and_keeps_others(tmp_path):
    p = tmp_path / "s.json"
    save_resolution(p, "Cam A", Resolution(1280, 720))
    save_resolution(p, "Cam B", Resolution(640, 480))
    save_resolution(p, "Cam A", Resolution(1920, 1080))
    assert load_resolutions(p) == {
        "Cam A": Resolution(1920, 1080),
        "Cam B": Resolution(640, 480),
    }


def test_save_none_removes_entry(tmp_path):
    p = tmp_path / "s.json"
    save_resolution(p, "Cam A", Resolution(1280, 720))
    save_resolution(p, "Cam A", None)
    assert load_resolutions(p) == {}


def test_load_skips_malformed_entries(tmp_path):
    p = tmp_path / "s.json"
    p.write_text('{"resolutions": {"Cam A": "not-a-res", "Cam B": "640x480"}}')
    assert load_resolutions(p) == {"Cam B": Resolution(640, 480)}


def test_default_path_respects_xdg(monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    assert default_settings_path() == tmp_path / "multitrack-video" / "settings.json"


def test_default_path_falls_back_to_home_config(monkeypatch):
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    from pathlib import Path

    expected = Path.home() / ".config" / "multitrack-video" / "settings.json"
    assert default_settings_path() == expected

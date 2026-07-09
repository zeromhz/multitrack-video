from multitrack_video.models import CameraState, Resolution
from multitrack_video.settings_screen import resolution_options


def test_resolution_options_includes_default_first():
    cam = CameraState(name="Cam", supported_modes=[Resolution(640, 480), Resolution(1280, 720)])
    options = resolution_options(cam)
    assert options[0] == ("Default (camera native)", None)
    assert ("1280x720", Resolution(1280, 720)) in options


def test_resolution_options_empty_modes():
    cam = CameraState(name="Cam")
    options = resolution_options(cam)
    assert options == [("Default (camera native)", None)]


def test_status_label_disabled_overrides_status():
    from multitrack_video.app import status_label

    cam = CameraState(name="Cam", enabled=False, status=RecordingStatus.IDLE)
    assert status_label(cam) == "disabled"


def test_status_label_enabled_uses_recording_status():
    from multitrack_video.app import status_label
    from multitrack_video.models import RecordingStatus as RS

    assert status_label(CameraState(name="Cam", status=RS.IDLE)) == "idle"
    assert "REC" in status_label(CameraState(name="Cam", status=RS.RECORDING))


import asyncio
import sys
from pathlib import Path

import pytest

from multitrack_video.app import MultitrackApp
from multitrack_video.models import RecordingStatus
from tests.conftest import FakeBackend

FAKE = str(Path(__file__).parent / "fake_ffmpeg.py")


def make_app(tmp_path):
    app = MultitrackApp(output_dir=tmp_path / "recordings", backend=FakeBackend())
    app.manager_ffmpeg_bin = [sys.executable, FAKE]
    return app


async def test_app_title(tmp_path):
    app = make_app(tmp_path)
    async with app.run_test():
        assert app.title == "Multitrack Video Recorder"


async def test_app_populates_camera_rows(tmp_path):
    app = make_app(tmp_path)
    async with app.run_test() as pilot:
        await asyncio.sleep(0.1)  # allow one monitor poll
        assert "Cam A" in app.manager.cameras
        assert "Cam B" in app.manager.cameras


async def test_app_start_key_records_selected(tmp_path):
    app = make_app(tmp_path)
    async with app.run_test() as pilot:
        await asyncio.sleep(0.1)
        app.selected_camera = "Cam A"
        await pilot.press("s")
        await asyncio.sleep(0.1)
        assert app.manager.cameras["Cam A"].status is RecordingStatus.RECORDING
        await pilot.press("x")
        await asyncio.sleep(0.1)
        assert app.manager.cameras["Cam A"].status is RecordingStatus.IDLE


from multitrack_video.app import looks_like_permission_error


def test_permission_error_detection():
    assert looks_like_permission_error("Camera access was denied by the user")
    assert looks_like_permission_error("Operation not permitted")
    assert not looks_like_permission_error("Input/output error (device busy)")


async def test_selection_survives_table_refresh(tmp_path):
    app = make_app(tmp_path)
    async with app.run_test() as pilot:
        await asyncio.sleep(0.1)
        await pilot.press("down")     # select the 2nd camera (Cam B)
        await asyncio.sleep(0.7)       # wait past a 0.5s refresh cycle
        assert app.selected_camera == "Cam B"
        await pilot.press("s")
        await asyncio.sleep(0.1)
        assert app.manager.cameras["Cam B"].status is RecordingStatus.RECORDING
        assert app.manager.cameras["Cam A"].status is RecordingStatus.IDLE
        await pilot.press("x")
        await asyncio.sleep(0.1)


async def test_app_watchdog_surfaces_stalled_recording(tmp_path, monkeypatch):
    monkeypatch.setenv("FAKE_FFMPEG_STALL", "1")  # capture produces no file
    app = make_app(tmp_path)
    app.watchdog_grace = 0.0
    app.watchdog_interval = 0.05
    async with app.run_test() as pilot:
        await asyncio.sleep(0.1)
        app.selected_camera = "Cam A"
        await pilot.press("s")
        await asyncio.sleep(0.3)  # let the watchdog worker run a few times
        assert app.manager.cameras["Cam A"].status is RecordingStatus.ERROR
        assert "Camera access" in app.manager.cameras["Cam A"].last_error

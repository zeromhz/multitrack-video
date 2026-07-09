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

import asyncio
import sys
from pathlib import Path

import pytest

from multitrack_video.manager import RecordingManager
from multitrack_video.models import RecordingStatus, Resolution
from tests.conftest import FakeBackend

FAKE = str(Path(__file__).parent / "fake_ffmpeg.py")


def make_manager(tmp_path, backend=None):
    return RecordingManager(
        backend or FakeBackend(),
        output_dir=tmp_path / "recordings",
        ffmpeg_bin=[sys.executable, FAKE],
    )


async def test_add_camera_creates_idle_state(tmp_path):
    mgr = make_manager(tmp_path)
    mgr.add_camera("Cam A")
    assert mgr.cameras["Cam A"].status is RecordingStatus.IDLE


async def test_start_and_stop_camera(tmp_path):
    mgr = make_manager(tmp_path)
    mgr.add_camera("Cam A")
    await mgr.start_camera("Cam A")
    assert mgr.cameras["Cam A"].status is RecordingStatus.RECORDING
    await asyncio.sleep(0.1)
    await mgr.stop_camera("Cam A")
    assert mgr.cameras["Cam A"].status is RecordingStatus.IDLE
    assert Path(mgr.cameras["Cam A"].last_output).exists()


async def test_disabled_camera_does_not_start(tmp_path):
    mgr = make_manager(tmp_path)
    mgr.add_camera("Cam A")
    mgr.toggle_enabled("Cam A")
    assert mgr.cameras["Cam A"].enabled is False
    await mgr.start_camera("Cam A")
    assert mgr.cameras["Cam A"].status is RecordingStatus.IDLE


async def test_disabling_recording_camera_stops_it(tmp_path):
    mgr = make_manager(tmp_path)
    mgr.add_camera("Cam A")
    await mgr.start_camera("Cam A")
    await asyncio.sleep(0.05)
    mgr.toggle_enabled("Cam A")
    await asyncio.sleep(0.1)
    assert mgr.cameras["Cam A"].status is RecordingStatus.IDLE


async def test_remove_recording_camera_marks_disconnected(tmp_path):
    mgr = make_manager(tmp_path)
    mgr.add_camera("Cam A")
    await mgr.start_camera("Cam A")
    await asyncio.sleep(0.05)
    mgr.remove_camera("Cam A")
    await asyncio.sleep(0.1)
    assert mgr.cameras["Cam A"].status is RecordingStatus.DISCONNECTED
    assert Path(mgr.cameras["Cam A"].last_output).exists()


async def test_remove_idle_camera_drops_it(tmp_path):
    mgr = make_manager(tmp_path)
    mgr.add_camera("Cam A")
    mgr.remove_camera("Cam A")
    assert "Cam A" not in mgr.cameras


async def test_load_modes_populates_supported(tmp_path):
    mgr = make_manager(tmp_path)
    mgr.add_camera("Cam A")
    await mgr.load_modes("Cam A")
    assert Resolution(1280, 720) in mgr.cameras["Cam A"].supported_modes

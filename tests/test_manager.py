import asyncio
import sys
from pathlib import Path

import pytest

from multitrack_video.manager import RecordingManager
from multitrack_video.models import RecordingStatus, Resolution
from tests.conftest import FakeBackend, wait_until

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
    out = Path(mgr.cameras["Cam A"].last_output)
    assert await wait_until(out.exists)
    await mgr.stop_camera("Cam A")
    assert mgr.cameras["Cam A"].status is RecordingStatus.IDLE
    assert out.exists()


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
    mgr.toggle_enabled("Cam A")  # disabling a recording camera stops it (in background)
    assert await wait_until(
        lambda: mgr.cameras["Cam A"].status is RecordingStatus.IDLE
    )


async def test_remove_recording_camera_marks_disconnected(tmp_path):
    mgr = make_manager(tmp_path)
    mgr.add_camera("Cam A")
    await mgr.start_camera("Cam A")
    out = Path(mgr.cameras["Cam A"].last_output)
    assert await wait_until(out.exists)  # ensure it actually recorded before unplug
    mgr.remove_camera("Cam A")  # sets DISCONNECTED synchronously
    assert mgr.cameras["Cam A"].status is RecordingStatus.DISCONNECTED
    assert out.exists()
    # Let the background stop finish so the subprocess is reaped before teardown.
    assert await wait_until(lambda: "Cam A" not in mgr._recorders)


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


class DelayedBackend(FakeBackend):
    """FakeBackend whose list_devices blocks, to force await interleavings."""

    def __init__(self, delay: float = 0.1, **kwargs):
        super().__init__(**kwargs)
        self._delay = delay

    def list_devices(self):
        import time
        time.sleep(self._delay)
        return super().list_devices()


async def test_remove_during_start_leaves_no_orphan(tmp_path):
    mgr = make_manager(tmp_path, DelayedBackend(delay=0.1))
    mgr.add_camera("Cam A")
    task = asyncio.create_task(mgr.start_camera("Cam A"))
    await asyncio.sleep(0.03)          # start_camera now blocked in list_devices
    mgr.remove_camera("Cam A")         # idle camera -> dropped
    await task
    await asyncio.sleep(0.05)
    assert "Cam A" not in mgr.cameras
    assert "Cam A" not in mgr._recorders   # no orphaned recorder
    assert "Cam A" not in mgr._watchers


async def test_disconnect_after_crash_marks_disconnected(tmp_path, monkeypatch):
    monkeypatch.setenv("FAKE_FFMPEG_FAIL", "1")
    mgr = make_manager(tmp_path)
    mgr.add_camera("Cam A")
    await mgr.start_camera("Cam A")
    # ffmpeg fails immediately; the background _watch task sets ERROR.
    assert await wait_until(
        lambda: mgr.cameras["Cam A"].status is RecordingStatus.ERROR
    )
    mgr.remove_camera("Cam A")         # disconnect noticed late by the monitor
    assert mgr.cameras["Cam A"].status is RecordingStatus.DISCONNECTED
    assert "Cam A" in mgr.cameras


async def test_stop_all_stops_every_recorder(tmp_path):
    mgr = make_manager(tmp_path)
    mgr.add_camera("Cam A")
    mgr.add_camera("Cam B")
    await mgr.start_camera("Cam A")
    await mgr.start_camera("Cam B")
    await asyncio.sleep(0.05)
    await mgr.stop_all()
    assert mgr.cameras["Cam A"].status is RecordingStatus.IDLE
    assert mgr.cameras["Cam B"].status is RecordingStatus.IDLE
    assert mgr._recorders == {}


async def test_watchdog_flags_stalled_recording(tmp_path, monkeypatch):
    monkeypatch.setenv("FAKE_FFMPEG_STALL", "1")  # ffmpeg produces no output file
    mgr = make_manager(tmp_path)
    mgr.add_camera("Cam A")
    await mgr.start_camera("Cam A")
    assert mgr.cameras["Cam A"].status is RecordingStatus.RECORDING
    await asyncio.sleep(0.05)
    await mgr.check_stalls(grace=0.0)  # grace 0 -> flag immediately since nothing grew
    assert mgr.cameras["Cam A"].status is RecordingStatus.ERROR
    assert "Camera access" in mgr.cameras["Cam A"].last_error
    assert "Cam A" not in mgr._recorders


async def test_watchdog_ignores_healthy_recording(tmp_path):
    mgr = make_manager(tmp_path)
    mgr.add_camera("Cam A")
    await mgr.start_camera("Cam A")
    out = Path(mgr.cameras["Cam A"].last_output)
    assert await wait_until(lambda: out.exists() and out.stat().st_size > 0)
    await mgr.check_stalls(grace=0.0)
    assert mgr.cameras["Cam A"].status is RecordingStatus.RECORDING
    await mgr.stop_camera("Cam A")


async def test_watchdog_ignores_recent_recording_within_grace(tmp_path, monkeypatch):
    monkeypatch.setenv("FAKE_FFMPEG_STALL", "1")
    mgr = make_manager(tmp_path)
    mgr.add_camera("Cam A")
    await mgr.start_camera("Cam A")
    # Even though nothing is being written, a generous grace must not flag it yet.
    await mgr.check_stalls(grace=3.0)
    assert mgr.cameras["Cam A"].status is RecordingStatus.RECORDING
    await mgr.stop_camera("Cam A")


async def test_start_all_records_into_a_session_folder(tmp_path):
    mgr = make_manager(tmp_path)
    mgr.add_camera("Cam A")
    mgr.add_camera("Cam B")
    await mgr.start_all()
    out_a = Path(mgr.cameras["Cam A"].last_output)
    out_b = Path(mgr.cameras["Cam B"].last_output)
    # Both recordings live in the same session_* subfolder of recordings/.
    assert out_a.parent == out_b.parent
    assert out_a.parent.name.startswith("session_")
    assert out_a.parent.parent == (tmp_path / "recordings")
    assert out_a.parent.is_dir()
    await mgr.stop_all()


async def test_individual_start_during_session_uses_session_folder(tmp_path):
    mgr = make_manager(tmp_path)
    mgr.add_camera("Cam A")
    mgr.add_camera("Cam B")
    await mgr.start_all()
    session = Path(mgr.cameras["Cam A"].last_output).parent
    await mgr.stop_camera("Cam B")  # individual stop does not end the session
    await mgr.start_camera("Cam B")  # ... and an individual restart stays in it
    assert Path(mgr.cameras["Cam B"].last_output).parent == session
    await mgr.stop_all()


async def test_session_ends_on_stop_all(tmp_path):
    mgr = make_manager(tmp_path)
    mgr.add_camera("Cam A")
    await mgr.start_all()
    await mgr.stop_all()
    # After stop_all, a new individual recording returns to the base folder.
    await mgr.start_camera("Cam A")
    assert Path(mgr.cameras["Cam A"].last_output).parent == (tmp_path / "recordings")
    await mgr.stop_camera("Cam A")


async def test_individual_start_without_session_uses_base_folder(tmp_path):
    mgr = make_manager(tmp_path)
    mgr.add_camera("Cam A")
    await mgr.start_camera("Cam A")
    assert Path(mgr.cameras["Cam A"].last_output).parent == (tmp_path / "recordings")
    await mgr.stop_camera("Cam A")


async def test_watchdog_ignores_recording_that_stops_growing(tmp_path, monkeypatch):
    # Regression: a real recording writes data then plateaus between buffered
    # flushes. Once the file has ANY output the recording is proven alive and
    # must never be flagged, even across many checks with zero grace.
    monkeypatch.setenv("FAKE_FFMPEG_HEADER_ONLY", "1")
    mgr = make_manager(tmp_path)
    mgr.add_camera("Cam A")
    await mgr.start_camera("Cam A")
    out = Path(mgr.cameras["Cam A"].last_output)
    assert await wait_until(lambda: out.exists() and out.stat().st_size > 0)
    for _ in range(3):
        await mgr.check_stalls(grace=0.0)
    assert mgr.cameras["Cam A"].status is RecordingStatus.RECORDING
    await mgr.stop_camera("Cam A")

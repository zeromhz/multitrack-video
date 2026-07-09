from multitrack_video.models import Device, DeviceKind
from multitrack_video.monitor import disambiguate, camera_names, diff_cameras


def _v(name, index):
    return Device(name=name, index=index, kind=DeviceKind.VIDEO)


def test_disambiguate_unique_names_unchanged():
    devices = [_v("A", 0), _v("B", 1)]
    assert [name for name, _ in disambiguate(devices)] == ["A", "B"]


def test_disambiguate_duplicate_names_get_suffix():
    devices = [_v("Cam", 0), _v("Cam", 1)]
    assert [name for name, _ in disambiguate(devices)] == ["Cam #1", "Cam #2"]


def test_camera_names_filters_video_only():
    devices = [_v("A", 0), Device("Mic", 0, DeviceKind.AUDIO)]
    assert camera_names(devices) == ["A"]


def test_diff_cameras_added_and_removed():
    added, removed = diff_cameras({"A", "B"}, {"B", "C"})
    assert added == {"C"}
    assert removed == {"A"}


import asyncio

import pytest

from multitrack_video.monitor import DeviceMonitor


class ScriptedBackend:
    """Yields a new device-name set on each list_devices() call."""

    def __init__(self, frames):
        self._frames = list(frames)
        self._i = 0

    def list_devices(self):
        frame = self._frames[min(self._i, len(self._frames) - 1)]
        self._i += 1
        return [_v(name, idx) for idx, name in enumerate(frame)]


async def test_monitor_emits_added_and_removed():
    backend = ScriptedBackend([["A"], ["A", "B"], ["B"]])
    added, removed = [], []
    monitor = DeviceMonitor(
        backend,
        on_added=added.append,
        on_removed=removed.append,
        interval=0.01,
    )
    from tests.conftest import wait_until

    task = asyncio.create_task(monitor.run())
    await wait_until(
        lambda: "A" in added and "B" in added and "A" in removed
    )
    monitor.stop()
    await task

    assert "A" in added and "B" in added
    assert "A" in removed

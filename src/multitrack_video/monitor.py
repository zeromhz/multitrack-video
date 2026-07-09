from __future__ import annotations

import asyncio
from collections.abc import Callable

from .models import Device, DeviceKind


def disambiguate(devices: list[Device]) -> list[tuple[str, Device]]:
    """Return (display_name, device) pairs, suffixing duplicate raw names."""
    counts: dict[str, int] = {}
    for device in devices:
        counts[device.name] = counts.get(device.name, 0) + 1

    running: dict[str, int] = {}
    result: list[tuple[str, Device]] = []
    for device in devices:
        if counts[device.name] > 1:
            running[device.name] = running.get(device.name, 0) + 1
            display = f"{device.name} #{running[device.name]}"
        else:
            display = device.name
        result.append((display, device))
    return result


def camera_names(devices: list[Device]) -> list[str]:
    video = [d for d in devices if d.kind is DeviceKind.VIDEO]
    return [name for name, _ in disambiguate(video)]


def diff_cameras(old: set[str], new: set[str]) -> tuple[set[str], set[str]]:
    """Return (added, removed) camera-name sets."""
    return (new - old, old - new)


class DeviceMonitor:
    def __init__(
        self,
        backend,
        on_added: Callable[[str], None],
        on_removed: Callable[[str], None],
        interval: float = 2.0,
    ) -> None:
        self._backend = backend
        self._on_added = on_added
        self._on_removed = on_removed
        self._interval = interval
        self._stop = asyncio.Event()

    def stop(self) -> None:
        self._stop.set()

    async def run(self) -> None:
        known: set[str] = set()
        while not self._stop.is_set():
            try:
                devices = await asyncio.to_thread(self._backend.list_devices)
                current = set(camera_names(devices))
                added, removed = diff_cameras(known, current)
                for name in sorted(added):
                    self._on_added(name)
                for name in sorted(removed):
                    self._on_removed(name)
                known = current
            except Exception:  # never let polling kill the app
                pass
            try:
                await asyncio.wait_for(self._stop.wait(), timeout=self._interval)
            except asyncio.TimeoutError:
                pass

from __future__ import annotations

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

from __future__ import annotations

import re

from ..models import Device, DeviceKind, Resolution

_LINE = re.compile(r"\[(\d+)\]\s+(.+?)\s*$")


def parse_device_list(stderr: str) -> list[Device]:
    devices: list[Device] = []
    kind: DeviceKind | None = None
    for line in stderr.splitlines():
        if "AVFoundation video devices" in line:
            kind = DeviceKind.VIDEO
            continue
        if "AVFoundation audio devices" in line:
            kind = DeviceKind.AUDIO
            continue
        if kind is None:
            continue
        match = _LINE.search(line)
        if match:
            devices.append(
                Device(name=match.group(2), index=int(match.group(1)), kind=kind)
            )
    return devices


_MODE = re.compile(r"(\d+)x(\d+)@")


def parse_supported_modes(stderr: str) -> list[Resolution]:
    seen: set[Resolution] = set()
    modes: list[Resolution] = []
    for match in _MODE.finditer(stderr):
        res = Resolution(int(match.group(1)), int(match.group(2)))
        if res not in seen:
            seen.add(res)
            modes.append(res)
    return modes


def match_audio_by_name(
    camera_name: str, audio_devices: list[Device]
) -> Device | None:
    for device in audio_devices:
        if device.name == camera_name:
            return device
    for device in audio_devices:
        if camera_name in device.name or device.name in camera_name:
            return device
    return None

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

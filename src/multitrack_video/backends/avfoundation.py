from __future__ import annotations

import re
import subprocess
from collections.abc import Callable

from ..models import Device, DeviceKind, Resolution
from .base import CaptureBackend

FFMPEG = "ffmpeg"

_LINE = re.compile(r"\[(\d+)\]\s+(.+?)\s*$")


def parse_device_list(stderr: str) -> list[Device]:
    devices: list[Device] = []
    kind: DeviceKind | None = None
    for line in stderr.splitlines():
        stripped = line.lstrip()
        if not stripped.startswith("[AVFoundation"):
            continue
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
    """Pair a camera with its audio input by device name.

    Known limitation: matching is purely name-based and cannot
    disambiguate two devices that share an identical name (e.g. two
    identical camera models). In that case the first match is returned.
    """
    for device in audio_devices:
        if device.name == camera_name:
            return device
    for device in audio_devices:
        if camera_name in device.name or device.name in camera_name:
            return device
    return None


def _default_runner(args: list[str]) -> str:
    proc = subprocess.run(
        [FFMPEG, *args], capture_output=True, text=True, check=False
    )
    return proc.stderr


class AVFoundationBackend(CaptureBackend):
    name = "avfoundation"
    default_framerate = 30

    def __init__(self, runner: Callable[[list[str]], str] = _default_runner) -> None:
        self._runner = runner

    def list_devices(self) -> list[Device]:
        stderr = self._runner(["-f", "avfoundation", "-list_devices", "true", "-i", ""])
        return parse_device_list(stderr)

    def match_audio(
        self, camera_name: str, audio_devices: list[Device]
    ) -> Device | None:
        return match_audio_by_name(camera_name, audio_devices)

    def probe_supported_modes(self, camera: Device) -> list[Resolution]:
        stderr = self._runner(
            ["-f", "avfoundation", "-video_size", "1x1", "-i", str(camera.index)]
        )
        return parse_supported_modes(stderr)

    def build_input_args(
        self,
        video: Device,
        audio: Device | None,
        resolution: Resolution | None,
        framerate: int,
    ) -> list[str]:
        address = str(video.index) if audio is None else f"{video.index}:{audio.index}"
        args = ["-f", "avfoundation", "-framerate", str(framerate)]
        if resolution is not None:
            args += ["-video_size", str(resolution)]
        args += ["-i", address]
        return args

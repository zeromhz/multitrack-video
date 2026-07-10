"""Linux capture backend: video via v4l2, audio via PulseAudio/PipeWire.

Device enumeration and resolution probing use `v4l2-ctl` (the `v4l-utils`
package); audio sources come from `pactl`. All parsing is pure and the backend
takes an injectable `runner` so it is fully testable without Linux hardware.
"""
from __future__ import annotations

import re
import subprocess
from collections.abc import Callable

from ..models import Device, DeviceKind, Resolution
from .base import CaptureBackend

# A v4l2-ctl --list-devices header ends with " (bus-info):"; nodes are indented.
_NODE = re.compile(r"/dev/video(\d+)")
_MODE = re.compile(r"Size:\s*Discrete\s+(\d+)x(\d+)")
# Stepwise/Continuous sizes report a min-max range (e.g. capture dongles, some
# UVC bridges); offer the maximum resolution rather than an empty list.
_MODE_RANGE = re.compile(
    r"Size:\s*(?:Stepwise|Continuous)\s+\d+x\d+\s*-\s*(\d+)x(\d+)"
)
_NON_ALNUM = re.compile(r"[^a-z0-9]")


def parse_video_devices(text: str) -> list[Device]:
    """One Device per physical camera, using its first /dev/videoN capture node."""
    devices: list[Device] = []
    current_name: str | None = None
    have_node = False
    for line in text.splitlines():
        if not line.strip():
            continue
        if not line[0].isspace():
            # Header line, e.g. "HD Pro Webcam C920 (usb-0000:00:14.0-1):".
            header = line.strip()
            header = header.rsplit(" (", 1)[0] if " (" in header else header.rstrip(":")
            current_name = header.strip()
            have_node = False
            continue
        match = _NODE.search(line)
        if match and current_name is not None and not have_node:
            devices.append(
                Device(name=current_name, index=int(match.group(1)), kind=DeviceKind.VIDEO)
            )
            have_node = True  # only the first capture node per camera
    return devices


def parse_supported_modes(text: str) -> list[Resolution]:
    seen: set[Resolution] = set()
    modes: list[Resolution] = []

    def add(width: int, height: int) -> None:
        res = Resolution(width, height)
        if res not in seen:
            seen.add(res)
            modes.append(res)

    for match in _MODE.finditer(text):  # discrete sizes
        add(int(match.group(1)), int(match.group(2)))
    for match in _MODE_RANGE.finditer(text):  # stepwise/continuous -> offer the max
        add(int(match.group(1)), int(match.group(2)))
    return modes


def parse_pulse_sources(text: str) -> list[Device]:
    """Audio input sources from `pactl list short sources`, skipping monitors."""
    devices: list[Device] = []
    for line in text.splitlines():
        if not line.strip():
            continue
        fields = line.split("\t")
        if len(fields) < 2:
            continue
        index_str, name = fields[0].strip(), fields[1].strip()
        if name.endswith(".monitor"):
            continue  # output monitor, not a microphone
        try:
            index = int(index_str)
        except ValueError:
            continue
        devices.append(Device(name=name, index=index, kind=DeviceKind.AUDIO))
    return devices


def _normalize(text: str) -> str:
    return _NON_ALNUM.sub("", text.lower())


def match_audio_by_name(
    camera_name: str, audio_devices: list[Device]
) -> Device | None:
    """Match by normalized substring: the camera's product name is embedded in
    the pulse source name (e.g. 'alsa_input.usb-046d_HD_Pro_Webcam_C920...').

    Known limitation: generic devices whose pulse source name carries only a
    vendor:product hex id (e.g. 'alsa_input.usb-046d_0825-02.analog-stereo') won't
    match a human camera name, so such a camera falls back to video-only even
    when a mic exists. Name matching also can't disambiguate two identical models.
    """
    needle = _normalize(camera_name)
    if not needle:
        return None
    for device in audio_devices:
        if needle in _normalize(device.name):
            return device
    return None


def _default_runner(args: list[str]) -> str:
    try:
        proc = subprocess.run(args, capture_output=True, text=True, check=False)
    except FileNotFoundError:
        return ""  # tool not installed -> behave as "no devices"
    return proc.stdout


class V4l2Backend(CaptureBackend):
    name = "v4l2"
    default_framerate = 30

    def __init__(self, runner: Callable[[list[str]], str] = _default_runner) -> None:
        self._runner = runner

    def list_devices(self) -> list[Device]:
        video = parse_video_devices(self._runner(["v4l2-ctl", "--list-devices"]))
        audio = parse_pulse_sources(self._runner(["pactl", "list", "short", "sources"]))
        return [*video, *audio]

    def match_audio(
        self, camera_name: str, audio_devices: list[Device]
    ) -> Device | None:
        return match_audio_by_name(camera_name, audio_devices)

    def probe_supported_modes(self, camera: Device) -> list[Resolution]:
        text = self._runner(
            ["v4l2-ctl", "--list-formats-ext", "-d", f"/dev/video{camera.index}"]
        )
        return parse_supported_modes(text)

    def build_input_args(
        self,
        video: Device,
        audio: Device | None,
        resolution: Resolution | None,
        framerate: int,
    ) -> list[str]:
        args = ["-f", "v4l2", "-framerate", str(framerate)]
        if resolution is not None:
            args += ["-video_size", str(resolution)]
        args += ["-i", f"/dev/video{video.index}"]
        if audio is not None:
            args += ["-f", "pulse", "-i", audio.name]
        return args

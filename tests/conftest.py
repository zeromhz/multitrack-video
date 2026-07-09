from multitrack_video.models import Device, DeviceKind, Resolution
from multitrack_video.backends.base import CaptureBackend


class FakeBackend(CaptureBackend):
    """In-memory backend for manager/monitor tests. No subprocesses."""

    name = "fake"
    default_framerate = 30

    def __init__(self, devices: list[Device] | None = None) -> None:
        self.devices = devices if devices is not None else [
            Device("Cam A", 0, DeviceKind.VIDEO),
            Device("Cam B", 1, DeviceKind.VIDEO),
            Device("Cam A", 0, DeviceKind.AUDIO),
        ]
        self.modes = [Resolution(640, 480), Resolution(1280, 720)]

    def list_devices(self) -> list[Device]:
        return list(self.devices)

    def match_audio(self, camera_name, audio_devices):
        for device in audio_devices:
            if device.name == camera_name:
                return device
        return None

    def probe_supported_modes(self, camera):
        return list(self.modes)

    def build_input_args(self, video, audio, resolution, framerate):
        # Emit harmless placeholder args; fake ffmpeg ignores everything but
        # the output path (the last argv element added by assemble_command).
        return ["-fakeinput", str(video.index)]

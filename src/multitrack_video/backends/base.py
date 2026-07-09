from __future__ import annotations

from abc import ABC, abstractmethod

from ..models import Device, Resolution


class CaptureBackend(ABC):
    """Platform-specific capture interface. avfoundation is the first impl."""

    name: str = "base"
    default_framerate: int = 30

    @abstractmethod
    def list_devices(self) -> list[Device]:
        """Enumerate all present video and audio devices."""

    @abstractmethod
    def match_audio(
        self, camera_name: str, audio_devices: list[Device]
    ) -> Device | None:
        """Pair a camera with its audio input, or None if there is none."""

    @abstractmethod
    def probe_supported_modes(self, camera: Device) -> list[Resolution]:
        """Discover the resolutions this device supports."""

    @abstractmethod
    def build_input_args(
        self,
        video: Device,
        audio: Device | None,
        resolution: Resolution | None,
        framerate: int,
    ) -> list[str]:
        """Return the input-side ffmpeg args for this device."""

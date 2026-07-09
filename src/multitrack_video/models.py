from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum


class DeviceKind(Enum):
    VIDEO = "video"
    AUDIO = "audio"


class RecordingStatus(Enum):
    IDLE = "idle"
    RECORDING = "recording"
    ERROR = "error"
    DISCONNECTED = "disconnected"


@dataclass(frozen=True)
class Device:
    name: str
    index: int
    kind: DeviceKind


@dataclass(frozen=True)
class Resolution:
    width: int
    height: int

    def __str__(self) -> str:
        return f"{self.width}x{self.height}"


@dataclass
class CameraState:
    name: str
    enabled: bool = True
    status: RecordingStatus = RecordingStatus.IDLE
    resolution: Resolution | None = None
    supported_modes: list[Resolution] = field(default_factory=list)
    last_output: str | None = None
    last_error: str | None = None

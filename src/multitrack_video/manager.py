from __future__ import annotations

import asyncio
from datetime import datetime
from pathlib import Path

from .backends.base import CaptureBackend
from .command import assemble_command
from .models import CameraState, DeviceKind, RecordingStatus
from .monitor import disambiguate
from .naming import output_path
from .recorder import Recorder


class RecordingManager:
    def __init__(
        self,
        backend: CaptureBackend,
        output_dir: Path,
        ffmpeg_bin: list[str] | str = "ffmpeg",
    ) -> None:
        self.backend = backend
        self.output_dir = Path(output_dir)
        self._ffmpeg_bin = [ffmpeg_bin] if isinstance(ffmpeg_bin, str) else list(ffmpeg_bin)
        self.cameras: dict[str, CameraState] = {}
        self._recorders: dict[str, Recorder] = {}
        self._watchers: dict[str, asyncio.Task] = {}

    # -- camera set management ------------------------------------------------

    def add_camera(self, name: str) -> None:
        cam = self.cameras.get(name)
        if cam is None:
            self.cameras[name] = CameraState(name=name)
        elif cam.status is RecordingStatus.DISCONNECTED:
            cam.status = RecordingStatus.IDLE

    def remove_camera(self, name: str) -> None:
        cam = self.cameras.get(name)
        if cam is None:
            return
        if name in self._recorders:
            cam.status = RecordingStatus.DISCONNECTED
            asyncio.create_task(self._recorders[name].stop())
        else:
            self.cameras.pop(name, None)

    # -- recording ------------------------------------------------------------

    async def start_camera(self, name: str) -> None:
        cam = self.cameras.get(name)
        if cam is None or not cam.enabled or name in self._recorders:
            return

        devices = await asyncio.to_thread(self.backend.list_devices)
        video = [d for d in devices if d.kind is DeviceKind.VIDEO]
        audio = [d for d in devices if d.kind is DeviceKind.AUDIO]
        mapping = dict(disambiguate(video))
        device = mapping.get(name)
        if device is None:
            cam.status = RecordingStatus.ERROR
            cam.last_error = "device not found"
            return

        audio_device = self.backend.match_audio(device.name, audio)
        self.output_dir.mkdir(parents=True, exist_ok=True)
        out = output_path(self.output_dir, name, datetime.now())
        input_args = self.backend.build_input_args(
            device, audio_device, cam.resolution, self.backend.default_framerate
        )
        assembled = assemble_command(
            input_args, str(out), audio_device is not None, ffmpeg=self._ffmpeg_bin[0]
        )
        # assembled[0] is the ffmpeg binary token; replace it with the full
        # (possibly multi-token) ffmpeg_bin prefix, e.g. [python, fake_ffmpeg.py].
        command = [*self._ffmpeg_bin, *assembled[1:]]

        recorder = Recorder(command, out)
        await recorder.start()
        self._recorders[name] = recorder
        cam.status = RecordingStatus.RECORDING
        cam.last_output = str(out)
        cam.last_error = None
        self._watchers[name] = asyncio.create_task(self._watch(name, recorder))

    async def _watch(self, name: str, recorder: Recorder) -> None:
        await recorder.wait_exit()
        cam = self.cameras.get(name)
        if cam is not None and cam.status is not RecordingStatus.DISCONNECTED:
            cam.status = recorder.status
            if recorder.error:
                cam.last_error = recorder.error
        self._recorders.pop(name, None)
        self._watchers.pop(name, None)

    async def stop_camera(self, name: str) -> None:
        recorder = self._recorders.get(name)
        if recorder is not None:
            await recorder.stop()
        watcher = self._watchers.get(name)
        if watcher is not None:
            await watcher
        cam = self.cameras.get(name)
        if cam is not None and cam.status is RecordingStatus.RECORDING:
            cam.status = RecordingStatus.IDLE

    # -- bulk + toggles -------------------------------------------------------

    def toggle_enabled(self, name: str) -> None:
        cam = self.cameras.get(name)
        if cam is None:
            return
        cam.enabled = not cam.enabled
        if not cam.enabled and name in self._recorders:
            asyncio.create_task(self.stop_camera(name))

    async def start_all(self) -> None:
        for name, cam in list(self.cameras.items()):
            if cam.enabled and cam.status is RecordingStatus.IDLE:
                await self.start_camera(name)

    async def stop_all(self) -> None:
        for name in list(self._recorders.keys()):
            await self.stop_camera(name)

    async def load_modes(self, name: str) -> None:
        cam = self.cameras.get(name)
        if cam is None:
            return
        devices = await asyncio.to_thread(self.backend.list_devices)
        video = [d for d in devices if d.kind is DeviceKind.VIDEO]
        device = dict(disambiguate(video)).get(name)
        if device is None:
            return
        cam.supported_modes = await asyncio.to_thread(
            self.backend.probe_supported_modes, device
        )

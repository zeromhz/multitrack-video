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
        self._background: set[asyncio.Task] = set()

    def _spawn(self, coro) -> asyncio.Task:
        """Create a tracked background task so it is not GC'd and can be awaited."""
        task = asyncio.create_task(coro)
        self._background.add(task)
        task.add_done_callback(self._background.discard)
        return task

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
        recorder = self._recorders.get(name)
        if recorder is not None:
            cam.status = RecordingStatus.DISCONNECTED
            self._spawn(self._stop_instance(name, recorder))
        elif cam.status is RecordingStatus.ERROR:
            # Camera crashed (e.g. on unplug) before we polled the disconnect;
            # preserve the diagnostic as DISCONNECTED rather than dropping it.
            cam.status = RecordingStatus.DISCONNECTED
        else:
            self.cameras.pop(name, None)

    # -- recording ------------------------------------------------------------

    async def start_camera(self, name: str) -> None:
        cam = self.cameras.get(name)
        if cam is None or not cam.enabled or name in self._recorders:
            return

        devices = await asyncio.to_thread(self.backend.list_devices)
        if self.cameras.get(name) is not cam or not cam.enabled:
            return  # camera removed/disabled while we were listing devices

        video = [d for d in devices if d.kind is DeviceKind.VIDEO]
        audio = [d for d in devices if d.kind is DeviceKind.AUDIO]
        device = dict(disambiguate(video)).get(name)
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
        command = [*self._ffmpeg_bin, *assembled[1:]]

        recorder = Recorder(command, out)
        await recorder.start()
        if self.cameras.get(name) is not cam or not cam.enabled:
            # camera removed/disabled during startup — don't orphan the recorder
            self._spawn(recorder.wait_exit())
            await recorder.stop()
            return

        self._recorders[name] = recorder
        cam.status = RecordingStatus.RECORDING
        cam.last_output = str(out)
        cam.last_error = None
        self._watchers[name] = self._spawn(self._watch(name, recorder))

    async def _watch(self, name: str, recorder: Recorder) -> None:
        await recorder.wait_exit()
        cam = self.cameras.get(name)
        if cam is not None and cam.status is not RecordingStatus.DISCONNECTED:
            cam.status = recorder.status
            if recorder.error:
                cam.last_error = recorder.error
        self._recorders.pop(name, None)
        self._watchers.pop(name, None)

    def elapsed(self, name: str) -> float | None:
        recorder = self._recorders.get(name)
        return recorder.elapsed() if recorder is not None else None

    async def _stop_instance(self, name: str, recorder: Recorder) -> None:
        # Only stop if this exact recorder is still the active one for the camera,
        # so a superseding start is never torn down by a stale stop.
        if self._recorders.get(name) is recorder:
            await self.stop_camera(name)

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
        if not cam.enabled:
            recorder = self._recorders.get(name)
            if recorder is not None:
                self._spawn(self._stop_instance(name, recorder))

    async def start_all(self) -> None:
        for name, cam in list(self.cameras.items()):
            if cam.enabled and cam.status is RecordingStatus.IDLE:
                await self.start_camera(name)

    async def stop_all(self) -> None:
        await asyncio.gather(
            *(self.stop_camera(n) for n in list(self._recorders.keys()))
        )
        if self._background:
            await asyncio.gather(*list(self._background), return_exceptions=True)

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

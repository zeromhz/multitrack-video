from __future__ import annotations

import asyncio
import time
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
        # Active "start all" session subfolder; recordings go here until stop_all.
        self._session_dir: Path | None = None
        self._ffmpeg_bin = [ffmpeg_bin] if isinstance(ffmpeg_bin, str) else list(ffmpeg_bin)
        self.cameras: dict[str, CameraState] = {}
        self._recorders: dict[str, Recorder] = {}
        self._watchers: dict[str, asyncio.Task] = {}
        self._background: set[asyncio.Task] = set()
        # Per-camera monotonic recording-start time, for the stalled-recording
        # watchdog. An entry is removed once the recording is proven alive
        # (its output file has any bytes) or when the recording ends.
        self._progress: dict[str, float] = {}
        self._watchdog_stop = asyncio.Event()

    _STALL_MESSAGE = (
        "no frames captured — check Camera access in "
        "System Settings → Privacy & Security"
    )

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
        directory = self._session_dir or self.output_dir
        directory.mkdir(parents=True, exist_ok=True)
        out = output_path(directory, name, datetime.now())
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
        self._progress[name] = time.monotonic()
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
        self._progress.pop(name, None)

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
        # Begin a session (a timestamped subfolder) if one isn't already active;
        # every recording started while it is active is grouped into it.
        opened_session = self._session_dir is None
        if opened_session:
            stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
            self._session_dir = self.output_dir / f"session_{stamp}"
        for name, cam in list(self.cameras.items()):
            if cam.enabled and cam.status is RecordingStatus.IDLE:
                await self.start_camera(name)
        if opened_session and not self._recorders:
            self._session_dir = None  # nothing recorded — don't leave a phantom session

    async def stop_all(self) -> None:
        await asyncio.gather(
            *(self.stop_camera(n) for n in list(self._recorders.keys()))
        )
        if self._background:
            await asyncio.gather(*list(self._background), return_exceptions=True)
        self._session_dir = None  # end the session

    @property
    def session_dir(self) -> Path | None:
        """The active 'start all' session folder, or None when not in a session."""
        return self._session_dir

    # -- stalled-recording watchdog -------------------------------------------

    async def check_stalls(self, grace: float = 8.0) -> None:
        """Flag any recording that produces no output at all within `grace` seconds.

        This catches captures that appear to be recording but never write any
        data — most notably a silent macOS camera-permission block, where ffmpeg
        opens the device and negotiates formats but never delivers frames, so the
        output file is never created or written.

        A recording is considered proven-alive the moment its output file has any
        bytes, and is no longer watched after that. A real recording writes data
        in bursts (encoder/muxer buffering), so a plateau in file size after data
        has appeared is normal and must never be treated as a stall.
        """
        now = time.monotonic()
        for name in list(self._progress.keys()):
            if name not in self._recorders:
                self._progress.pop(name, None)
                continue
            try:
                size = self._recorders[name].output_path.stat().st_size
            except OSError:
                size = 0
            if size > 0:
                # Output is flowing — the recording is alive; stop watching it.
                self._progress.pop(name, None)
                continue
            if now - self._progress[name] > grace:
                await self.stop_camera(name)  # awaits the watcher; _watch runs
                cam = self.cameras.get(name)
                if cam is not None:
                    cam.status = RecordingStatus.ERROR
                    cam.last_error = self._STALL_MESSAGE
                self._progress.pop(name, None)

    async def run_watchdog(self, interval: float = 1.0, grace: float = 8.0) -> None:
        """Periodically run `check_stalls` until `stop_watchdog` is called."""
        self._watchdog_stop.clear()
        while not self._watchdog_stop.is_set():
            try:
                await self.check_stalls(grace)
            except Exception:  # a watchdog must never crash the app
                pass
            try:
                await asyncio.wait_for(self._watchdog_stop.wait(), timeout=interval)
            except asyncio.TimeoutError:
                pass

    def stop_watchdog(self) -> None:
        self._watchdog_stop.set()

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

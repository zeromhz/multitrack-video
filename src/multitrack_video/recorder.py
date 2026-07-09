from __future__ import annotations

import asyncio
import signal
import time
from pathlib import Path
from subprocess import DEVNULL, PIPE

from .models import RecordingStatus


def _tail(text: str, lines: int = 3) -> str:
    return "\n".join(text.strip().splitlines()[-lines:])


class Recorder:
    def __init__(
        self,
        command: list[str],
        output_path: Path,
        env: dict[str, str] | None = None,
    ) -> None:
        self.command = command
        self.output_path = output_path
        self.status = RecordingStatus.IDLE
        self.error: str | None = None
        self.returncode: int | None = None
        self._env = env
        self._proc: asyncio.subprocess.Process | None = None
        self._start: float | None = None
        self._stopping = False
        self._started = asyncio.Event()

    async def start(self) -> None:
        self._proc = await asyncio.create_subprocess_exec(
            *self.command, stdin=DEVNULL, stdout=DEVNULL, stderr=PIPE, env=self._env
        )
        self._start = time.monotonic()
        self.status = RecordingStatus.RECORDING
        self._started.set()

    async def wait_exit(self) -> int:
        await self._started.wait()
        assert self._proc is not None
        stderr_data = await self._proc.stderr.read()
        returncode = await self._proc.wait()
        self.returncode = returncode
        if self._stopping or returncode == 0:
            if self.status is RecordingStatus.RECORDING:
                self.status = RecordingStatus.IDLE
        else:
            self.status = RecordingStatus.ERROR
            self.error = _tail(stderr_data.decode(errors="replace")) or "ffmpeg failed"
        return returncode

    async def stop(self, timeout: float = 5.0) -> None:
        self._stopping = True
        if self._proc is not None and self._proc.returncode is None:
            self._proc.send_signal(signal.SIGINT)
            try:
                await asyncio.wait_for(self._proc.wait(), timeout)
            except asyncio.TimeoutError:
                self._proc.kill()
        if self.status is RecordingStatus.RECORDING:
            self.status = RecordingStatus.IDLE

    def elapsed(self) -> float:
        return 0.0 if self._start is None else time.monotonic() - self._start

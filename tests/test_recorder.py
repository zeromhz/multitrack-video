import asyncio
import os
import sys
from pathlib import Path

import pytest

from multitrack_video.recorder import Recorder
from multitrack_video.models import RecordingStatus

FAKE = str(Path(__file__).parent / "fake_ffmpeg.py")


def _cmd(out: Path) -> list[str]:
    return [sys.executable, FAKE, str(out)]


async def test_start_then_stop_writes_file(tmp_path):
    out = tmp_path / "rec.mkv"
    rec = Recorder(_cmd(out), out)
    watcher = asyncio.create_task(rec.wait_exit())
    await rec.start()
    assert rec.status is RecordingStatus.RECORDING
    await asyncio.sleep(0.1)
    await rec.stop()
    await watcher
    assert rec.status is RecordingStatus.IDLE
    assert out.exists()


async def test_elapsed_advances(tmp_path):
    out = tmp_path / "rec.mkv"
    rec = Recorder(_cmd(out), out)
    watcher = asyncio.create_task(rec.wait_exit())
    await rec.start()
    await asyncio.sleep(0.1)
    assert rec.elapsed() > 0
    await rec.stop()
    await watcher


async def test_unexpected_failure_sets_error(tmp_path, monkeypatch):
    out = tmp_path / "rec.mkv"
    # Build a command whose fake ffmpeg fails immediately.
    cmd = [sys.executable, FAKE, str(out)]
    rec = Recorder(cmd, out, env={**os.environ, "FAKE_FFMPEG_FAIL": "1"})
    await rec.start()
    rc = await rec.wait_exit()
    assert rc == 1
    assert rec.status is RecordingStatus.ERROR
    assert rec.error and "busy" in rec.error

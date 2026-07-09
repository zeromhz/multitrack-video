import subprocess
import sys
import time
from pathlib import Path

FAKE = str(Path(__file__).parent / "fake_ffmpeg.py")


def test_fake_fails_on_demand(tmp_path):
    out = tmp_path / "x.mkv"
    proc = subprocess.run(
        [sys.executable, FAKE, str(out)],
        env={"FAKE_FFMPEG_FAIL": "1"},
        capture_output=True, text=True,
    )
    assert proc.returncode == 1
    assert "device busy" in proc.stderr


def test_fake_runs_until_signal(tmp_path):
    out = tmp_path / "y.mkv"
    proc = subprocess.Popen([sys.executable, FAKE, str(out)])
    time.sleep(0.2)
    proc.send_signal(subprocess.signal.SIGINT)
    assert proc.wait(timeout=5) == 0
    assert out.exists() and out.read_bytes().startswith(b"FAKE-MKV")

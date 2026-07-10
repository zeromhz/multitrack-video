# multitrack-video Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

> **Post-implementation note (2026-07-09):** Two hardening changes were made during review that diverge from the sketches below. (1) **Task 9 `Recorder`** gained an `asyncio.Event` (`_started`) that `wait_exit()` awaits before touching `self._proc`, so creating the watcher task before `start()` completes is race-free — the code block in Task 9 has been updated to match. (2) **Task 12 `RecordingManager`** was hardened against three async races found in review: `start_camera` re-validates camera identity/enabled across both `await` points (no orphaned recorders when a device is removed mid-start); `remove_camera` preserves a crashed camera as `DISCONNECTED` instead of dropping its diagnostic; detached stops are made identity-safe; background tasks are tracked; and `stop_all` stops recorders in parallel. The shipped `manager.py` is the source of truth for those methods; the Task 12 sketch below shows the original, simpler form.
>
> **Features added after this plan** (not covered by the tasks below; see the shipped source and [`README.md`](../../../README.md)):
> - **Stalled-recording watchdog** — `RecordingManager.check_stalls`/`run_watchdog`/`stop_watchdog`, driven by the app, flag a recording that produces no output file (silent macOS camera-permission block) as `error`. Paired with **`-flush_packets 1`** in `command.build_output_args` for a real-time liveness signal, and a `FAKE_FFMPEG_STALL`/`FAKE_FFMPEG_HEADER_ONLY` mode in the fake ffmpeg for testing.
> - **Per-camera resolution persistence** — a new pure `settings_store` module persists chosen resolutions to `~/.config/multitrack-video/settings.json` (honoring `XDG_CONFIG_HOME`); the app loads them on startup and saves on change.
> - **Container:** recordings are **fragmented MOV** (`.mov`, `-movflags +frag_keyframe+empty_moov+default_base_moof`), not MKV — chosen so files preview in Finder/QuickLook while staying resilient to abrupt truncation. The `.mkv` names in the code snippets below are historical.
> - **Sessions:** "start all" groups recordings into a `recordings/session_<timestamp>/` folder until "stop all".
> - **UI:** header title set to "Multitrack Video Recorder"; disabled cameras render as `disabled` in the status column.
> - **Tests:** timing-sensitive assertions use a shared `wait_until` poll helper (in `conftest.py`) rather than fixed sleeps, so the suite is stable under load.

**Goal:** Build a macOS full-screen TUI that records H.264/CRF-18 video (plus matched AAC audio) to MKV from multiple cameras at once, with live connect/disconnect handling and per-camera start/stop, enable/disable, and resolution selection.

**Architecture:** Python + Textual TUI. All platform/ffmpeg-input specifics live behind a `CaptureBackend` interface (`AVFoundationBackend` is the only v1 implementation). A `DeviceMonitor` polls the backend and emits add/remove events; a `RecordingManager` owns per-camera state and one `Recorder` (ffmpeg subprocess) per active recording; the Textual `App` renders a live table and dispatches key commands. Pure logic (parsers, diffing, command building, naming) is unit-tested; subprocess/UI behavior is tested against a fake-ffmpeg stub and an injectable fake backend — no real hardware needed.

**Tech Stack:** Python 3.12, Textual, ffmpeg (avfoundation input), pytest + pytest-asyncio.

---

## File Structure

```
multitrack-video/
├── pyproject.toml                     # packaging, deps, pytest config
├── src/multitrack_video/
│   ├── __init__.py
│   ├── models.py                      # Device, Resolution, enums, CameraState
│   ├── naming.py                      # filename sanitizer + output path builder
│   ├── command.py                     # shared (backend-agnostic) ffmpeg encoding/output args
│   ├── backends/
│   │   ├── __init__.py                # select_backend() factory
│   │   ├── base.py                    # CaptureBackend ABC
│   │   └── avfoundation.py            # AVFoundationBackend + parsers
│   ├── recorder.py                    # Recorder: one ffmpeg subprocess
│   ├── monitor.py                     # disambiguate/diff helpers + DeviceMonitor
│   ├── manager.py                     # RecordingManager
│   ├── settings_screen.py             # Textual modal: resolution picker
│   ├── settings_store.py              # persist per-camera resolution (added post-plan)
│   ├── app.py                         # Textual App + table + keybindings
│   └── cli.py                         # argparse entrypoint
└── tests/
    ├── conftest.py                    # shared fixtures (fake ffmpeg path, FakeBackend)
    ├── fake_ffmpeg.py                 # stub ffmpeg for subprocess tests
    ├── fixtures/
    │   ├── list_devices.txt           # captured avfoundation device list
    │   └── supported_modes.txt        # captured avfoundation "Supported modes" dump
    ├── test_naming.py
    ├── test_command.py
    ├── test_avfoundation_parsers.py
    ├── test_backend.py
    ├── test_monitor.py
    ├── test_recorder.py
    ├── test_manager.py
    └── test_app.py
```

**Public API contract (locked — later tasks depend on these exact names):**

- `models`: `DeviceKind{VIDEO,AUDIO}`, `RecordingStatus{IDLE,RECORDING,ERROR,DISCONNECTED}`, `Device(name,index,kind)`, `Resolution(width,height)`, `CameraState(name, enabled=True, status=IDLE, resolution=None, supported_modes=[], last_output=None, last_error=None)`
- `naming`: `sanitize_name(name)->str`, `output_path(directory, camera_name, now)->Path`
- `command`: `build_output_args(output_path, has_audio)->list[str]`, `assemble_command(input_args, output_path, has_audio, ffmpeg="ffmpeg")->list[str]`
- `backends.base.CaptureBackend`: attrs `name`, `default_framerate`; methods `list_devices()->list[Device]`, `match_audio(camera_name, audio_devices)->Device|None`, `probe_supported_modes(camera)->list[Resolution]`, `build_input_args(video, audio, resolution, framerate)->list[str]`
- `backends.avfoundation`: `parse_device_list(stderr)->list[Device]`, `parse_supported_modes(stderr)->list[Resolution]`, `match_audio_by_name(camera_name, audio_devices)->Device|None`, `AVFoundationBackend(runner=_default_runner)`
- `backends.select_backend()->CaptureBackend`
- `monitor`: `disambiguate(devices)->list[tuple[str,Device]]`, `camera_names(devices)->list[str]`, `diff_cameras(old, new)->tuple[set[str],set[str]]`, `DeviceMonitor(backend, on_added, on_removed, interval=2.0)`
- `recorder.Recorder(command, output_path)`: `async start()`, `async wait_exit()->int`, `async stop(timeout=5.0)`, `elapsed()->float`; attrs `status`, `error`, `returncode`, `output_path`
- `manager.RecordingManager(backend, output_dir, ffmpeg_bin="ffmpeg")`: attr `cameras: dict[str,CameraState]`; `add_camera(name)`, `remove_camera(name)`, `async start_camera(name)`, `async stop_camera(name)`, `toggle_enabled(name)`, `async start_all()`, `async stop_all()`, `async load_modes(name)`
- `app.MultitrackApp(output_dir, backend=None)`
- `cli.main(argv=None)->int`

---

## Task 0: Project scaffolding

**Files:**
- Create: `pyproject.toml`
- Create: `src/multitrack_video/__init__.py`
- Create: `tests/__init__.py` (empty)
- Create: `tests/test_smoke.py`

- [ ] **Step 1: Write `pyproject.toml`**

```toml
[project]
name = "multitrack-video"
version = "0.1.0"
description = "Record H.264 video from multiple cameras at once."
requires-python = ">=3.11"
dependencies = ["textual>=0.60"]

[project.optional-dependencies]
dev = ["pytest>=8", "pytest-asyncio>=0.23"]

[project.scripts]
multitrack-video = "multitrack_video.cli:main"

[build-system]
requires = ["hatchling"]
build-backend = "hatchling.build"

[tool.hatch.build.targets.wheel]
packages = ["src/multitrack_video"]

[tool.pytest.ini_options]
asyncio_mode = "auto"
testpaths = ["tests"]
```

- [ ] **Step 2: Create empty package/init files**

Create `src/multitrack_video/__init__.py` with:

```python
__version__ = "0.1.0"
```

Create `tests/__init__.py` as an empty file.

- [ ] **Step 3: Write the smoke test**

`tests/test_smoke.py`:

```python
import multitrack_video


def test_package_imports():
    assert multitrack_video.__version__ == "0.1.0"
```

- [ ] **Step 4: Create venv and install**

Run:
```bash
python3 -m venv .venv
.venv/bin/pip install -U pip
.venv/bin/pip install -e ".[dev]"
```
Expected: installs textual, pytest, pytest-asyncio, and the package in editable mode without error.

- [ ] **Step 5: Run the smoke test**

Run: `.venv/bin/pytest tests/test_smoke.py -v`
Expected: PASS (1 passed).

- [ ] **Step 6: Commit**

```bash
git add pyproject.toml src/multitrack_video/__init__.py tests/__init__.py tests/test_smoke.py
git commit -m "chore: scaffold multitrack-video package and test harness

Co-Authored-By: Claude Opus 4.8 <noreply@anthropic.com>"
```

---

## Task 1: Data models

**Files:**
- Create: `src/multitrack_video/models.py`
- Test: `tests/test_models.py`

- [ ] **Step 1: Write the failing test**

`tests/test_models.py`:

```python
from multitrack_video.models import (
    Device, DeviceKind, Resolution, RecordingStatus, CameraState,
)


def test_resolution_str():
    assert str(Resolution(1280, 720)) == "1280x720"


def test_device_fields():
    d = Device(name="FaceTime HD Camera", index=0, kind=DeviceKind.VIDEO)
    assert d.name == "FaceTime HD Camera"
    assert d.index == 0
    assert d.kind is DeviceKind.VIDEO


def test_camera_state_defaults():
    cam = CameraState(name="Cam")
    assert cam.enabled is True
    assert cam.status is RecordingStatus.IDLE
    assert cam.resolution is None
    assert cam.supported_modes == []
    assert cam.last_output is None
    assert cam.last_error is None
```

- [ ] **Step 2: Run to verify it fails**

Run: `.venv/bin/pytest tests/test_models.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'multitrack_video.models'`.

- [ ] **Step 3: Write the implementation**

`src/multitrack_video/models.py`:

```python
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
```

- [ ] **Step 4: Run to verify it passes**

Run: `.venv/bin/pytest tests/test_models.py -v`
Expected: PASS (3 passed).

- [ ] **Step 5: Commit**

```bash
git add src/multitrack_video/models.py tests/test_models.py
git commit -m "feat: add core data models

Co-Authored-By: Claude Opus 4.8 <noreply@anthropic.com>"
```

---

## Task 2: Filename sanitizer and output path

**Files:**
- Create: `src/multitrack_video/naming.py`
- Test: `tests/test_naming.py`

- [ ] **Step 1: Write the failing test**

`tests/test_naming.py`:

```python
from datetime import datetime
from pathlib import Path

from multitrack_video.naming import sanitize_name, output_path


def test_sanitize_replaces_unsafe_chars():
    assert sanitize_name("Logitech BRIO / 4K") == "Logitech_BRIO_4K"


def test_sanitize_collapses_and_trims():
    assert sanitize_name("  **weird**  ") == "weird"


def test_sanitize_empty_falls_back():
    assert sanitize_name("///") == "camera"


def test_output_path_format():
    now = datetime(2026, 7, 9, 14, 5, 30)
    p = output_path(Path("/rec"), "FaceTime HD Camera", now)
    assert p == Path("/rec/FaceTime_HD_Camera_20260709-140530.mkv")
```

- [ ] **Step 2: Run to verify it fails**

Run: `.venv/bin/pytest tests/test_naming.py -v`
Expected: FAIL with `ModuleNotFoundError`.

- [ ] **Step 3: Write the implementation**

`src/multitrack_video/naming.py`:

```python
from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path

_UNSAFE = re.compile(r"[^A-Za-z0-9._-]+")


def sanitize_name(name: str) -> str:
    cleaned = _UNSAFE.sub("_", name).strip("_")
    return cleaned or "camera"


def output_path(directory: Path, camera_name: str, now: datetime) -> Path:
    stamp = now.strftime("%Y%m%d-%H%M%S")
    return directory / f"{sanitize_name(camera_name)}_{stamp}.mkv"
```

- [ ] **Step 4: Run to verify it passes**

Run: `.venv/bin/pytest tests/test_naming.py -v`
Expected: PASS (4 passed).

- [ ] **Step 5: Commit**

```bash
git add src/multitrack_video/naming.py tests/test_naming.py
git commit -m "feat: add filename sanitizer and output path builder

Co-Authored-By: Claude Opus 4.8 <noreply@anthropic.com>"
```

---

## Task 3: Shared ffmpeg encoding/output args

**Files:**
- Create: `src/multitrack_video/command.py`
- Test: `tests/test_command.py`

- [ ] **Step 1: Write the failing test**

`tests/test_command.py`:

```python
from multitrack_video.command import build_output_args, assemble_command


def test_output_args_video_only():
    args = build_output_args("out.mkv", has_audio=False)
    assert args == [
        "-c:v", "libx264", "-crf", "18", "-preset", "veryfast",
        "-pix_fmt", "yuv420p", "out.mkv",
    ]


def test_output_args_with_audio():
    args = build_output_args("out.mkv", has_audio=True)
    assert "-c:a" in args and "aac" in args and "-b:a" in args and "192k" in args
    assert args[-1] == "out.mkv"


def test_assemble_prepends_ffmpeg_and_input():
    cmd = assemble_command(["-f", "avfoundation", "-i", "0"], "out.mkv", has_audio=False)
    assert cmd[0] == "ffmpeg"
    assert "-f" in cmd and "avfoundation" in cmd
    assert cmd[-1] == "out.mkv"


def test_assemble_custom_ffmpeg_binary():
    cmd = assemble_command([], "out.mkv", has_audio=False, ffmpeg="/tmp/fake")
    assert cmd[0] == "/tmp/fake"
```

- [ ] **Step 2: Run to verify it fails**

Run: `.venv/bin/pytest tests/test_command.py -v`
Expected: FAIL with `ModuleNotFoundError`.

- [ ] **Step 3: Write the implementation**

`src/multitrack_video/command.py`:

```python
from __future__ import annotations


def build_output_args(output_path: str, has_audio: bool) -> list[str]:
    args = [
        "-c:v", "libx264",
        "-crf", "18",
        "-preset", "veryfast",
        "-pix_fmt", "yuv420p",
    ]
    if has_audio:
        args += ["-c:a", "aac", "-b:a", "192k"]
    args.append(output_path)
    return args


def assemble_command(
    input_args: list[str],
    output_path: str,
    has_audio: bool,
    ffmpeg: str = "ffmpeg",
) -> list[str]:
    return [
        ffmpeg,
        "-hide_banner",
        "-loglevel", "error",
        "-y",
        *input_args,
        *build_output_args(output_path, has_audio),
    ]
```

- [ ] **Step 4: Run to verify it passes**

Run: `.venv/bin/pytest tests/test_command.py -v`
Expected: PASS (4 passed).

- [ ] **Step 5: Commit**

```bash
git add src/multitrack_video/command.py tests/test_command.py
git commit -m "feat: add shared ffmpeg encoding/output command builder

Co-Authored-By: Claude Opus 4.8 <noreply@anthropic.com>"
```

---

## Task 4: CaptureBackend interface

**Files:**
- Create: `src/multitrack_video/backends/__init__.py`
- Create: `src/multitrack_video/backends/base.py`
- Test: `tests/test_backend.py` (interface-conformance part)

- [ ] **Step 1: Write the failing test**

`tests/test_backend.py`:

```python
import pytest

from multitrack_video.backends.base import CaptureBackend


def test_capture_backend_is_abstract():
    with pytest.raises(TypeError):
        CaptureBackend()  # cannot instantiate abstract class


def test_subclass_must_implement_all_methods():
    class Incomplete(CaptureBackend):
        name = "incomplete"

    with pytest.raises(TypeError):
        Incomplete()
```

- [ ] **Step 2: Run to verify it fails**

Run: `.venv/bin/pytest tests/test_backend.py -v`
Expected: FAIL with `ModuleNotFoundError`.

- [ ] **Step 3: Write the base interface**

`src/multitrack_video/backends/base.py`:

```python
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
```

- [ ] **Step 4: Write the factory (placeholder until Task 7 registers avfoundation)**

`src/multitrack_video/backends/__init__.py`:

```python
from __future__ import annotations

import sys

from .base import CaptureBackend


def select_backend() -> CaptureBackend:
    if sys.platform == "darwin":
        from .avfoundation import AVFoundationBackend

        return AVFoundationBackend()
    raise NotImplementedError(f"No capture backend for platform {sys.platform!r}")
```

Note: the `avfoundation` import is deferred inside the function so this module imports cleanly before Task 7 exists. Do NOT call `select_backend()` until Task 7 is done.

- [ ] **Step 5: Run to verify it passes**

Run: `.venv/bin/pytest tests/test_backend.py -v`
Expected: PASS (2 passed).

- [ ] **Step 6: Commit**

```bash
git add src/multitrack_video/backends/__init__.py src/multitrack_video/backends/base.py tests/test_backend.py
git commit -m "feat: add CaptureBackend abstract interface and factory

Co-Authored-By: Claude Opus 4.8 <noreply@anthropic.com>"
```

---

## Task 5: avfoundation device-list parser

**Files:**
- Create: `tests/fixtures/list_devices.txt`
- Create: `src/multitrack_video/backends/avfoundation.py`
- Test: `tests/test_avfoundation_parsers.py`

- [ ] **Step 1: Create the fixture**

`tests/fixtures/list_devices.txt` (captured shape of `ffmpeg -f avfoundation -list_devices true -i ""`):

```
[AVFoundation indev @ 0x7f8] AVFoundation video devices:
[AVFoundation indev @ 0x7f8] [0] FaceTime HD Camera
[AVFoundation indev @ 0x7f8] [1] Logitech BRIO
[AVFoundation indev @ 0x7f8] [2] Logitech BRIO
[AVFoundation indev @ 0x7f8] AVFoundation audio devices:
[AVFoundation indev @ 0x7f8] [0] MacBook Pro Microphone
[AVFoundation indev @ 0x7f8] [1] Logitech BRIO
```

- [ ] **Step 2: Write the failing test**

`tests/test_avfoundation_parsers.py`:

```python
from pathlib import Path

from multitrack_video.models import DeviceKind
from multitrack_video.backends.avfoundation import parse_device_list

FIXTURES = Path(__file__).parent / "fixtures"


def test_parse_device_list_splits_video_and_audio():
    text = (FIXTURES / "list_devices.txt").read_text()
    devices = parse_device_list(text)

    video = [d for d in devices if d.kind is DeviceKind.VIDEO]
    audio = [d for d in devices if d.kind is DeviceKind.AUDIO]

    assert [d.name for d in video] == ["FaceTime HD Camera", "Logitech BRIO", "Logitech BRIO"]
    assert [d.index for d in video] == [0, 1, 2]
    assert [(d.index, d.name) for d in audio] == [(0, "MacBook Pro Microphone"), (1, "Logitech BRIO")]
```

- [ ] **Step 3: Run to verify it fails**

Run: `.venv/bin/pytest tests/test_avfoundation_parsers.py -v`
Expected: FAIL with `ModuleNotFoundError`.

- [ ] **Step 4: Write the parser (start of avfoundation.py)**

`src/multitrack_video/backends/avfoundation.py`:

```python
from __future__ import annotations

import re

from ..models import Device, DeviceKind, Resolution

_LINE = re.compile(r"\[(\d+)\]\s+(.+?)\s*$")


def parse_device_list(stderr: str) -> list[Device]:
    devices: list[Device] = []
    kind: DeviceKind | None = None
    for line in stderr.splitlines():
        if "AVFoundation video devices" in line:
            kind = DeviceKind.VIDEO
            continue
        if "AVFoundation audio devices" in line:
            kind = DeviceKind.AUDIO
            continue
        if kind is None:
            continue
        match = _LINE.search(line)
        if match:
            devices.append(
                Device(name=match.group(2), index=int(match.group(1)), kind=kind)
            )
    return devices
```

- [ ] **Step 5: Run to verify it passes**

Run: `.venv/bin/pytest tests/test_avfoundation_parsers.py -v`
Expected: PASS (1 passed).

- [ ] **Step 6: Commit**

```bash
git add tests/fixtures/list_devices.txt src/multitrack_video/backends/avfoundation.py tests/test_avfoundation_parsers.py
git commit -m "feat: parse avfoundation device list

Co-Authored-By: Claude Opus 4.8 <noreply@anthropic.com>"
```

---

## Task 6: avfoundation supported-modes parser and audio matching

**Files:**
- Create: `tests/fixtures/supported_modes.txt`
- Modify: `src/multitrack_video/backends/avfoundation.py` (add `parse_supported_modes`, `match_audio_by_name`)
- Modify: `tests/test_avfoundation_parsers.py` (add tests)

- [ ] **Step 1: Create the fixture**

`tests/fixtures/supported_modes.txt` (shape of avfoundation's error dump when an unsupported `-video_size` is requested):

```
[avfoundation @ 0x123] Selected video size (1x1) is not supported by the device.
[avfoundation @ 0x123] Supported modes:
[avfoundation @ 0x123]   320x240@[1.000000 30.000000]fps
[avfoundation @ 0x123]   640x480@[1.000000 30.000000]fps
[avfoundation @ 0x123]   1280x720@[1.000000 30.000000]fps
[avfoundation @ 0x123]   1280x720@[1.000000 60.000000]fps
[avfoundation @ 0x123]   1920x1080@[1.000000 30.000000]fps
```

- [ ] **Step 2: Write the failing tests (append to test file)**

Append to `tests/test_avfoundation_parsers.py`:

```python
from multitrack_video.models import Device, Resolution
from multitrack_video.backends.avfoundation import (
    parse_supported_modes,
    match_audio_by_name,
)


def test_parse_supported_modes_dedupes():
    text = (FIXTURES / "supported_modes.txt").read_text()
    modes = parse_supported_modes(text)
    assert modes == [
        Resolution(320, 240),
        Resolution(640, 480),
        Resolution(1280, 720),
        Resolution(1920, 1080),
    ]


def test_parse_supported_modes_empty():
    assert parse_supported_modes("no modes here") == []


def _audio(name, index):
    return Device(name=name, index=index, kind=DeviceKind.AUDIO)


def test_match_audio_exact_name():
    audio = [_audio("MacBook Pro Microphone", 0), _audio("Logitech BRIO", 1)]
    assert match_audio_by_name("Logitech BRIO", audio) == audio[1]


def test_match_audio_substring():
    audio = [_audio("Logitech BRIO Audio", 0)]
    assert match_audio_by_name("Logitech BRIO", audio) == audio[0]


def test_match_audio_none():
    audio = [_audio("MacBook Pro Microphone", 0)]
    assert match_audio_by_name("FaceTime HD Camera", audio) is None
```

- [ ] **Step 3: Run to verify it fails**

Run: `.venv/bin/pytest tests/test_avfoundation_parsers.py -v`
Expected: FAIL with `ImportError: cannot import name 'parse_supported_modes'`.

- [ ] **Step 4: Add the implementations (append to avfoundation.py)**

Append to `src/multitrack_video/backends/avfoundation.py`:

```python
_MODE = re.compile(r"(\d+)x(\d+)@")


def parse_supported_modes(stderr: str) -> list[Resolution]:
    seen: set[Resolution] = set()
    modes: list[Resolution] = []
    for match in _MODE.finditer(stderr):
        res = Resolution(int(match.group(1)), int(match.group(2)))
        if res not in seen:
            seen.add(res)
            modes.append(res)
    return modes


def match_audio_by_name(
    camera_name: str, audio_devices: list[Device]
) -> Device | None:
    for device in audio_devices:
        if device.name == camera_name:
            return device
    for device in audio_devices:
        if camera_name in device.name or device.name in camera_name:
            return device
    return None
```

- [ ] **Step 5: Run to verify it passes**

Run: `.venv/bin/pytest tests/test_avfoundation_parsers.py -v`
Expected: PASS (6 passed).

- [ ] **Step 6: Commit**

```bash
git add tests/fixtures/supported_modes.txt src/multitrack_video/backends/avfoundation.py tests/test_avfoundation_parsers.py
git commit -m "feat: parse avfoundation supported modes and match audio by name

Co-Authored-By: Claude Opus 4.8 <noreply@anthropic.com>"
```

---

## Task 7: AVFoundationBackend class

**Files:**
- Modify: `src/multitrack_video/backends/avfoundation.py` (add `AVFoundationBackend`, `_default_runner`)
- Modify: `tests/test_backend.py` (add backend behavior tests)

- [ ] **Step 1: Write the failing tests (append to test_backend.py)**

Append to `tests/test_backend.py`:

```python
from pathlib import Path

from multitrack_video.models import Device, DeviceKind, Resolution
from multitrack_video.backends.avfoundation import AVFoundationBackend

FIXTURES = Path(__file__).parent / "fixtures"


def make_backend(stderr_by_call):
    """Runner returns queued stderr strings in order."""
    calls = list(stderr_by_call)

    def runner(args):
        return calls.pop(0)

    return AVFoundationBackend(runner=runner)


def test_list_devices_uses_runner():
    text = (FIXTURES / "list_devices.txt").read_text()
    backend = make_backend([text])
    devices = backend.list_devices()
    assert any(d.name == "FaceTime HD Camera" and d.kind is DeviceKind.VIDEO for d in devices)


def test_build_input_args_video_only():
    backend = AVFoundationBackend(runner=lambda args: "")
    video = Device("Cam", 1, DeviceKind.VIDEO)
    args = backend.build_input_args(video, None, None, 30)
    assert args == ["-f", "avfoundation", "-framerate", "30", "-i", "1"]


def test_build_input_args_with_audio_and_resolution():
    backend = AVFoundationBackend(runner=lambda args: "")
    video = Device("Cam", 1, DeviceKind.VIDEO)
    audio = Device("Cam", 2, DeviceKind.AUDIO)
    args = backend.build_input_args(video, audio, Resolution(1280, 720), 30)
    assert args == [
        "-f", "avfoundation", "-framerate", "30",
        "-video_size", "1280x720", "-i", "1:2",
    ]


def test_probe_supported_modes():
    text = (FIXTURES / "supported_modes.txt").read_text()
    backend = make_backend([text])
    modes = backend.probe_supported_modes(Device("Cam", 0, DeviceKind.VIDEO))
    assert Resolution(1280, 720) in modes


def test_match_audio_delegates():
    backend = AVFoundationBackend(runner=lambda args: "")
    audio = [Device("Cam", 3, DeviceKind.AUDIO)]
    assert backend.match_audio("Cam", audio) == audio[0]
```

- [ ] **Step 2: Run to verify it fails**

Run: `.venv/bin/pytest tests/test_backend.py -v`
Expected: FAIL with `ImportError: cannot import name 'AVFoundationBackend'`.

- [ ] **Step 3: Add the backend class (append to avfoundation.py)**

Append to `src/multitrack_video/backends/avfoundation.py`:

```python
import subprocess
from collections.abc import Callable

from .base import CaptureBackend

FFMPEG = "ffmpeg"


def _default_runner(args: list[str]) -> str:
    proc = subprocess.run(
        [FFMPEG, *args], capture_output=True, text=True, check=False
    )
    return proc.stderr


class AVFoundationBackend(CaptureBackend):
    name = "avfoundation"
    default_framerate = 30

    def __init__(self, runner: Callable[[list[str]], str] = _default_runner) -> None:
        self._runner = runner

    def list_devices(self) -> list[Device]:
        stderr = self._runner(["-f", "avfoundation", "-list_devices", "true", "-i", ""])
        return parse_device_list(stderr)

    def match_audio(
        self, camera_name: str, audio_devices: list[Device]
    ) -> Device | None:
        return match_audio_by_name(camera_name, audio_devices)

    def probe_supported_modes(self, camera: Device) -> list[Resolution]:
        stderr = self._runner(
            ["-f", "avfoundation", "-video_size", "1x1", "-i", str(camera.index)]
        )
        return parse_supported_modes(stderr)

    def build_input_args(
        self,
        video: Device,
        audio: Device | None,
        resolution: Resolution | None,
        framerate: int,
    ) -> list[str]:
        address = str(video.index) if audio is None else f"{video.index}:{audio.index}"
        args = ["-f", "avfoundation", "-framerate", str(framerate)]
        if resolution is not None:
            args += ["-video_size", str(resolution)]
        args += ["-i", address]
        return args
```

- [ ] **Step 4: Run to verify it passes**

Run: `.venv/bin/pytest tests/test_backend.py -v`
Expected: PASS (7 passed).

- [ ] **Step 5: Commit**

```bash
git add src/multitrack_video/backends/avfoundation.py tests/test_backend.py
git commit -m "feat: add AVFoundationBackend with injectable ffmpeg runner

Co-Authored-By: Claude Opus 4.8 <noreply@anthropic.com>"
```

---

## Task 8: Fake ffmpeg stub + shared test fixtures

**Files:**
- Create: `tests/fake_ffmpeg.py`
- Create: `tests/conftest.py`
- Test: `tests/test_fake_ffmpeg.py`

- [ ] **Step 1: Write the fake ffmpeg script**

`tests/fake_ffmpeg.py` (behaves enough like ffmpeg for subprocess tests: writes the output file — always the last argv — runs until SIGINT/SIGTERM, or fails/ends early per env vars):

```python
#!/usr/bin/env python3
"""Minimal ffmpeg stand-in for tests.

Env controls:
  FAKE_FFMPEG_FAIL=1        -> write an error to stderr and exit 1 immediately.
  FAKE_FFMPEG_DURATION=<s>  -> run for <s> seconds then exit 0 (natural end).
Otherwise: run until SIGINT/SIGTERM, then exit 0.
The output file is always the final command-line argument.
"""
import os
import signal
import sys
import time


def main() -> None:
    output = sys.argv[-1]

    if os.environ.get("FAKE_FFMPEG_FAIL") == "1":
        sys.stderr.write("fake ffmpeg: Input/output error (device busy)\n")
        sys.exit(1)

    running = {"go": True}

    def _stop(_signum, _frame):
        running["go"] = False

    signal.signal(signal.SIGINT, _stop)
    signal.signal(signal.SIGTERM, _stop)

    duration = os.environ.get("FAKE_FFMPEG_DURATION")
    deadline = time.time() + float(duration) if duration else None

    with open(output, "wb") as handle:
        handle.write(b"FAKE-MKV\n")
        handle.flush()
        while running["go"]:
            if deadline is not None and time.time() >= deadline:
                break
            handle.write(b"frame\n")
            handle.flush()
            time.sleep(0.02)

    sys.exit(0)


if __name__ == "__main__":
    main()
```

- [ ] **Step 2: Write shared fixtures**

`tests/conftest.py`:

```python
import sys
from pathlib import Path

import pytest

from multitrack_video.models import Device, DeviceKind, Resolution
from multitrack_video.backends.base import CaptureBackend

FAKE_FFMPEG = str(Path(__file__).parent / "fake_ffmpeg.py")


@pytest.fixture
def fake_ffmpeg() -> list[str]:
    """Command prefix that runs the fake ffmpeg via the current interpreter."""
    return [sys.executable, FAKE_FFMPEG]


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


@pytest.fixture
def fake_backend() -> FakeBackend:
    return FakeBackend()
```

Note: `assemble_command` uses the fake as `ffmpeg=`. The fake's binary is `[sys.executable, fake_ffmpeg.py]` — two tokens. Since `assemble_command` takes a single `ffmpeg` string, the manager (Task 12) is given `ffmpeg_bin` and prepends the interpreter itself; see Task 12 note. For the Recorder test (Task 9) we build the command list directly.

- [ ] **Step 3: Write the test**

`tests/test_fake_ffmpeg.py`:

```python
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
```

- [ ] **Step 4: Run to verify it passes**

Run: `.venv/bin/pytest tests/test_fake_ffmpeg.py -v`
Expected: PASS (2 passed).

- [ ] **Step 5: Commit**

```bash
git add tests/fake_ffmpeg.py tests/conftest.py tests/test_fake_ffmpeg.py
git commit -m "test: add fake ffmpeg stub and shared backend fixtures

Co-Authored-By: Claude Opus 4.8 <noreply@anthropic.com>"
```

---

## Task 9: Recorder

**Files:**
- Create: `src/multitrack_video/recorder.py`
- Test: `tests/test_recorder.py`

- [ ] **Step 1: Write the failing tests**

`tests/test_recorder.py`:

```python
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
```

- [ ] **Step 2: Run to verify it fails**

Run: `.venv/bin/pytest tests/test_recorder.py -v`
Expected: FAIL with `ModuleNotFoundError`.

- [ ] **Step 3: Write the implementation**

`src/multitrack_video/recorder.py`:

```python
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
```

- [ ] **Step 4: Run to verify it passes**

Run: `.venv/bin/pytest tests/test_recorder.py -v`
Expected: PASS (3 passed).

- [ ] **Step 5: Commit**

```bash
git add src/multitrack_video/recorder.py tests/test_recorder.py
git commit -m "feat: add Recorder subprocess wrapper with graceful stop

Co-Authored-By: Claude Opus 4.8 <noreply@anthropic.com>"
```

---

## Task 10: Camera disambiguation and diff helpers

**Files:**
- Create: `src/multitrack_video/monitor.py` (pure helpers only in this task)
- Test: `tests/test_monitor.py` (helper tests)

- [ ] **Step 1: Write the failing tests**

`tests/test_monitor.py`:

```python
from multitrack_video.models import Device, DeviceKind
from multitrack_video.monitor import disambiguate, camera_names, diff_cameras


def _v(name, index):
    return Device(name=name, index=index, kind=DeviceKind.VIDEO)


def test_disambiguate_unique_names_unchanged():
    devices = [_v("A", 0), _v("B", 1)]
    assert [name for name, _ in disambiguate(devices)] == ["A", "B"]


def test_disambiguate_duplicate_names_get_suffix():
    devices = [_v("Cam", 0), _v("Cam", 1)]
    assert [name for name, _ in disambiguate(devices)] == ["Cam #1", "Cam #2"]


def test_camera_names_filters_video_only():
    devices = [_v("A", 0), Device("Mic", 0, DeviceKind.AUDIO)]
    assert camera_names(devices) == ["A"]


def test_diff_cameras_added_and_removed():
    added, removed = diff_cameras({"A", "B"}, {"B", "C"})
    assert added == {"C"}
    assert removed == {"A"}
```

- [ ] **Step 2: Run to verify it fails**

Run: `.venv/bin/pytest tests/test_monitor.py -v`
Expected: FAIL with `ModuleNotFoundError`.

- [ ] **Step 3: Write the helpers**

`src/multitrack_video/monitor.py`:

```python
from __future__ import annotations

from .models import Device, DeviceKind


def disambiguate(devices: list[Device]) -> list[tuple[str, Device]]:
    """Return (display_name, device) pairs, suffixing duplicate raw names."""
    counts: dict[str, int] = {}
    for device in devices:
        counts[device.name] = counts.get(device.name, 0) + 1

    running: dict[str, int] = {}
    result: list[tuple[str, Device]] = []
    for device in devices:
        if counts[device.name] > 1:
            running[device.name] = running.get(device.name, 0) + 1
            display = f"{device.name} #{running[device.name]}"
        else:
            display = device.name
        result.append((display, device))
    return result


def camera_names(devices: list[Device]) -> list[str]:
    video = [d for d in devices if d.kind is DeviceKind.VIDEO]
    return [name for name, _ in disambiguate(video)]


def diff_cameras(old: set[str], new: set[str]) -> tuple[set[str], set[str]]:
    """Return (added, removed) camera-name sets."""
    return (new - old, old - new)
```

- [ ] **Step 4: Run to verify it passes**

Run: `.venv/bin/pytest tests/test_monitor.py -v`
Expected: PASS (4 passed).

- [ ] **Step 5: Commit**

```bash
git add src/multitrack_video/monitor.py tests/test_monitor.py
git commit -m "feat: add camera disambiguation and diff helpers

Co-Authored-By: Claude Opus 4.8 <noreply@anthropic.com>"
```

---

## Task 11: DeviceMonitor async worker

**Files:**
- Modify: `src/multitrack_video/monitor.py` (add `DeviceMonitor`)
- Modify: `tests/test_monitor.py` (add async worker test)

- [ ] **Step 1: Write the failing test (append)**

Append to `tests/test_monitor.py`:

```python
import asyncio

import pytest

from multitrack_video.monitor import DeviceMonitor


class ScriptedBackend:
    """Yields a new device-name set on each list_devices() call."""

    def __init__(self, frames):
        self._frames = list(frames)
        self._i = 0

    def list_devices(self):
        frame = self._frames[min(self._i, len(self._frames) - 1)]
        self._i += 1
        return [_v(name, idx) for idx, name in enumerate(frame)]


async def test_monitor_emits_added_and_removed():
    backend = ScriptedBackend([["A"], ["A", "B"], ["B"]])
    added, removed = [], []
    monitor = DeviceMonitor(
        backend,
        on_added=added.append,
        on_removed=removed.append,
        interval=0.01,
    )
    task = asyncio.create_task(monitor.run())
    await asyncio.sleep(0.1)
    monitor.stop()
    await task

    assert "A" in added and "B" in added
    assert "A" in removed
```

- [ ] **Step 2: Run to verify it fails**

Run: `.venv/bin/pytest tests/test_monitor.py::test_monitor_emits_added_and_removed -v`
Expected: FAIL with `ImportError: cannot import name 'DeviceMonitor'`.

- [ ] **Step 3: Add the worker (append to monitor.py)**

Append to `src/multitrack_video/monitor.py`:

```python
import asyncio
from collections.abc import Callable


class DeviceMonitor:
    def __init__(
        self,
        backend,
        on_added: Callable[[str], None],
        on_removed: Callable[[str], None],
        interval: float = 2.0,
    ) -> None:
        self._backend = backend
        self._on_added = on_added
        self._on_removed = on_removed
        self._interval = interval
        self._stop = asyncio.Event()

    def stop(self) -> None:
        self._stop.set()

    async def run(self) -> None:
        known: set[str] = set()
        while not self._stop.is_set():
            try:
                devices = await asyncio.to_thread(self._backend.list_devices)
                current = set(camera_names(devices))
                added, removed = diff_cameras(known, current)
                for name in sorted(added):
                    self._on_added(name)
                for name in sorted(removed):
                    self._on_removed(name)
                known = current
            except Exception:  # never let polling kill the app
                pass
            try:
                await asyncio.wait_for(self._stop.wait(), timeout=self._interval)
            except asyncio.TimeoutError:
                pass
```

Note: `camera_names` and `diff_cameras` are already defined above in this module.

- [ ] **Step 4: Run to verify it passes**

Run: `.venv/bin/pytest tests/test_monitor.py -v`
Expected: PASS (5 passed).

- [ ] **Step 5: Commit**

```bash
git add src/multitrack_video/monitor.py tests/test_monitor.py
git commit -m "feat: add DeviceMonitor polling worker

Co-Authored-By: Claude Opus 4.8 <noreply@anthropic.com>"
```

---

## Task 12: RecordingManager

**Files:**
- Create: `src/multitrack_video/manager.py`
- Test: `tests/test_manager.py`

Note on running the fake ffmpeg through the manager: `assemble_command` takes a single `ffmpeg` string, but the fake needs `[python, fake_ffmpeg.py]`. The manager therefore accepts `ffmpeg_bin: list[str] | str` and normalizes it to a list, prepending it before the assembled args. Tests pass `ffmpeg_bin=[sys.executable, FAKE]`.

- [ ] **Step 1: Write the failing tests**

`tests/test_manager.py`:

```python
import asyncio
import sys
from pathlib import Path

import pytest

from multitrack_video.manager import RecordingManager
from multitrack_video.models import RecordingStatus, Resolution
from tests.conftest import FakeBackend

FAKE = str(Path(__file__).parent / "fake_ffmpeg.py")


def make_manager(tmp_path, backend=None):
    return RecordingManager(
        backend or FakeBackend(),
        output_dir=tmp_path / "recordings",
        ffmpeg_bin=[sys.executable, FAKE],
    )


async def test_add_camera_creates_idle_state(tmp_path):
    mgr = make_manager(tmp_path)
    mgr.add_camera("Cam A")
    assert mgr.cameras["Cam A"].status is RecordingStatus.IDLE


async def test_start_and_stop_camera(tmp_path):
    mgr = make_manager(tmp_path)
    mgr.add_camera("Cam A")
    await mgr.start_camera("Cam A")
    assert mgr.cameras["Cam A"].status is RecordingStatus.RECORDING
    await asyncio.sleep(0.1)
    await mgr.stop_camera("Cam A")
    assert mgr.cameras["Cam A"].status is RecordingStatus.IDLE
    assert Path(mgr.cameras["Cam A"].last_output).exists()


async def test_disabled_camera_does_not_start(tmp_path):
    mgr = make_manager(tmp_path)
    mgr.add_camera("Cam A")
    mgr.toggle_enabled("Cam A")
    assert mgr.cameras["Cam A"].enabled is False
    await mgr.start_camera("Cam A")
    assert mgr.cameras["Cam A"].status is RecordingStatus.IDLE


async def test_disabling_recording_camera_stops_it(tmp_path):
    mgr = make_manager(tmp_path)
    mgr.add_camera("Cam A")
    await mgr.start_camera("Cam A")
    await asyncio.sleep(0.05)
    mgr.toggle_enabled("Cam A")
    await asyncio.sleep(0.1)
    assert mgr.cameras["Cam A"].status is RecordingStatus.IDLE


async def test_remove_recording_camera_marks_disconnected(tmp_path):
    mgr = make_manager(tmp_path)
    mgr.add_camera("Cam A")
    await mgr.start_camera("Cam A")
    await asyncio.sleep(0.05)
    mgr.remove_camera("Cam A")
    await asyncio.sleep(0.1)
    assert mgr.cameras["Cam A"].status is RecordingStatus.DISCONNECTED
    assert Path(mgr.cameras["Cam A"].last_output).exists()


async def test_remove_idle_camera_drops_it(tmp_path):
    mgr = make_manager(tmp_path)
    mgr.add_camera("Cam A")
    mgr.remove_camera("Cam A")
    assert "Cam A" not in mgr.cameras


async def test_load_modes_populates_supported(tmp_path):
    mgr = make_manager(tmp_path)
    mgr.add_camera("Cam A")
    await mgr.load_modes("Cam A")
    assert Resolution(1280, 720) in mgr.cameras["Cam A"].supported_modes
```

- [ ] **Step 2: Run to verify it fails**

Run: `.venv/bin/pytest tests/test_manager.py -v`
Expected: FAIL with `ModuleNotFoundError`.

- [ ] **Step 3: Write the implementation**

`src/multitrack_video/manager.py`:

```python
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
        command = [
            *self._ffmpeg_bin[1:],  # extra tokens after the binary (e.g. script path)
            *assemble_command(
                input_args, str(out), audio_device is not None, ffmpeg=self._ffmpeg_bin[0]
            )[1:],
        ]
        command = [self._ffmpeg_bin[0], *command]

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
```

Note: the `command` construction above normalizes a possibly multi-token `ffmpeg_bin` (e.g. `[python, fake_ffmpeg.py]`) into a single argv by taking `assemble_command(...)` and swapping its first element (`"ffmpeg"`) for the real binary tokens. In production `ffmpeg_bin="ffmpeg"` so it collapses to a normal `ffmpeg ...` command.

- [ ] **Step 4: Run to verify it passes**

Run: `.venv/bin/pytest tests/test_manager.py -v`
Expected: PASS (7 passed).

- [ ] **Step 5: Commit**

```bash
git add src/multitrack_video/manager.py tests/test_manager.py
git commit -m "feat: add RecordingManager with start/stop, enable/disable, disconnect

Co-Authored-By: Claude Opus 4.8 <noreply@anthropic.com>"
```

---

## Task 13: Settings screen (resolution picker)

**Files:**
- Create: `src/multitrack_video/settings_screen.py`
- Test: `tests/test_app.py` (settings-screen portion)

- [ ] **Step 1: Write the failing test**

`tests/test_app.py` (first portion — the screen selection logic):

```python
from multitrack_video.models import CameraState, Resolution
from multitrack_video.settings_screen import resolution_options


def test_resolution_options_includes_default_first():
    cam = CameraState(name="Cam", supported_modes=[Resolution(640, 480), Resolution(1280, 720)])
    options = resolution_options(cam)
    assert options[0] == ("Default (camera native)", None)
    assert ("1280x720", Resolution(1280, 720)) in options


def test_resolution_options_empty_modes():
    cam = CameraState(name="Cam")
    options = resolution_options(cam)
    assert options == [("Default (camera native)", None)]
```

- [ ] **Step 2: Run to verify it fails**

Run: `.venv/bin/pytest tests/test_app.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'multitrack_video.settings_screen'`.

- [ ] **Step 3: Write the settings screen**

`src/multitrack_video/settings_screen.py`:

```python
from __future__ import annotations

from textual.app import ComposeResult
from textual.containers import Vertical
from textual.screen import ModalScreen
from textual.widgets import Label, ListItem, ListView

from .models import CameraState, Resolution


def resolution_options(cam: CameraState) -> list[tuple[str, Resolution | None]]:
    options: list[tuple[str, Resolution | None]] = [("Default (camera native)", None)]
    for mode in cam.supported_modes:
        options.append((str(mode), mode))
    return options


class ResolutionScreen(ModalScreen[tuple[bool, Resolution | None]]):
    """Modal to pick a resolution. Dismisses with (changed, resolution)."""

    BINDINGS = [("escape", "cancel", "Cancel")]

    def __init__(self, cam: CameraState) -> None:
        super().__init__()
        self._options = resolution_options(cam)
        self._camera_name = cam.name

    def compose(self) -> ComposeResult:
        with Vertical(id="settings-box"):
            yield Label(f"Resolution — {self._camera_name}")
            yield ListView(
                *[ListItem(Label(label), id=f"opt-{i}") for i, (label, _) in enumerate(self._options)]
            )

    def on_list_view_selected(self, event: ListView.Selected) -> None:
        index = int(event.item.id.removeprefix("opt-"))
        _, resolution = self._options[index]
        self.dismiss((True, resolution))

    def action_cancel(self) -> None:
        self.dismiss((False, None))
```

- [ ] **Step 4: Run to verify it passes**

Run: `.venv/bin/pytest tests/test_app.py -v`
Expected: PASS (2 passed).

- [ ] **Step 5: Commit**

```bash
git add src/multitrack_video/settings_screen.py tests/test_app.py
git commit -m "feat: add resolution picker modal screen

Co-Authored-By: Claude Opus 4.8 <noreply@anthropic.com>"
```

---

## Task 14: Textual App

**Files:**
- Create: `src/multitrack_video/app.py`
- Modify: `tests/test_app.py` (add pilot tests)

- [ ] **Step 1: Write the failing tests (append)**

Append to `tests/test_app.py`:

```python
import asyncio
import sys
from pathlib import Path

import pytest

from multitrack_video.app import MultitrackApp
from multitrack_video.models import RecordingStatus
from tests.conftest import FakeBackend

FAKE = str(Path(__file__).parent / "fake_ffmpeg.py")


def make_app(tmp_path):
    app = MultitrackApp(output_dir=tmp_path / "recordings", backend=FakeBackend())
    app.manager_ffmpeg_bin = [sys.executable, FAKE]
    return app


async def test_app_populates_camera_rows(tmp_path):
    app = make_app(tmp_path)
    async with app.run_test() as pilot:
        await asyncio.sleep(0.1)  # allow one monitor poll
        assert "Cam A" in app.manager.cameras
        assert "Cam B" in app.manager.cameras


async def test_app_start_key_records_selected(tmp_path):
    app = make_app(tmp_path)
    async with app.run_test() as pilot:
        await asyncio.sleep(0.1)
        app.selected_camera = "Cam A"
        await pilot.press("s")
        await asyncio.sleep(0.1)
        assert app.manager.cameras["Cam A"].status is RecordingStatus.RECORDING
        await pilot.press("x")
        await asyncio.sleep(0.1)
        assert app.manager.cameras["Cam A"].status is RecordingStatus.IDLE
```

- [ ] **Step 2: Run to verify it fails**

Run: `.venv/bin/pytest tests/test_app.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'multitrack_video.app'`.

- [ ] **Step 3: Write the app**

`src/multitrack_video/app.py`:

```python
from __future__ import annotations

from pathlib import Path

from textual.app import App, ComposeResult
from textual.widgets import DataTable, Footer, Header, Static

from .backends import select_backend
from .backends.base import CaptureBackend
from .manager import RecordingManager
from .models import RecordingStatus
from .monitor import DeviceMonitor
from .settings_screen import ResolutionScreen

_STATUS_LABEL = {
    RecordingStatus.IDLE: "idle",
    RecordingStatus.RECORDING: "● REC",
    RecordingStatus.ERROR: "error",
    RecordingStatus.DISCONNECTED: "disconnected",
}


class MultitrackApp(App):
    CSS = """
    #status { height: 1; color: $text-muted; }
    #settings-box { width: 50; height: auto; background: $panel; border: solid $accent; padding: 1; }
    """

    BINDINGS = [
        ("s", "start", "Start"),
        ("x", "stop", "Stop"),
        ("a", "start_all", "Start all"),
        ("X", "stop_all", "Stop all"),
        ("d", "toggle_enabled", "Enable/Disable"),
        ("c", "settings", "Resolution"),
        ("q", "quit_app", "Quit"),
    ]

    def __init__(self, output_dir: Path, backend: CaptureBackend | None = None) -> None:
        super().__init__()
        self._backend = backend or select_backend()
        self._output_dir = Path(output_dir)
        # Overridable by tests before mount:
        self.manager_ffmpeg_bin: list[str] | str = "ffmpeg"
        self.manager: RecordingManager | None = None
        self.monitor: DeviceMonitor | None = None
        self.selected_camera: str | None = None

    def compose(self) -> ComposeResult:
        yield Header(show_clock=True)
        table = DataTable(id="cameras", cursor_type="row")
        table.add_columns("Camera", "Status", "Elapsed", "Resolution", "File")
        yield table
        yield Static("", id="status")
        yield Footer()

    def on_mount(self) -> None:
        self.manager = RecordingManager(
            self._backend, self._output_dir, ffmpeg_bin=self.manager_ffmpeg_bin
        )
        self.monitor = DeviceMonitor(
            self._backend,
            on_added=self._on_camera_added,
            on_removed=self._on_camera_removed,
            interval=2.0,
        )
        self.run_worker(self.monitor.run(), exclusive=False, name="monitor")
        self.set_interval(0.5, self._refresh_table)

    # -- monitor callbacks ----------------------------------------------------

    def _on_camera_added(self, name: str) -> None:
        self.manager.add_camera(name)
        if self.selected_camera is None:
            self.selected_camera = name
        self._set_status(f"Connected: {name}")

    def _on_camera_removed(self, name: str) -> None:
        self.manager.remove_camera(name)
        self._set_status(f"Disconnected: {name}")

    # -- rendering ------------------------------------------------------------

    def _refresh_table(self) -> None:
        table = self.query_one("#cameras", DataTable)
        table.clear()
        if not self.manager.cameras:
            self._set_status(
                "No cameras detected. If this persists, grant Camera & Microphone "
                "access in System Settings → Privacy & Security, then relaunch."
            )
        for name, cam in self.manager.cameras.items():
            recorder = self.manager._recorders.get(name)
            elapsed = f"{recorder.elapsed():.0f}s" if recorder else "-"
            resolution = str(cam.resolution) if cam.resolution else "default"
            file_cell = Path(cam.last_output).name if cam.last_output else "-"
            label = _STATUS_LABEL[cam.status]
            if not cam.enabled:
                label = f"[disabled] {label}"
            table.add_row(name, label, elapsed, resolution, file_cell, key=name)

    def _set_status(self, message: str) -> None:
        self.query_one("#status", Static).update(message)

    def _current_camera(self) -> str | None:
        table = self.query_one("#cameras", DataTable)
        if table.row_count and table.cursor_row is not None:
            try:
                row_key = table.coordinate_to_cell_key((table.cursor_row, 0)).row_key
                return row_key.value
            except Exception:
                pass
        return self.selected_camera

    # -- actions --------------------------------------------------------------

    async def action_start(self) -> None:
        name = self._current_camera()
        if name:
            await self.manager.start_camera(name)

    async def action_stop(self) -> None:
        name = self._current_camera()
        if name:
            await self.manager.stop_camera(name)

    async def action_start_all(self) -> None:
        await self.manager.start_all()

    async def action_stop_all(self) -> None:
        await self.manager.stop_all()

    def action_toggle_enabled(self) -> None:
        name = self._current_camera()
        if name:
            self.manager.toggle_enabled(name)

    async def action_settings(self) -> None:
        name = self._current_camera()
        if not name:
            return
        await self.manager.load_modes(name)
        cam = self.manager.cameras[name]

        def _apply(result) -> None:
            changed, resolution = result
            if changed:
                cam.resolution = resolution

        await self.push_screen(ResolutionScreen(cam), _apply)

    async def action_quit_app(self) -> None:
        if self.monitor:
            self.monitor.stop()
        if self.manager:
            await self.manager.stop_all()
        self.exit()
```

- [ ] **Step 4: Run to verify it passes**

Run: `.venv/bin/pytest tests/test_app.py -v`
Expected: PASS (4 passed).

- [ ] **Step 5: Commit**

```bash
git add src/multitrack_video/app.py tests/test_app.py
git commit -m "feat: add Textual TUI app with live camera table and key actions

Co-Authored-By: Claude Opus 4.8 <noreply@anthropic.com>"
```

---

## Task 15: CLI entrypoint

**Files:**
- Create: `src/multitrack_video/cli.py`
- Test: `tests/test_cli.py`

- [ ] **Step 1: Write the failing tests**

`tests/test_cli.py`:

```python
from pathlib import Path

from multitrack_video.cli import parse_args


def test_default_output_dir():
    args = parse_args([])
    assert args.output == Path("recordings")


def test_custom_output_dir():
    args = parse_args(["-o", "/data/caps"])
    assert args.output == Path("/data/caps")


def test_long_flag():
    args = parse_args(["--output", "clips"])
    assert args.output == Path("clips")
```

- [ ] **Step 2: Run to verify it fails**

Run: `.venv/bin/pytest tests/test_cli.py -v`
Expected: FAIL with `ModuleNotFoundError`.

- [ ] **Step 3: Write the CLI**

`src/multitrack_video/cli.py`:

```python
from __future__ import annotations

import argparse
from pathlib import Path


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="multitrack-video",
        description="Record H.264 video from multiple cameras at once.",
    )
    parser.add_argument(
        "-o",
        "--output",
        type=Path,
        default=Path("recordings"),
        help="Directory to save recordings (default: ./recordings).",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    from .app import MultitrackApp

    MultitrackApp(output_dir=args.output).run()
    return 0
```

- [ ] **Step 4: Run to verify it passes**

Run: `.venv/bin/pytest tests/test_cli.py -v`
Expected: PASS (3 passed).

- [ ] **Step 5: Commit**

```bash
git add src/multitrack_video/cli.py tests/test_cli.py
git commit -m "feat: add CLI entrypoint with --output flag

Co-Authored-By: Claude Opus 4.8 <noreply@anthropic.com>"
```

---

## Task 16: Full suite, README, and manual verification

**Files:**
- Create: `README.md`

- [ ] **Step 1: Run the entire test suite**

Run: `.venv/bin/pytest -v`
Expected: PASS (all tests from Tasks 0–15 green).

- [ ] **Step 2: Write the README**

`README.md`:

```markdown
# multitrack-video

A macOS command-line TUI that records H.264 video (CRF 18) from multiple
cameras at once, with live connect/disconnect handling.

## Requirements
- macOS
- `ffmpeg` on PATH (`brew install ffmpeg`)
- Python 3.11+

## Install
```bash
python3 -m venv .venv
.venv/bin/pip install -e .
```

## Run
```bash
.venv/bin/multitrack-video            # saves to ./recordings
.venv/bin/multitrack-video -o /path   # custom output directory
```

On first launch macOS will prompt for Camera and Microphone access; grant it
in System Settings → Privacy & Security if you miss the prompt.

## Controls
| Key | Action |
|-----|--------|
| ↑ / ↓ | Select camera |
| s / x | Start / stop selected |
| a / X | Start all / stop all |
| d | Enable / disable selected |
| c | Choose resolution |
| q | Quit (finalizes all recordings) |

Recordings are written as `<camera>_<timestamp>.mkv`.
```

- [ ] **Step 3: Manual smoke test (real hardware)**

Run: `.venv/bin/multitrack-video -o /tmp/mtv-test`
Verify by hand:
1. The built-in camera (and any USB cameras) appear in the table.
2. Press `s` on a camera → status shows `● REC`, elapsed advances.
3. Press `x` → status returns to `idle`; a `.mkv` exists in `/tmp/mtv-test` and plays.
4. Plug in a USB camera → it appears within ~2s. Unplug one that is recording → its recording stops and the file remains playable.
5. Press `q` → app exits cleanly with all files finalized.

(If no hardware is available, note this step as skipped — the automated suite covers logic against the fake backend.)

- [ ] **Step 4: Commit**

```bash
git add README.md
git commit -m "docs: add README with usage and controls

Co-Authored-By: Claude Opus 4.8 <noreply@anthropic.com>"
```

- [ ] **Step 5: Push**

```bash
git push
```

---

## Notes for the Implementer

- **TDD discipline:** every task writes the test first, watches it fail, then implements. Do not batch.
- **avfoundation fixtures:** the captured `list_devices.txt` / `supported_modes.txt` reflect the observed ffmpeg output shape. If a real device dump differs, update the fixture and the regex together — keep them in sync.
- **Do not cache device indices:** always re-list at start time (the manager already does this). Indices shift when devices connect/disconnect.
- **Graceful stop:** the Recorder relies on ffmpeg finalizing on SIGINT. MKV tolerates abrupt termination too, so a killed process still yields a playable file.
- **Textual version drift:** `DataTable` row-key APIs vary across Textual versions. If `coordinate_to_cell_key` is unavailable, fall back to tracking the selected row via `RowSelected`/`RowHighlighted` events into `self.selected_camera`.

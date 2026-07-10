# Linux `v4l2` Capture Backend — Design

**Date:** 2026-07-10
**Status:** Implemented (parsers/backend done and unit-tested on macOS; awaiting real-hardware verification on Linux — see *Testing & the macOS-constraint hand-off*)

## Overview

Add a Linux capture backend so `multitrack-video` runs on Linux as well as macOS.
It implements the existing `CaptureBackend` interface as `V4l2Backend`, selected
automatically when `sys.platform` starts with `"linux"`. Video is captured from
v4l2 (`/dev/videoN`), audio from PulseAudio/PipeWire (`-f pulse`), device
enumeration and resolution probing come from `v4l2-ctl` (the `v4l-utils`
package), and audio-source discovery from `pactl`.

**Everything above the backend is reused unchanged** — `DeviceMonitor`,
`RecordingManager`, `Recorder`, the shared `command` builder, and the entire
Textual UI. This is the payoff of the `CaptureBackend` abstraction the project
was built around.

### Non-Goals

- No forced input pixel format / MJPEG selection in v1 (ffmpeg negotiates). A
  camera that only offers high resolutions via MJPEG may default to a lower raw
  mode until the user picks a resolution; forcing `-input_format` is future work.
- No Windows (`dshow`) backend (still future work).
- No change to the macOS behavior or the shared layers.

## Runtime Dependencies (Linux)

- `ffmpeg` built with `v4l2` and `pulse` input support (standard on desktop builds).
- `v4l-utils` (`v4l2-ctl`) — device/mode enumeration.
- PulseAudio or PipeWire (`pactl`) — audio source enumeration and capture.

## New file: `backends/v4l2.py`

Mirrors `backends/avfoundation.py`: pure parsers plus a backend class with an
**injectable `runner`** so all logic is unit-testable without Linux hardware.

### Pure parsers (unit-tested against captured fixtures)

- `parse_video_devices(text) -> list[Device]` — parse `v4l2-ctl --list-devices`.
  Output groups each physical camera under a header line
  (`Name (bus-info):`) followed by tab-indented node paths. Emit **one**
  `Device(kind=VIDEO)` per physical camera, using the **first** `/dev/videoN`
  node (the capture node — this resolves the multi-node problem). `index` = `N`,
  `name` = the header text with the trailing ` (bus-info):` stripped.
- `parse_supported_modes(text) -> list[Resolution]` — from
  `v4l2-ctl --list-formats-ext`, collect `Size: Discrete <W>x<H>` values,
  de-duplicated in first-seen order.
- `parse_pulse_sources(text) -> list[Device]` — from `pactl list short sources`
  (tab-separated: index, name, module, spec, state). Emit one
  `Device(kind=AUDIO)` per source, **skipping `.monitor` sources** (those are
  output monitors, not microphones). Identity is carried in `name` (the pulse
  source name, e.g. `alsa_input.usb-046d_HD_Pro_Webcam_C920...analog-stereo`),
  `index` = the pulse numeric index.
- `match_audio_by_name(camera_name, audio_devices) -> Device | None` —
  normalized-substring match: lowercase and strip non-alphanumerics from both
  the camera name and each source name; match when the normalized camera name is
  a substring of a normalized source name (the product name is embedded in the
  pulse source name). No match → video-only.

### `V4l2Backend(CaptureBackend)`

- `name = "v4l2"`, `default_framerate = 30`.
- `__init__(self, runner=_default_runner)` — `runner(argv) -> str` runs a command
  and returns **stdout** (v4l2-ctl/pactl write there; contrast avfoundation's
  stderr). Default runner returns `""` on `FileNotFoundError` (tool missing) or
  non-zero exit, so a missing `v4l-utils`/`pactl` degrades to "no devices".
- `list_devices()` → `parse_video_devices(runner(["v4l2-ctl","--list-devices"]))`
  + `parse_pulse_sources(runner(["pactl","list","short","sources"]))`.
- `probe_supported_modes(camera)` →
  `parse_supported_modes(runner(["v4l2-ctl","--list-formats-ext","-d",f"/dev/video{camera.index}"]))`.
- `match_audio(camera_name, audio_devices)` → `match_audio_by_name(...)`.
- `build_input_args(video, audio, resolution, framerate)` →
  `["-f","v4l2","-framerate",str(framerate)]` + (`["-video_size", str(resolution)]`
  if set) + `["-i", f"/dev/video{video.index}"]`, and when `audio` is present,
  append a **second input** `["-f","pulse","-i", audio.name]`.

### Audio addressing note

avfoundation combines video+audio in one `-i "vid:aud"` addressed by numeric
index; v4l2/pulse uses a **separate** input addressed by the pulse **source
name**. Each backend's `build_input_args` already owns how it addresses its own
audio, so no change to the `Device` model or `CaptureBackend` interface is
needed (video keeps using `index`; pulse audio uses `name`).

## `select_backend()` change

```python
if sys.platform == "darwin":
    from .avfoundation import AVFoundationBackend
    return AVFoundationBackend()
if sys.platform.startswith("linux"):
    from .v4l2 import V4l2Backend
    return V4l2Backend()
raise NotImplementedError(...)
```

The existing `test_select_backend_unsupported_platform` currently uses
`"linux"`; it must be updated to a still-unsupported platform (e.g. `"win32"`),
and a new test added asserting `"linux" → V4l2Backend`.

## Error Handling

- Missing `v4l2-ctl` / `pactl`, or command failure → parsers receive `""` →
  empty device list. The app already shows its "No cameras detected…" hint.
- Same disconnect/stall/graceful-shutdown behavior as macOS, all handled by the
  reused manager/recorder/watchdog.

## Testing & macOS-constraint hand-off

- `tests/test_v4l2.py`: unit-test every parser against realistic captured
  `v4l2-ctl --list-devices`, `--list-formats-ext`, and `pactl list short sources`
  fixtures, and test `V4l2Backend` with an injected runner (asserting
  `build_input_args` for video-only / with-audio / with-resolution, that
  `list_devices` combines sources, and that `probe_supported_modes` parses).
- The existing backend-agnostic suite (manager/monitor/app via `FakeBackend`) is
  unaffected; **macOS behavior is unchanged** and its tests stay green.
- Because this runs on macOS, the backend **cannot be exercised against real
  v4l2/pulse here**. The implementation plan ends with a **manual verification
  step to run on Linux** (list devices, record two cameras into a session, unplug
  one, confirm files), mirroring the existing macOS manual step.

## Documentation

- README: add a "Linux" subsection to Requirements (ffmpeg w/ v4l2+pulse,
  `v4l-utils`, PulseAudio/PipeWire) and note macOS/Linux support.
- Design spec (`2026-07-09-...`): note v4l2 is now implemented alongside
  avfoundation.

## File Structure Impact

```
src/multitrack_video/backends/
├── __init__.py        # select_backend(): + linux branch
├── base.py            # unchanged
├── avfoundation.py    # unchanged
└── v4l2.py            # NEW
tests/
├── fixtures/
│   ├── v4l2_list_devices.txt      # NEW
│   ├── v4l2_list_formats.txt      # NEW
│   └── pactl_sources.txt          # NEW
└── test_v4l2.py                   # NEW
```

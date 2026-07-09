# multitrack-video — Multi-Camera Recorder Design

**Date:** 2026-07-09
**Status:** Approved (design)

## Overview

A command-line, full-screen TUI application (Python + [Textual](https://textual.textualize.io/)) for macOS that records H.264 video to disk from multiple cameras simultaneously. On launch it discovers all cameras the system reports, lets the user start/stop recordings per-camera at any time, and reacts live to cameras being connected or disconnected while running. Each active recording is an independent `ffmpeg` subprocess capturing via the `avfoundation` input device.

### Goals

- Discover all cameras on the machine, regardless of connection type (built-in, USB, Continuity Camera).
- Record H.264 video at **CRF 18** to MKV files, one file per recording session per camera.
- Start and stop recordings independently, at any time, while the app runs.
- Detect newly connected cameras and make them available for recording.
- Detect disconnected cameras and stop their recordings, preserving the captured file.
- Capture the camera's associated audio when available (AAC).
- Let the user choose the output directory; default to `./recordings`.

### Non-Goals

- No live preview / video display in the terminal.
- No streaming, transcoding pipelines, or post-processing beyond writing the recording.
- No cross-platform support in v1 (macOS / `avfoundation` only; the architecture keeps the capture layer isolated so another backend could be added later).

## Runtime & Dependencies

- **Language:** Python 3 (asyncio-based).
- **TUI:** `textual`.
- **Capture/encoding:** `ffmpeg` (runtime dependency; confirmed present at v8.1.2). Invoked as a subprocess.
- **Stdlib:** `asyncio`, `subprocess`, `dataclasses`, `pathlib`, `datetime`, `re`.

## Architecture

The app is decomposed into focused units with clear responsibilities, so the pure logic can be unit-tested without hardware.

### `DeviceMonitor`

Background async worker that discovers cameras and emits change events.

- Every ~2 seconds runs `ffmpeg -f avfoundation -list_devices true -i ""` and parses the video and audio device sections from ffmpeg's stderr output.
- Diffs the current device set against the previously known set, emitting `camera_added` and `camera_removed` events.
- Cameras are identified by **name**, not index. avfoundation's positional indices shift as devices come and go, so indices are re-resolved from a fresh device list at recording-start time and never cached.
- Includes every camera avfoundation reports — built-in FaceTime camera, USB webcams, and Continuity Cameras are all treated identically.

**Duplicate-name note:** if two devices report identical names, they are disambiguated by appending their current list position (e.g. `Logitech Webcam #2`) so each has a stable-enough handle within a session.

### `Recorder`

Wraps a single `ffmpeg` subprocess recording one camera.

- Builds the ffmpeg command (see below), spawns the subprocess, and tracks state: `idle`, `recording`, `error`.
- Exposes output path and elapsed recording time.
- Stops the subprocess cleanly (send `q` to ffmpeg stdin / graceful signal) so the MKV is finalized properly.
- Detects unexpected subprocess exit (e.g. camera yanked) and reports it to the manager.

### `RecordingManager`

Owns the set of `Recorder`s and enforces app rules.

- One active recording per camera maximum.
- On a `camera_removed` event for a camera that is recording, marks that recording as stopped-by-disconnect (the subprocess will have exited on its own; the manager reconciles state and preserves the file).
- Honors the per-camera `enabled` flag: disabled cameras cannot be started, and are skipped by start-all.

### `CameraState` (data model)

Per-camera session state held by the manager / UI:

- `name`, current resolved `video_index`, matched `audio_index` (or none)
- `status`: `idle` | `recording` | `error` | `disconnected`
- `enabled`: bool (default `true`)
- `resolution`: chosen `WxH` or `None` (= camera default)
- `supported_modes`: cached list of probed resolutions (populated lazily)
- active `Recorder` reference, elapsed time, last output path, last error message

### `App` (Textual UI)

- Full-screen live table: one row per camera showing name, status, elapsed time, resolution, and current/last file.
- A status/log line shows connect/disconnect events and errors as they occur.
- Subscribes to `DeviceMonitor` events → updates `RecordingManager` and refreshes the table.
- Disabled cameras render greyed out.

## ffmpeg Command

Per recording (audio segment included only when a matching audio device is found):

```
ffmpeg -f avfoundation -framerate 30 [-video_size WxH] -i "<vidIdx>:<audIdx>" \
       -c:v libx264 -crf 18 -preset veryfast -pix_fmt yuv420p \
       -c:a aac -b:a 192k \
       "<output>/<sanitized-camera-name>_<YYYYMMDD-HHMMSS>.mkv"
```

- **Video:** `libx264`, `-crf 18`, `-pix_fmt yuv420p` for broad compatibility. `-preset veryfast` to keep real-time encoding feasible across several simultaneous cameras (tunable).
- **Audio:** auto-match the camera's audio device by name from the avfoundation audio list. If a match is found, include it and encode AAC at 192k. If none, omit audio and record video-only (`-i "<vidIdx>"`).
- **Resolution:** omit `-video_size` to use the camera's default; include `-video_size WxH` when the user has chosen one in settings.
- **Framerate:** default 30.
- **Container:** MKV — resilient to abrupt termination, so a yanked camera or crash leaves a file playable up to the last written frame.

## Resolution Selection (TUI Settings)

- Default is the camera's native/default resolution (no `-video_size`).
- Opening a camera's settings (`c` / `Enter`) shows a resolution picker.
- Supported resolutions are discovered by **probing**: run ffmpeg once against the device with a deliberately invalid `-video_size` (e.g. `1x1`); avfoundation responds by dumping its `Supported modes:` list to stderr, which is parsed into the picker. Result is cached per camera for the session.
- If probing yields no parseable modes, fall back to a common-resolution list (e.g. 640×480, 1280×720, 1920×1080); an unsupported choice surfaces the ffmpeg error in the row rather than crashing.
- The chosen resolution is remembered for the session and applied on the next start of that camera. Changing resolution does not affect an in-progress recording.

## TUI Controls

| Key | Action |
|-----|--------|
| `↑` / `↓` | Select camera |
| `s` | Start recording selected camera |
| `x` | Stop recording selected camera |
| `a` | Start all enabled, idle cameras |
| `X` | Stop all recordings |
| `d` | Toggle enable/disable selected camera |
| `c` / `Enter` | Open settings (resolution) for selected camera |
| `q` | Quit (stops all recordings cleanly first) |

- **Disable behavior:** toggling a camera to disabled greys it out and blocks starting it; if it is currently recording, the recording is stopped cleanly first.

## Output & Directory

- Default output directory: `./recordings` (relative to the launch directory), created if missing.
- Overridable at launch via `--output` / `-o DIR`.
- Filenames: `<sanitized-camera-name>_<YYYYMMDD-HHMMSS>.mkv`. Sanitization strips path separators and problematic characters.

## Error Handling

- **ffmpeg fails to start** (camera busy, unsupported mode, permission denied): the row shows `error` with the reason; the app does not crash.
- **Camera unplugged while recording:** ffmpeg exits on its own; the manager marks the recording ended (`disconnected`), and the MKV is preserved. The camera leaves the list (or is marked disconnected) via the monitor diff.
- **macOS camera/microphone permission (TCC):** the first `avfoundation` access triggers a system permission prompt. If denied, the app surfaces a clear message directing the user to grant access in System Settings → Privacy & Security → Camera / Microphone.
- **Graceful shutdown** on `q` / Ctrl+C: every active subprocess is stopped cleanly so all MKV files are finalized before exit.

## Testing Strategy

Pure logic is unit-tested without hardware:

- avfoundation **device-list parser** (video + audio sections) against captured sample output.
- Camera **diff logic** (added/removed detection, duplicate-name disambiguation).
- ffmpeg **command builder** (with/without audio, with/without resolution, filename generation).
- **Audio-device name matching** heuristic.
- **Filename sanitizer**.
- **Supported-modes parser** against captured probe output.

Subprocess and UI behavior is integration-tested with a **fake ffmpeg** stub script (configurable to emit fixture device lists, "supported modes" dumps, run for a duration, or fail), so tests need no real cameras.

## Open Items / Future

- Optional per-camera framerate selection (currently fixed at 30).
- Persisting per-camera settings (resolution, enabled) across launches.
- Alternative capture backends (Linux `v4l2`, Windows `dshow`) behind the same `Recorder` interface.

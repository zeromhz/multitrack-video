# multitrack-video — Multi-Camera Recorder Design

**Date:** 2026-07-09
**Status:** Implemented

> **Implementation note.** This design was built and shipped. A few things were
> added or refined during implementation beyond the original design below:
> - **Stalled-recording watchdog** — detects a recording that produces no output
>   file (the signature of a *silent* macOS camera-permission block, where ffmpeg
>   opens the device but delivers no frames) and flags it as an error. See
>   *Error Handling*.
> - **`-flush_packets 1`** was added to the output args so the file grows in
>   near-real-time (a reliable liveness signal for the watchdog, and less data
>   lost on abrupt disconnect). See *ffmpeg Command*.
> - **Per-camera resolution is persisted across launches** (not just for the
>   session) in a small JSON settings file. See *Resolution Selection*.
> - **"Start all" opens a session folder** (`recordings/session_<timestamp>/`) that
>   groups every recording made until "Stop all". See *Output & Directory*.
> - **Container changed from MKV to fragmented MOV** (`.mov`) so recordings preview
>   in Finder / QuickLook, while keeping crash/disconnect resilience. See *ffmpeg
>   Command*. (The original design and several sections below referenced MKV.)
> - Minor UI: the header title is "Multitrack Video Recorder", and a disabled
>   camera's status column reads `disabled`.
>
> The living user-facing documentation is [`README.md`](../../../README.md); the
> shipped source is the source of truth for exact behavior.

## Overview

A command-line, full-screen TUI application (Python + [Textual](https://textual.textualize.io/)) for macOS that records H.264 video to disk from multiple cameras simultaneously. On launch it discovers all cameras the system reports, lets the user start/stop recordings per-camera at any time, and reacts live to cameras being connected or disconnected while running. Each active recording is an independent `ffmpeg` subprocess capturing via the `avfoundation` input device.

### Goals

- Discover all cameras on the machine, regardless of connection type (built-in, USB, Continuity Camera).
- Record H.264 video at **CRF 18** to **fragmented MOV** files, one file per recording session per camera.
- Start and stop recordings independently, at any time, while the app runs.
- Detect newly connected cameras and make them available for recording.
- Detect disconnected cameras and stop their recordings, preserving the captured file.
- Capture the camera's associated audio when available (AAC).
- Let the user choose the output directory; default to `./recordings`.

### Non-Goals

- No live preview / video display in the terminal.
- No streaming, transcoding pipelines, or post-processing beyond writing the recording.
- No cross-platform support in v1 (macOS / `avfoundation` only). The capture layer is deliberately abstracted behind a `CaptureBackend` interface so Linux (`v4l2`) and Windows (`dshow`) backends can be added later without reworking the rest of the app, but those backends are out of scope for v1.

## Runtime & Dependencies

- **Language:** Python 3 (asyncio-based).
- **TUI:** `textual`.
- **Capture/encoding:** `ffmpeg` (runtime dependency; confirmed present at v8.1.2). Invoked as a subprocess.
- **Stdlib:** `asyncio`, `subprocess`, `dataclasses`, `pathlib`, `datetime`, `re`.

## Architecture

The app is decomposed into focused units with clear responsibilities, so the pure logic can be unit-tested without hardware.

All platform-specific capture concerns live behind a single **`CaptureBackend`** interface (see below). The `DeviceMonitor`, `Recorder`, and resolution-probe logic depend only on that interface, so avfoundation is simply the first implementation and `v4l2` (Linux) / `dshow` (Windows) backends can be added later without touching the UI, manager, or monitoring layers.

### `CaptureBackend` (abstraction)

An abstract interface that isolates everything platform/ffmpeg-input specific. Concrete backends: `AVFoundationBackend` (v1), with `V4l2Backend` and `DshowBackend` as future additions. The interface defines:

- `list_devices() -> list[Device]` — enumerate cameras (and audio inputs) currently present. Each backend knows how to invoke ffmpeg (or a native API) for its platform and parse the result into a normalized `Device` model (name, backend-specific address/index, kind=video|audio).
- `resolve_address(camera) -> str` — produce the current input specifier ffmpeg needs (e.g. avfoundation's `"<vidIdx>:<audIdx>"`, v4l2's `/dev/videoN`, dshow's `video=Name`), re-resolved fresh at start time.
- `match_audio(camera, audio_devices) -> Device | None` — backend's heuristic for pairing a camera with its audio input.
- `probe_supported_modes(camera) -> list[Resolution]` — backend-specific way to discover supported resolutions.
- `build_input_args(camera, resolution, framerate) -> list[str]` — the input-side ffmpeg args (`-f <backend> [-framerate ..] [-video_size ..] -i <address>`). Encoding/output args (libx264, CRF 18, fragmented MOV, filename) are **backend-agnostic** and built by a shared command builder.
- `default_framerate` and any backend-specific defaults.

A `select_backend()` factory chooses the appropriate backend for the current platform at startup (avfoundation on macOS in v1).

The `Device`, `Resolution`, and related types are plain backend-neutral data models shared across the app.

### `DeviceMonitor`

Background async worker that discovers cameras and emits change events. It is backend-agnostic — it calls `backend.list_devices()` and knows nothing about ffmpeg specifics.

- Every ~2 seconds calls `backend.list_devices()` and diffs the current device set against the previously known set, emitting `camera_added` and `camera_removed` events.
- Cameras are identified by **name**, not index/address. Backend addresses (e.g. avfoundation's positional indices) can shift as devices come and go, so an address is re-resolved from a fresh device list at recording-start time and never cached.
- Includes every camera the backend reports — on macOS that means the built-in FaceTime camera, USB webcams, and Continuity Cameras, all treated identically.

**Duplicate-name note:** if two devices report identical names, they are disambiguated by appending their current list position (e.g. `Logitech Webcam #2`) so each has a stable-enough handle within a session.

### `Recorder`

Wraps a single `ffmpeg` subprocess recording one camera. Backend-agnostic: it asks the active `CaptureBackend` for the input args and combines them with the shared encoding/output args.

- Builds the full ffmpeg command via `backend.build_input_args(...)` + the shared encoding/output builder, spawns the subprocess, and tracks state: `idle`, `recording`, `error`.
- Exposes output path and elapsed recording time.
- Stops the subprocess cleanly (send `q` to ffmpeg stdin / graceful signal) so the MOV is finalized properly.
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

The command is assembled as **backend input args** (from `CaptureBackend.build_input_args`) + **shared encoding/output args** (identical across all backends). For the avfoundation backend, per recording (audio segment included only when a matching audio device is found):

```
# input args (backend-specific — avfoundation shown):
ffmpeg -f avfoundation -framerate 30 [-video_size WxH] -i "<vidIdx>:<audIdx>" \
       # encoding/output args (shared, backend-agnostic):
       -c:v libx264 -crf 18 -preset veryfast -pix_fmt yuv420p -flush_packets 1 \
       -c:a aac -b:a 192k \
       -movflags +frag_keyframe+empty_moov+default_base_moof \
       "<output>/<sanitized-camera-name>_<YYYYMMDD-HHMMSS>.mov"
```

- **Video:** `libx264`, `-crf 18`, `-pix_fmt yuv420p` for broad compatibility. `-preset veryfast` to keep real-time encoding feasible across several simultaneous cameras (tunable).
- **`-flush_packets 1`:** flush written packets to disk promptly, so the file grows in near-real-time. This gives the stalled-recording watchdog a reliable liveness signal and limits data loss if a camera is unplugged mid-recording.
- **Audio:** auto-match the camera's audio device by name from the avfoundation audio list. If a match is found, include it and encode AAC at 192k. If none, omit audio and record video-only (`-i "<vidIdx>"`).
- **Resolution:** omit `-video_size` to use the camera's default; include `-video_size WxH` when the user has chosen one in settings.
- **Framerate:** default 30.
- **Container:** **fragmented MOV** (`-movflags +frag_keyframe+empty_moov+default_base_moof`) — an empty `moov` is written up front and media is stored as independent `moof`/`mdat` fragments as recording proceeds, so a file truncated by an abrupt disconnect or crash stays playable up to the last complete fragment (a plain MOV's `moov` index is only written on clean finalize, leaving an unplayable file on crash). Chosen over MKV so recordings preview in Finder / QuickLook; verified that a hard-killed (SIGKILL) fragmented MOV still decodes cleanly.

## Resolution Selection (TUI Settings)

- Default is the camera's native/default resolution (no `-video_size`).
- Opening a camera's settings (`c` / `Enter`) shows a resolution picker.
- Supported resolutions are discovered by **probing**: run ffmpeg once against the device with a deliberately invalid `-video_size` (e.g. `1x1`); avfoundation responds by dumping its `Supported modes:` list to stderr, which is parsed into the picker. Result is cached per camera for the session.
- If probing yields no parseable modes, fall back to a common-resolution list (e.g. 640×480, 1280×720, 1920×1080); an unsupported choice surfaces the ffmpeg error in the row rather than crashing.
- The chosen resolution is applied on the next start of that camera; changing resolution does not affect an in-progress recording.
- **Persistence:** the chosen resolution is saved per camera (keyed by name) in `$XDG_CONFIG_HOME/multitrack-video/settings.json` (default `~/.config/multitrack-video/settings.json`), and re-applied to that camera automatically on future launches. A small `settings_store` module handles load/save; choosing "Default (camera native)" clears the saved entry.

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
- Filenames: `<sanitized-camera-name>_<YYYYMMDD-HHMMSS>.mov`. Sanitization strips path separators and problematic characters.
- **Sessions:** pressing **Start all** begins a session and creates a `recordings/session_<YYYYMMDD-HHMMSS>/` subfolder. While the session is active, every recording started — via start-all, an individual `s`, or a reconnected camera — is written into that folder. **Stop all** ends the session; afterwards recordings return to the base output directory. (Individual `stop` does not end a session; individual `start` outside a session writes to the base directory.)

## Error Handling

- **ffmpeg fails to start** (camera busy, unsupported mode, permission denied): the row shows `error` with the reason; the app does not crash.
- **Camera unplugged while recording:** ffmpeg exits on its own; the manager marks the recording ended (`disconnected`), and the MOV is preserved. The camera leaves the list (or is marked disconnected) via the monitor diff.
- **macOS camera/microphone permission (TCC):** the first `avfoundation` access triggers a system permission prompt. If denied, the app surfaces a clear message directing the user to grant access in System Settings → Privacy & Security → Camera / Microphone.
- **Silent permission block (stalled recording):** macOS may block a denied camera *silently* — ffmpeg opens the device and negotiates formats but delivers no frames, so no error is returned and the file is never written. A **watchdog** periodically checks each recording's output file; if a recording produces no bytes within a grace window (default 8s) it is flagged `error` with guidance to check Camera access and its recorder is stopped. A recording is considered alive the moment its file has any bytes (normal encoder/muxer buffering plateaus are never treated as stalls).
- **Graceful shutdown** on `q` / Ctrl+C: every active subprocess is stopped cleanly so all MOV files are finalized before exit.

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
- Persisting the per-camera **enabled** flag across launches (resolution persistence is done — see *Resolution Selection*).
- **Linux `v4l2` backend is now implemented** (video via v4l2, audio via PulseAudio/PipeWire) — see [`2026-07-10-linux-v4l2-backend-design.md`](2026-07-10-linux-v4l2-backend-design.md). As designed, it required only a new backend class plus its parsers and one `select_backend()` branch, with no changes to the UI, `DeviceMonitor`, `RecordingManager`, or the shared encoding/output builder. A Windows `dshow` backend remains future work.

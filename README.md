# multitrack-video

A macOS command-line TUI that records H.264 video (CRF 18) — plus each camera's
matched audio (AAC) — from multiple cameras at once, with live
connect/disconnect handling.

## Requirements

- macOS
- `ffmpeg` on your `PATH` (`brew install ffmpeg`)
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

On first launch macOS prompts for **Camera** and **Microphone** access. If you
miss the prompt (or capture silently fails to produce a file), grant access in
**System Settings → Privacy & Security → Camera / Microphone**, then relaunch.
macOS sometimes blocks a denied camera *silently* (no error), so a recording can
appear to run while producing nothing; a watchdog detects an output file that
never grows and flags the camera as an error with guidance to check access.

## Controls

| Key    | Action                              |
|--------|-------------------------------------|
| ↑ / ↓  | Select camera                       |
| `s`    | Start recording selected camera     |
| `x`    | Stop recording selected camera      |
| `a`    | Start all enabled, idle cameras     |
| `X`    | Stop all recordings                 |
| `d`    | Enable / disable selected camera    |
| `c`    | Choose resolution for selected      |
| `q`    | Quit (finalizes all recordings)     |

- Every camera the system reports is listed — built-in, USB, and Continuity
  Camera are all treated the same.
- New cameras appear within ~2 seconds of being plugged in. A camera unplugged
  mid-recording is stopped automatically; its `.mov` remains playable.
- Recordings are written as `<camera-name>_<YYYYMMDD-HHMMSS>.mov` in **fragmented
  MOV** (H.264/AAC). Fragmentation means a file truncated by an abrupt disconnect
  or crash stays playable up to the last written fragment (unlike a plain MOV,
  whose index is only written on a clean stop), and the `.mov` files preview in
  Finder / QuickLook.
- **Start all (`a`)** begins a *session*: it creates a `recordings/session_<YYYYMMDD-HHMMSS>/`
  subfolder, and every recording started while the session is active — via start-all,
  an individual `s`, or a reconnected camera — is grouped into it. **Stop all (`X`)**
  ends the session; afterwards recordings return to the base `recordings/` folder.
- When a camera exposes an associated audio input, it's captured too (AAC,
  auto-matched by device name); otherwise the recording is video-only.
- A disabled camera (toggle with `d`) shows as `disabled` and can't be started;
  disabling one that's recording stops it first.
- Resolution defaults to the camera's native mode; pick a specific resolution
  per camera with `c`. Your choice is remembered per camera across launches in
  `~/.config/multitrack-video/settings.json` (override the location with the
  `XDG_CONFIG_HOME` environment variable).

## Architecture

Platform-specific capture lives behind a `CaptureBackend` interface, so
`AVFoundationBackend` (macOS) is the first of several possible backends
(Linux `v4l2` / Windows `dshow` are future work). See
[`docs/superpowers/specs/2026-07-09-multitrack-video-design.md`](docs/superpowers/specs/2026-07-09-multitrack-video-design.md)
for the full design and
[`docs/superpowers/plans/2026-07-09-multitrack-video.md`](docs/superpowers/plans/2026-07-09-multitrack-video.md)
for the implementation plan.

## Development

```bash
.venv/bin/pip install -e ".[dev]"
.venv/bin/pytest            # full test suite (no camera hardware needed)
```

Tests drive the app against an in-memory fake backend and a fake-ffmpeg stub, so
the whole suite runs without real cameras.

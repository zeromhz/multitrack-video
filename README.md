# multitrack-video

Record every camera plugged into your computer at once — each to its own file —
from one small terminal app. Runs on macOS and Linux.

It's a keyboard-driven TUI that discovers all connected cameras (built-in, USB,
and — on macOS — Continuity Camera), lets you start and stop each one
independently, and
reacts live as cameras are plugged in or unplugged mid-session. Each recording is
an independent H.264 (CRF 18) capture with the camera's matched audio (AAC),
written to a fragmented `.mov` that previews in Finder and survives an abrupt
disconnect without corrupting.

## What it's good for

Any time you need **several camera angles captured simultaneously to separate,
editable files** — without the cost or complexity of a full production switcher:

- **Interviews & podcasts** — a camera on each speaker, plus a wide shot, all
  started together and grouped in one session folder for editing.
- **Tutorials & demos** — a face cam alongside an overhead/desk cam (or an iPhone
  as a Continuity Camera) so you can cut between angles in post.
- **Workshops, labs & research** — record multiple subjects, stations, or
  viewpoints at once for later review, with clips grouped per session.
- **Makerspaces / multi-webcam rigs** — drive a bank of USB cameras from one
  place; add or remove cameras on the fly and the app keeps up.
- **Events & performances** — capture several fixed angles unattended; if a
  camera is bumped loose, its file is preserved and the rest keep rolling.

Because each camera records to its own file (rather than a pre-composited grid),
you keep full-resolution footage from every angle to edit however you like.

### What it is not

- Not a live switcher, streamer, or compositor — it records to disk; it doesn't
  mix, overlay, or broadcast.
- No in-terminal video preview (use Finder / QuickLook on the `.mov` files).
- macOS and Linux are supported; Windows is future work (the capture layer is
  abstracted behind a backend interface).

## Requirements

- Python 3.11+
- `ffmpeg` on your `PATH`

**macOS** — capture via AVFoundation:

- `brew install ffmpeg`

**Linux** — capture via v4l2 (video) + PulseAudio/PipeWire (audio):

- `ffmpeg` built with `v4l2` and `pulse` input support (standard on desktop builds)
- `v4l-utils` for device/resolution discovery — `sudo apt install v4l-utils`
- PulseAudio or PipeWire running (provides `pactl`), for audio capture

The right backend is selected automatically for your platform.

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

Platform-specific capture lives behind a `CaptureBackend` interface:
`AVFoundationBackend` (macOS) and `V4l2Backend` (Linux, v4l2 + PulseAudio/PipeWire)
implement it, and `select_backend()` picks the right one per platform. A Windows
`dshow` backend could be added the same way. See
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

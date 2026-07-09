#!/usr/bin/env python3
"""Minimal ffmpeg stand-in for tests.

Env controls:
  FAKE_FFMPEG_FAIL=1        -> write an error to stderr and exit 1 immediately.
  FAKE_FFMPEG_DURATION=<s>  -> run for <s> seconds then exit 0 (natural end).
  FAKE_FFMPEG_STALL=1       -> run (responsive to signals) but never create or
                              write the output file, simulating a device that
                              opens but delivers no frames (e.g. a silent macOS
                              camera-permission block).
  FAKE_FFMPEG_HEADER_ONLY=1 -> write the file once, then run without writing
                              anything more, simulating a real recording whose
                              on-disk size plateaus between buffered flushes.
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

    if os.environ.get("FAKE_FFMPEG_STALL") == "1":
        # Never touch the output file — mimic a capture that produces no frames.
        while running["go"]:
            if deadline is not None and time.time() >= deadline:
                break
            time.sleep(0.02)
        sys.exit(0)

    if os.environ.get("FAKE_FFMPEG_HEADER_ONLY") == "1":
        # Write once, then stop growing — mimic a working recording whose
        # on-disk size plateaus while the encoder/muxer buffers.
        with open(output, "wb") as handle:
            handle.write(b"FAKE-MKV\n")
            handle.flush()
        while running["go"]:
            if deadline is not None and time.time() >= deadline:
                break
            time.sleep(0.02)
        sys.exit(0)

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

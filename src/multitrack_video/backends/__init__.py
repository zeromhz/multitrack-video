from __future__ import annotations

import sys

from .base import CaptureBackend


def select_backend() -> CaptureBackend:
    if sys.platform == "darwin":
        from .avfoundation import AVFoundationBackend

        return AVFoundationBackend()
    if sys.platform.startswith("linux"):
        from .v4l2 import V4l2Backend

        return V4l2Backend()
    raise NotImplementedError(f"No capture backend for platform {sys.platform!r}")

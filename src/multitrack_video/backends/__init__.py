from __future__ import annotations

import sys

from .base import CaptureBackend


def select_backend() -> CaptureBackend:
    if sys.platform == "darwin":
        from .avfoundation import AVFoundationBackend

        return AVFoundationBackend()
    raise NotImplementedError(f"No capture backend for platform {sys.platform!r}")

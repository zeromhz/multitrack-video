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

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

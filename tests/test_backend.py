import sys
from pathlib import Path

import pytest

from multitrack_video.backends import select_backend
from multitrack_video.backends.avfoundation import AVFoundationBackend
from multitrack_video.backends.base import CaptureBackend
from multitrack_video.models import Device, DeviceKind, Resolution

FIXTURES = Path(__file__).parent / "fixtures"


def test_capture_backend_is_abstract():
    with pytest.raises(TypeError):
        CaptureBackend()  # cannot instantiate abstract class


def test_subclass_must_implement_all_methods():
    class Incomplete(CaptureBackend):
        name = "incomplete"

    with pytest.raises(TypeError):
        Incomplete()


def make_backend(stderr_by_call):
    """Runner returns queued stderr strings in order."""
    calls = list(stderr_by_call)

    def runner(args):
        return calls.pop(0)

    return AVFoundationBackend(runner=runner)


def test_list_devices_uses_runner():
    text = (FIXTURES / "list_devices.txt").read_text()
    backend = make_backend([text])
    devices = backend.list_devices()
    assert any(d.name == "FaceTime HD Camera" and d.kind is DeviceKind.VIDEO for d in devices)


def test_build_input_args_video_only():
    backend = AVFoundationBackend(runner=lambda args: "")
    video = Device("Cam", 1, DeviceKind.VIDEO)
    args = backend.build_input_args(video, None, None, 30)
    assert args == ["-f", "avfoundation", "-framerate", "30", "-i", "1"]


def test_build_input_args_with_audio_and_resolution():
    backend = AVFoundationBackend(runner=lambda args: "")
    video = Device("Cam", 1, DeviceKind.VIDEO)
    audio = Device("Cam", 2, DeviceKind.AUDIO)
    args = backend.build_input_args(video, audio, Resolution(1280, 720), 30)
    assert args == [
        "-f", "avfoundation", "-framerate", "30",
        "-video_size", "1280x720", "-i", "1:2",
    ]


def test_probe_supported_modes():
    text = (FIXTURES / "supported_modes.txt").read_text()
    backend = make_backend([text])
    modes = backend.probe_supported_modes(Device("Cam", 0, DeviceKind.VIDEO))
    assert Resolution(1280, 720) in modes


def test_match_audio_delegates():
    backend = AVFoundationBackend(runner=lambda args: "")
    audio = [Device("Cam", 3, DeviceKind.AUDIO)]
    assert backend.match_audio("Cam", audio) == audio[0]


def test_list_devices_passes_correct_args():
    captured = []

    def runner(args):
        captured.append(args)
        return (FIXTURES / "list_devices.txt").read_text()

    AVFoundationBackend(runner=runner).list_devices()
    assert captured[0] == ["-f", "avfoundation", "-list_devices", "true", "-i", ""]


def test_probe_passes_correct_args():
    captured = []

    def runner(args):
        captured.append(args)
        return ""

    AVFoundationBackend(runner=runner).probe_supported_modes(
        Device("Cam", 2, DeviceKind.VIDEO)
    )
    assert captured[0] == ["-f", "avfoundation", "-video_size", "1x1", "-i", "2"]


def test_select_backend_returns_avfoundation_on_darwin(monkeypatch):
    monkeypatch.setattr(sys, "platform", "darwin")
    assert isinstance(select_backend(), AVFoundationBackend)


def test_select_backend_unsupported_platform(monkeypatch):
    monkeypatch.setattr(sys, "platform", "win32")  # dshow backend not implemented yet
    with pytest.raises(NotImplementedError):
        select_backend()

import sys
from pathlib import Path

import pytest

from multitrack_video.models import Device, DeviceKind, Resolution
from multitrack_video.backends.v4l2 import (
    parse_video_devices,
    parse_supported_modes,
    parse_pulse_sources,
    match_audio_by_name,
    V4l2Backend,
)

FIXTURES = Path(__file__).parent / "fixtures"


# -- parsers --------------------------------------------------------------

def test_parse_video_devices_one_per_camera_first_node():
    text = (FIXTURES / "v4l2_list_devices.txt").read_text()
    devices = parse_video_devices(text)
    # One Device per physical camera, using the first /dev/videoN capture node.
    assert [(d.name, d.index, d.kind) for d in devices] == [
        ("HD Pro Webcam C920", 0, DeviceKind.VIDEO),
        ("Integrated Camera: Integrated C", 2, DeviceKind.VIDEO),
    ]


def test_parse_video_devices_empty():
    assert parse_video_devices("") == []


def test_parse_supported_modes_dedupes_in_order():
    text = (FIXTURES / "v4l2_list_formats.txt").read_text()
    assert parse_supported_modes(text) == [
        Resolution(640, 480),
        Resolution(1280, 720),
        Resolution(1920, 1080),
    ]


def test_parse_supported_modes_stepwise_offers_max():
    # Cameras that report a size range (not discrete) should still yield the max.
    text = (
        "\t[0]: 'YUYV' (YUYV 4:2:2)\n"
        "\t\tSize: Stepwise 48x32 - 2592x1944 with step 4/4\n"
    )
    assert parse_supported_modes(text) == [Resolution(2592, 1944)]


def test_parse_pulse_sources_skips_monitors():
    text = (FIXTURES / "pactl_sources.txt").read_text()
    sources = parse_pulse_sources(text)
    names = [d.name for d in sources]
    assert all(d.kind is DeviceKind.AUDIO for d in sources)
    assert not any(n.endswith(".monitor") for n in names)
    assert "alsa_input.usb-046d_HD_Pro_Webcam_C920_2C1B7F0F-02.analog-stereo" in names
    assert sources[0].index == 1  # the first non-monitor source


def _audio(name, index=0):
    return Device(name=name, index=index, kind=DeviceKind.AUDIO)


def test_match_audio_normalized_substring():
    audio = [
        _audio("alsa_input.usb-046d_HD_Pro_Webcam_C920_2C1B7F0F-02.analog-stereo", 1),
        _audio("alsa_input.pci-0000_00_1f.3.analog-stereo", 2),
    ]
    match = match_audio_by_name("HD Pro Webcam C920", audio)
    assert match is not None and match.index == 1


def test_match_audio_none_when_unrelated():
    audio = [_audio("alsa_input.pci-0000_00_1f.3.analog-stereo", 2)]
    assert match_audio_by_name("Integrated Camera", audio) is None


# -- backend --------------------------------------------------------------

def make_backend():
    """Runner that dispatches to the right fixture based on the command."""
    def runner(args):
        if args[0] == "v4l2-ctl" and "--list-devices" in args:
            return (FIXTURES / "v4l2_list_devices.txt").read_text()
        if args[0] == "v4l2-ctl" and "--list-formats-ext" in args:
            return (FIXTURES / "v4l2_list_formats.txt").read_text()
        if args[0] == "pactl":
            return (FIXTURES / "pactl_sources.txt").read_text()
        return ""

    return V4l2Backend(runner=runner)


def test_list_devices_combines_video_and_audio():
    devices = make_backend().list_devices()
    video = [d for d in devices if d.kind is DeviceKind.VIDEO]
    audio = [d for d in devices if d.kind is DeviceKind.AUDIO]
    assert any(d.name == "HD Pro Webcam C920" for d in video)
    assert any("Webcam_C920" in d.name for d in audio)


def test_probe_supported_modes_uses_device_path():
    captured = []

    def runner(args):
        captured.append(args)
        return (FIXTURES / "v4l2_list_formats.txt").read_text()

    backend = V4l2Backend(runner=runner)
    modes = backend.probe_supported_modes(Device("Cam", 2, DeviceKind.VIDEO))
    assert Resolution(1920, 1080) in modes
    assert captured[0] == ["v4l2-ctl", "--list-formats-ext", "-d", "/dev/video2"]


def test_build_input_args_video_only():
    backend = make_backend()
    video = Device("Cam", 0, DeviceKind.VIDEO)
    args = backend.build_input_args(video, None, None, 30)
    assert args == ["-f", "v4l2", "-framerate", "30", "-i", "/dev/video0"]


def test_build_input_args_with_resolution_and_pulse_audio():
    backend = make_backend()
    video = Device("Cam", 0, DeviceKind.VIDEO)
    audio = Device("alsa_input.usb-046d_HD_Pro_Webcam_C920.analog-stereo", 1, DeviceKind.AUDIO)
    args = backend.build_input_args(video, audio, Resolution(1280, 720), 30)
    assert args == [
        "-f", "v4l2", "-framerate", "30", "-video_size", "1280x720",
        "-i", "/dev/video0",
        "-f", "pulse", "-i", "alsa_input.usb-046d_HD_Pro_Webcam_C920.analog-stereo",
    ]


def test_match_audio_delegates():
    backend = make_backend()
    audio = [Device("alsa_input.usb_Logitech_BRIO.analog-stereo", 3, DeviceKind.AUDIO)]
    assert backend.match_audio("Logitech BRIO", audio) == audio[0]


# -- factory --------------------------------------------------------------

def test_select_backend_returns_v4l2_on_linux(monkeypatch):
    monkeypatch.setattr(sys, "platform", "linux")
    from multitrack_video.backends import select_backend

    assert isinstance(select_backend(), V4l2Backend)

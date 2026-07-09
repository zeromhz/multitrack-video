from pathlib import Path

from multitrack_video.models import Device, DeviceKind, Resolution
from multitrack_video.backends.avfoundation import (
    match_audio_by_name,
    parse_device_list,
    parse_supported_modes,
)

FIXTURES = Path(__file__).parent / "fixtures"


def test_parse_device_list_splits_video_and_audio():
    text = (FIXTURES / "list_devices.txt").read_text()
    devices = parse_device_list(text)

    video = [d for d in devices if d.kind is DeviceKind.VIDEO]
    audio = [d for d in devices if d.kind is DeviceKind.AUDIO]

    assert [d.name for d in video] == ["FaceTime HD Camera", "Logitech BRIO", "Logitech BRIO"]
    assert [d.index for d in video] == [0, 1, 2]
    assert [(d.index, d.name) for d in audio] == [(0, "MacBook Pro Microphone"), (1, "Logitech BRIO")]


def test_parse_device_list_ignores_foreign_lines():
    text = (
        "[AVFoundation indev @ 0x1] AVFoundation video devices:\n"
        "[AVFoundation indev @ 0x1] [0] FaceTime HD Camera\n"
        "[AVFoundation indev @ 0x1] AVFoundation audio devices:\n"
        "[AVFoundation indev @ 0x1] [0] MacBook Pro Microphone\n"
        "[mjpeg @ 0x9] [0] bogus decoder line\n"
        ": Input/output error\n"
    )
    devices = parse_device_list(text)
    names = [d.name for d in devices]
    assert names == ["FaceTime HD Camera", "MacBook Pro Microphone"]


def test_parse_supported_modes_dedupes():
    text = (FIXTURES / "supported_modes.txt").read_text()
    modes = parse_supported_modes(text)
    assert modes == [
        Resolution(320, 240),
        Resolution(640, 480),
        Resolution(1280, 720),
        Resolution(1920, 1080),
    ]


def test_parse_supported_modes_empty():
    assert parse_supported_modes("no modes here") == []


def _audio(name, index):
    return Device(name=name, index=index, kind=DeviceKind.AUDIO)


def test_match_audio_exact_name():
    audio = [_audio("MacBook Pro Microphone", 0), _audio("Logitech BRIO", 1)]
    assert match_audio_by_name("Logitech BRIO", audio) == audio[1]


def test_match_audio_substring():
    audio = [_audio("Logitech BRIO Audio", 0)]
    assert match_audio_by_name("Logitech BRIO", audio) == audio[0]


def test_match_audio_none():
    audio = [_audio("MacBook Pro Microphone", 0)]
    assert match_audio_by_name("FaceTime HD Camera", audio) is None

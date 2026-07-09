from pathlib import Path

from multitrack_video.models import DeviceKind
from multitrack_video.backends.avfoundation import parse_device_list

FIXTURES = Path(__file__).parent / "fixtures"


def test_parse_device_list_splits_video_and_audio():
    text = (FIXTURES / "list_devices.txt").read_text()
    devices = parse_device_list(text)

    video = [d for d in devices if d.kind is DeviceKind.VIDEO]
    audio = [d for d in devices if d.kind is DeviceKind.AUDIO]

    assert [d.name for d in video] == ["FaceTime HD Camera", "Logitech BRIO", "Logitech BRIO"]
    assert [d.index for d in video] == [0, 1, 2]
    assert [(d.index, d.name) for d in audio] == [(0, "MacBook Pro Microphone"), (1, "Logitech BRIO")]

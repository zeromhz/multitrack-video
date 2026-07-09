from multitrack_video.models import Device, DeviceKind
from multitrack_video.monitor import disambiguate, camera_names, diff_cameras


def _v(name, index):
    return Device(name=name, index=index, kind=DeviceKind.VIDEO)


def test_disambiguate_unique_names_unchanged():
    devices = [_v("A", 0), _v("B", 1)]
    assert [name for name, _ in disambiguate(devices)] == ["A", "B"]


def test_disambiguate_duplicate_names_get_suffix():
    devices = [_v("Cam", 0), _v("Cam", 1)]
    assert [name for name, _ in disambiguate(devices)] == ["Cam #1", "Cam #2"]


def test_camera_names_filters_video_only():
    devices = [_v("A", 0), Device("Mic", 0, DeviceKind.AUDIO)]
    assert camera_names(devices) == ["A"]


def test_diff_cameras_added_and_removed():
    added, removed = diff_cameras({"A", "B"}, {"B", "C"})
    assert added == {"C"}
    assert removed == {"A"}

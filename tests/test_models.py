from multitrack_video.models import (
    Device, DeviceKind, Resolution, RecordingStatus, CameraState,
)


def test_resolution_str():
    assert str(Resolution(1280, 720)) == "1280x720"


def test_device_fields():
    d = Device(name="FaceTime HD Camera", index=0, kind=DeviceKind.VIDEO)
    assert d.name == "FaceTime HD Camera"
    assert d.index == 0
    assert d.kind is DeviceKind.VIDEO


def test_camera_state_defaults():
    cam = CameraState(name="Cam")
    assert cam.enabled is True
    assert cam.status is RecordingStatus.IDLE
    assert cam.resolution is None
    assert cam.supported_modes == []
    assert cam.last_output is None
    assert cam.last_error is None

import pytest

from pivr180_device.camera import CaptureMode
from pivr180_device.mode import ModeControl, RecordingInProgressError


@pytest.fixture
def requested() -> list[None]:
    return []


@pytest.fixture
def modes(requested: list[None]) -> ModeControl:
    return ModeControl(lambda: requested.append(None))


def test_starts_in_photo_mode(modes: ModeControl):
    assert modes.mode == CaptureMode.PHOTO
    assert not modes.switching


def test_requesting_another_mode_switches_until_the_cameras_run_in_it(
    modes: ModeControl, requested: list[None]
):
    modes.request(CaptureMode.VIDEO)
    switching = modes.switching
    modes.switched(CaptureMode.VIDEO)

    assert switching
    assert requested == [None]
    assert modes.mode == CaptureMode.VIDEO
    assert not modes.switching


def test_requesting_the_current_mode_does_not_switch(
    modes: ModeControl, requested: list[None]
):
    modes.request(CaptureMode.PHOTO)

    assert requested == []
    assert not modes.switching


def test_keeps_switching_when_another_mode_was_requested_meanwhile(
    modes: ModeControl, requested: list[None]
):
    modes.request(CaptureMode.VIDEO)
    modes.request(CaptureMode.PHOTO)
    modes.switched(CaptureMode.VIDEO)
    still_switching = modes.switching
    modes.switched(CaptureMode.PHOTO)

    assert still_switching
    assert requested == [None, None]
    assert not modes.switching


def test_refuses_to_switch_while_recording(modes: ModeControl, requested: list[None]):
    modes.request(CaptureMode.VIDEO)
    modes.switched(CaptureMode.VIDEO)

    with modes.recording(), pytest.raises(RecordingInProgressError):
        modes.request(CaptureMode.PHOTO)
    modes.request(CaptureMode.PHOTO)

    assert requested == [None, None]
    assert modes.mode == CaptureMode.PHOTO


def test_tells_whether_a_recording_is_under_way(modes: ModeControl):
    before = modes.is_recording
    with modes.recording():
        during = modes.is_recording

    assert (before, during, modes.is_recording) == (False, True, False)

import json
import logging
import threading
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from pivr180_device.camera import CameraPair, FrameMetadata
from pivr180_device.camera.fake import FakeCamera, FakeFrame
from pivr180_device.camera_settings import (
    DEFAULT_SETTINGS,
    CameraSettings,
    CameraSettingsControl,
    CamerasNotReadyError,
    SettingsFile,
)
from pivr180_device.exposure import ExposureSettings, ExposureSync, ManualExposure
from pivr180_device.slot import CameraSlot, LiveCameras

DEFAULTS = {
    "exposure_value": 0.0,
    "white_balance": "auto",
    "contrast": 1.0,
    "exposure_mode": "auto",
    "exposure_time_us": 8_000,
    "analogue_gain": 1.0,
}
CHANGED = {
    "exposure_value": -1.5,
    "white_balance": "daylight",
    "contrast": 1.2,
    "exposure_mode": "manual",
    "exposure_time_us": 4_000,
    "analogue_gain": 2.0,
}
CHANGED_CONTROLS = {
    "ExposureValue": -1.5,
    "AwbMode": 5,
    "Contrast": 1.2,
    "AeEnable": False,
    "ExposureTime": 4_000,
    "AnalogueGain": 2.0,
}
CHANGED_LEFT_CONTROLS = {**CHANGED_CONTROLS, "AwbEnable": True}
CHANGED_RIGHT_CONTROLS = {**CHANGED_CONTROLS, "AwbEnable": False}


def make_frame() -> FakeFrame:
    return FakeFrame(
        FrameMetadata(
            sensor_timestamp_ns=0,
            exposure_time_us=10_000,
            analogue_gain=1.0,
            colour_gains=(2.0, 1.5),
        )
    )


def live_cameras() -> tuple[LiveCameras, FakeCamera, FakeCamera]:
    left = FakeCamera("left", frames=[make_frame(), make_frame()])
    right = FakeCamera("right", frames=[make_frame()])
    pair = CameraPair(left=left, right=right)
    pair.start()
    exposure = ExposureSync(pair, settle_frames=0, stable_frames=1)
    return LiveCameras(pair=pair, exposure=exposure), left, right


@pytest.fixture
def slot() -> CameraSlot:
    return CameraSlot()


@pytest.fixture
def control(slot: CameraSlot) -> CameraSettingsControl:
    return CameraSettingsControl(slot)


@pytest.fixture
def attached(slot: CameraSlot) -> Iterator[tuple[LiveCameras, FakeCamera, FakeCamera]]:
    cameras = live_cameras()
    with slot.attach(cameras[0]):
        yield cameras


@pytest.mark.parametrize(
    ("white_balance", "awb_mode"),
    [
        ("auto", 0),
        ("incandescent", 1),
        ("tungsten", 2),
        ("fluorescent", 3),
        ("indoor", 4),
        ("daylight", 5),
        ("cloudy", 6),
    ],
)
def test_settings_convert_to_libcamera_controls(white_balance: str, awb_mode: int):
    settings = CameraSettings.model_validate(
        {"exposure_value": 0.5, "white_balance": white_balance, "contrast": 1.5}
    )

    assert settings.to_controls() == {
        "ExposureValue": 0.5,
        "AwbMode": awb_mode,
        "Contrast": 1.5,
    }


def test_manual_exposure_is_given_only_in_manual_mode():
    manual = CameraSettings.model_validate(CHANGED)
    auto = CameraSettings.model_validate({**CHANGED, "exposure_mode": "auto"})

    assert manual.manual_exposure() == ManualExposure(
        exposure_time_us=4_000, analogue_gain=2.0
    )
    assert auto.manual_exposure() is None


def test_control_starts_with_the_defaults(control: CameraSettingsControl):
    assert control.current.model_dump() == DEFAULTS


def test_apply_sets_the_settings_on_both_cameras(
    control: CameraSettingsControl,
    attached: tuple[LiveCameras, FakeCamera, FakeCamera],
):
    _, left, right = attached

    applied = control.apply(CameraSettings.model_validate(CHANGED))

    assert applied.model_dump() == CHANGED
    assert control.current.model_dump() == CHANGED
    assert left.controls == CHANGED_LEFT_CONTROLS
    assert right.controls == CHANGED_RIGHT_CONTROLS


@pytest.mark.parametrize(
    "body",
    [
        {**CHANGED, "exposure_value": -2.1},
        {**CHANGED, "exposure_value": 2.1},
        {**CHANGED, "exposure_value": "bright"},
        {**CHANGED, "white_balance": "custom"},
        {**CHANGED, "contrast": -0.1},
        {**CHANGED, "contrast": 2.1},
        {"exposure_value": -1.5, "white_balance": "daylight"},
        {**CHANGED, "saturation": 1.0},
        {**CHANGED, "exposure_mode": "shutter_priority"},
        {**CHANGED, "exposure_time_us": 99},
        {**CHANGED, "exposure_time_us": 66_668},
        {**CHANGED, "analogue_gain": 0.9},
        {**CHANGED, "analogue_gain": 16.1},
    ],
)
def test_settings_reject_invalid_values(body: dict[str, Any]):
    with pytest.raises(ValidationError):
        CameraSettings.model_validate(body)


@pytest.mark.parametrize("value", [-2.0, 2.0])
def test_settings_accept_the_exposure_value_limits(value: float):
    settings = CameraSettings.model_validate({**CHANGED, "exposure_value": value})

    assert settings.exposure_value == value


@pytest.mark.parametrize("value", [0.0, 2.0])
def test_settings_accept_the_contrast_limits(value: float):
    settings = CameraSettings.model_validate({**CHANGED, "contrast": value})

    assert settings.contrast == value


def test_apply_is_unavailable_until_the_cameras_are_ready(
    control: CameraSettingsControl,
):
    with pytest.raises(CamerasNotReadyError):
        control.apply(CameraSettings.model_validate(CHANGED))

    assert control.current.model_dump() == DEFAULTS


def test_control_keeps_the_settings_after_the_cameras_are_detached(
    slot: CameraSlot, control: CameraSettingsControl
):
    cameras, _, _ = live_cameras()
    with slot.attach(cameras):
        control.apply(CameraSettings.model_validate(CHANGED))

    with pytest.raises(CamerasNotReadyError):
        control.apply(DEFAULT_SETTINGS)
    assert control.current.model_dump() == CHANGED


def test_apply_during_a_shot_applies_after_the_shot(
    control: CameraSettingsControl,
    attached: tuple[LiveCameras, FakeCamera, FakeCamera],
):
    cameras, left, right = attached
    entered = threading.Event()
    release = threading.Event()
    contrast_during_shot: list[float | None] = []

    def capture(settings: ExposureSettings) -> None:
        entered.set()
        release.wait(timeout=5)
        contrast_during_shot.append(left.controls.get("Contrast"))
        contrast_during_shot.append(right.controls.get("Contrast"))

    shooting = threading.Thread(target=cameras.exposure.shoot, args=(capture,))
    shooting.start()
    assert entered.wait(timeout=5)
    applied: list[CameraSettings] = []
    applying = threading.Thread(
        target=lambda: applied.append(
            control.apply(CameraSettings.model_validate(CHANGED))
        )
    )
    applying.start()
    applying.join(timeout=0.2)
    still_applying = applying.is_alive()
    release.set()
    shooting.join(timeout=5)
    applying.join(timeout=5)

    assert still_applying
    assert contrast_during_shot == [None, None]
    assert [settings.model_dump() for settings in applied] == [CHANGED]
    assert left.controls["Contrast"] == 1.2
    assert right.controls["Contrast"] == 1.2


class RecordingSettingsFile(SettingsFile):
    def __init__(self, path: Path) -> None:
        super().__init__(path)
        self.saved: list[CameraSettings] = []

    def save(self, settings: CameraSettings) -> None:
        self.saved.append(settings)
        super().save(settings)


def write_settings(path: Path, settings: dict[str, Any]) -> None:
    path.write_text(json.dumps(settings), encoding="utf-8")


def test_settings_file_round_trips_the_settings(tmp_path: Path):
    file = SettingsFile(tmp_path / "camera_settings.json")
    settings = CameraSettings.model_validate(CHANGED)

    file.save(settings)

    assert file.load() == settings
    assert json.loads(file.path.read_text(encoding="utf-8")) == CHANGED


def test_saving_leaves_only_the_settings_file(tmp_path: Path):
    file = SettingsFile(tmp_path / "camera_settings.json")

    file.save(CameraSettings.model_validate(CHANGED))
    file.save(DEFAULT_SETTINGS)

    assert [path.name for path in tmp_path.iterdir()] == ["camera_settings.json"]
    assert file.load() == DEFAULT_SETTINGS


def test_saving_keeps_the_old_file_and_no_temporary_file_when_replacing_fails(
    tmp_path: Path,
):
    target = tmp_path / "camera_settings.json"
    target.mkdir()

    with pytest.raises(OSError):
        SettingsFile(target).save(CameraSettings.model_validate(CHANGED))

    assert [path.name for path in tmp_path.iterdir()] == ["camera_settings.json"]
    assert target.is_dir()


def test_loading_a_missing_file_gives_the_defaults_without_a_warning(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
):
    path = tmp_path / "camera_settings.json"

    with caplog.at_level(logging.INFO):
        settings = SettingsFile(path).load()

    assert settings == DEFAULT_SETTINGS
    assert [record.levelno for record in caplog.records] == [logging.INFO]
    assert str(path) in caplog.text


@pytest.mark.parametrize(
    "content",
    [
        b"",
        b"{",
        b"\xff\xfe",
        b"[]",
        b"null",
        json.dumps({**CHANGED, "exposure_value": "bright"}).encode(),
        json.dumps({**CHANGED, "exposure_value": 2.1}).encode(),
        json.dumps({**CHANGED, "white_balance": "custom"}).encode(),
        json.dumps({**CHANGED, "contrast": -0.1}).encode(),
        json.dumps({"exposure_value": -1.5, "white_balance": "daylight"}).encode(),
        json.dumps({**CHANGED, "saturation": 1.0}).encode(),
        json.dumps({**CHANGED, "exposure_time_us": 66_668}).encode(),
    ],
)
def test_loading_a_corrupt_file_gives_the_defaults_with_a_warning(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, content: bytes
):
    path = tmp_path / "camera_settings.json"
    path.write_bytes(content)

    settings = SettingsFile(path).load()

    assert settings == DEFAULT_SETTINGS
    assert [record.levelno for record in caplog.records] == [logging.WARNING]
    assert str(path) in caplog.text


def test_loading_an_unreadable_file_gives_the_defaults_with_a_warning(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
):
    path = tmp_path / "camera_settings.json"
    path.mkdir()

    settings = SettingsFile(path).load()

    assert settings == DEFAULT_SETTINGS
    assert [record.levelno for record in caplog.records] == [logging.WARNING]
    assert str(path) in caplog.text


def test_loading_a_file_saved_before_manual_exposure_keeps_its_settings(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
):
    path = tmp_path / "camera_settings.json"
    write_settings(
        path, {"exposure_value": -1.5, "white_balance": "daylight", "contrast": 1.2}
    )

    settings = SettingsFile(path).load()

    assert settings.model_dump() == {
        **DEFAULTS,
        "exposure_value": -1.5,
        "white_balance": "daylight",
        "contrast": 1.2,
    }
    assert logging.WARNING not in [record.levelno for record in caplog.records]


def test_control_starts_with_the_saved_settings(slot: CameraSlot, tmp_path: Path):
    path = tmp_path / "camera_settings.json"
    write_settings(path, CHANGED)

    control = CameraSettingsControl(slot, SettingsFile(path))

    assert control.current == CameraSettings.model_validate(CHANGED)


def test_apply_saves_the_applied_settings(
    slot: CameraSlot,
    attached: tuple[LiveCameras, FakeCamera, FakeCamera],
    tmp_path: Path,
):
    file = SettingsFile(tmp_path / "camera_settings.json")
    control = CameraSettingsControl(slot, file)

    control.apply(CameraSettings.model_validate(CHANGED))

    assert file.load() == CameraSettings.model_validate(CHANGED)


def test_applying_unchanged_settings_does_not_save_again(
    slot: CameraSlot,
    attached: tuple[LiveCameras, FakeCamera, FakeCamera],
    tmp_path: Path,
):
    file = RecordingSettingsFile(tmp_path / "camera_settings.json")
    control = CameraSettingsControl(slot, file)
    changed = CameraSettings.model_validate(CHANGED)

    control.apply(DEFAULT_SETTINGS)
    control.apply(changed)
    control.apply(changed)

    assert file.saved == [changed]


def test_settings_are_not_saved_while_the_cameras_are_not_ready(
    slot: CameraSlot, tmp_path: Path
):
    file = RecordingSettingsFile(tmp_path / "camera_settings.json")
    control = CameraSettingsControl(slot, file)

    with pytest.raises(CamerasNotReadyError):
        control.apply(CameraSettings.model_validate(CHANGED))

    assert file.saved == []
    assert not file.path.exists()


def test_a_failed_save_is_logged_and_keeps_the_settings_applied(
    slot: CameraSlot,
    attached: tuple[LiveCameras, FakeCamera, FakeCamera],
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
):
    _, left, right = attached
    path = tmp_path / "missing" / "camera_settings.json"
    control = CameraSettingsControl(slot, SettingsFile(path))

    applied = control.apply(CameraSettings.model_validate(CHANGED))

    assert applied.model_dump() == CHANGED
    assert control.current.model_dump() == CHANGED
    assert left.controls == CHANGED_LEFT_CONTROLS
    assert right.controls == CHANGED_RIGHT_CONTROLS
    assert [record.levelno for record in caplog.records] == [logging.ERROR]
    assert str(path) in caplog.text


def test_restore_applies_the_saved_settings_to_both_cameras(
    slot: CameraSlot,
    attached: tuple[LiveCameras, FakeCamera, FakeCamera],
    tmp_path: Path,
):
    _, left, right = attached
    file = RecordingSettingsFile(tmp_path / "camera_settings.json")
    write_settings(file.path, CHANGED)

    CameraSettingsControl(slot, file).restore()

    assert left.controls == CHANGED_LEFT_CONTROLS
    assert right.controls == CHANGED_RIGHT_CONTROLS
    assert file.saved == []


def test_switching_back_to_auto_exposure_resumes_left_auto_exposure(
    slot: CameraSlot, attached: tuple[LiveCameras, FakeCamera, FakeCamera]
):
    _, left, right = attached
    control = CameraSettingsControl(slot)

    control.apply(CameraSettings.model_validate(CHANGED))
    control.apply(CameraSettings.model_validate({**CHANGED, "exposure_mode": "auto"}))

    assert left.controls["AeEnable"] is True
    assert left.controls["AwbEnable"] is True
    assert right.controls["AeEnable"] is False
    assert right.controls["AwbEnable"] is False


def test_restore_leaves_the_cameras_alone_with_the_defaults(
    slot: CameraSlot, attached: tuple[LiveCameras, FakeCamera, FakeCamera]
):
    _, left, right = attached

    CameraSettingsControl(slot).restore()

    assert left.controls_history == []
    assert right.controls_history == []


def test_restore_needs_the_cameras_to_be_ready(slot: CameraSlot, tmp_path: Path):
    path = tmp_path / "camera_settings.json"
    write_settings(path, CHANGED)
    control = CameraSettingsControl(slot, SettingsFile(path))

    with pytest.raises(CamerasNotReadyError):
        control.restore()

import errno
import io
import itertools
import json
import logging
import queue
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import replace
from datetime import UTC, datetime
from importlib.metadata import entry_points
from pathlib import Path
from typing import Any

import pytest

from pivr180_device.aoa.fake import (
    FakeAccessoryPort,
    FakeUsbBus,
    GatedAccessoryPort,
    fake_accessory,
)
from pivr180_device.aoa.frame import FrameDecoder, FrameKind, encode_frame, json_frame
from pivr180_device.app import (
    EXIT_ERROR,
    EXIT_INTERRUPTED,
    EXIT_OK,
    run,
    stdin_triggers,
)
from pivr180_device.app import main as capture_main
from pivr180_device.camera import CameraPair, CaptureMode, Controls, FrameMetadata
from pivr180_device.camera.fake import FakeCamera, FakeFrame
from pivr180_device.camera_settings import CameraSettingsControl, SettingsFile
from pivr180_device.exposure import ExposureSync
from pivr180_device.mode import MODE_SWITCH, ModeControl
from pivr180_device.recording import RecordingStop, StopReason
from pivr180_device.shutdown import ShutdownRequest
from pivr180_device.slot import CameraSlot
from pivr180_device.status import Status, StatusBoard
from pivr180_device.storage import CaptureStorage

AUTO = FrameMetadata(
    sensor_timestamp_ns=0,
    exposure_time_us=20_000,
    analogue_gain=2.0,
    colour_gains=(1.8, 1.4),
)
LOCKED = {
    "AeEnable": False,
    "AwbEnable": False,
    "ExposureTime": 20_000,
    "AnalogueGain": 2.0,
    "ColourGains": (1.8, 1.4),
}
FRAME_INTERVAL_NS = 1_000
PLENTY = 50_000_000_000
CAPTURE_TIME = datetime(2026, 11, 7, 12, 34, 56, tzinfo=UTC)


class CameraBus:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._clock = itertools.count(1)
        self.overlaps: list[str] = []

    @contextmanager
    def use(self, name: str) -> Iterator[None]:
        if not self._lock.acquire(blocking=False):
            self.overlaps.append(name)
            time.sleep(0.001)
            yield
            return
        try:
            time.sleep(0.001)
            yield
        finally:
            self._lock.release()

    def next_timestamp_ns(self) -> int:
        return next(self._clock) * FRAME_INTERVAL_NS


class AutoCamera(FakeCamera):
    def __init__(self, camera_id: str, bus: CameraBus) -> None:
        super().__init__(camera_id)
        self.bus = bus
        self.auto = AUTO
        self.failing_captures = 0
        self.broken = threading.Event()
        self.metadata_error: Exception | None = None
        self.captured_with: list[Controls] = []
        self.rejected_controls: Controls | None = None

    def set_controls(self, controls: Controls) -> None:
        with self.bus.use(f"{self.camera_id}.set_controls"):
            if controls == self.rejected_controls:
                raise RuntimeError(f"camera {self.camera_id} rejected {controls}")
            super().set_controls(controls)

    def capture_metadata(self) -> FrameMetadata:
        with self.bus.use(f"{self.camera_id}.capture_metadata"):
            if self.metadata_error is not None:
                raise self.metadata_error
            if self.broken.is_set():
                raise RuntimeError(f"camera {self.camera_id} disconnected")
            return self._metadata()

    def capture_frame(self) -> FakeFrame:
        with self.bus.use(f"{self.camera_id}.capture_frame"):
            if self.failing_captures:
                self.failing_captures -= 1
                raise RuntimeError(f"camera {self.camera_id} dropped a frame")
            frame = FakeFrame(self._metadata(), image=f"{self.camera_id}-jpeg".encode())
            self.captured_with.append(self.controls)
            return frame

    def _metadata(self) -> FrameMetadata:
        if not self.started:
            raise RuntimeError(f"camera {self.camera_id} is not started")
        controls = self.controls
        auto_exposure = controls.get("AeEnable", True)
        auto_wb = controls.get("AwbEnable", True)
        return FrameMetadata(
            sensor_timestamp_ns=self.bus.next_timestamp_ns(),
            exposure_time_us=self.auto.exposure_time_us
            if auto_exposure
            else controls["ExposureTime"],
            analogue_gain=self.auto.analogue_gain
            if auto_exposure
            else controls["AnalogueGain"],
            colour_gains=self.auto.colour_gains if auto_wb else controls["ColourGains"],
        )


@pytest.fixture(autouse=True)
def settings_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    # Not the real default: it would read and write the settings of this host.
    path = tmp_path / "camera_settings.json"
    monkeypatch.setattr("pivr180_device.app.DEFAULT_SETTINGS_FILE", path)
    return path


@pytest.fixture
def bus() -> CameraBus:
    return CameraBus()


@pytest.fixture
def left(bus: CameraBus) -> AutoCamera:
    return AutoCamera("left", bus)


@pytest.fixture
def right(bus: CameraBus) -> AutoCamera:
    right = AutoCamera("right", bus)
    # Not AUTO: right must end up with left's values only by copying them.
    right.auto = replace(
        AUTO, exposure_time_us=5_000, analogue_gain=8.0, colour_gains=(1.0, 3.0)
    )
    return right


@pytest.fixture
def pair(left: AutoCamera, right: AutoCamera) -> CameraPair:
    return CameraPair(left=left, right=right)


@pytest.fixture
def storage(tmp_path: Path) -> CaptureStorage:
    return CaptureStorage(tmp_path / "captures", clock=lambda: CAPTURE_TIME)


def wait_for(predicate: Callable[[], bool], timeout_s: float = 5.0) -> bool:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.001)
    return predicate()


def preview_threads() -> list[threading.Thread]:
    return [
        thread
        for thread in threading.enumerate()
        if thread.name == "exposure-preview" and thread.is_alive()
    ]


def captures(storage: CaptureStorage) -> list[Path]:
    if not storage.root.exists():
        return []
    return sorted(storage.root.iterdir())


def right_has_copied(right: AutoCamera, metadata: FrameMetadata) -> bool:
    controls = right.controls
    return (
        controls.get("ExposureTime") == metadata.exposure_time_us
        and controls.get("AnalogueGain") == metadata.analogue_gain
        and controls.get("ColourGains") == metadata.colour_gains
    )


def test_preview_keeps_copying_left_exposure_and_wb_to_right(
    pair: CameraPair, left: AutoCamera, right: AutoCamera, storage: CaptureStorage
):
    copied: list[bool] = []

    def triggers() -> Iterator[None]:
        copied.append(wait_for(lambda: right_has_copied(right, AUTO)))
        left.auto = replace(
            AUTO, exposure_time_us=40_000, analogue_gain=4.0, colour_gains=(2.2, 1.1)
        )
        copied.append(wait_for(lambda: right_has_copied(right, left.auto)))
        yield from ()

    run(pair, storage, triggers())

    assert copied == [True, True]
    assert right.controls["AeEnable"] is False
    assert right.controls["AwbEnable"] is False
    assert left.controls["AeEnable"] is True
    assert captures(storage) == []


def test_trigger_saves_a_pair_shot_with_exposure_locked_on_both_cameras(
    pair: CameraPair,
    left: AutoCamera,
    right: AutoCamera,
    storage: CaptureStorage,
    meta_validator,
):
    run(pair, storage, [None])

    [directory] = captures(storage)
    assert directory.name == "20261107-123456-000"
    assert (directory / "left.jpg").read_bytes() == b"left-jpeg"
    assert (directory / "right.jpg").read_bytes() == b"right-jpeg"
    meta = json.loads((directory / "meta.json").read_text(encoding="utf-8"))
    meta_validator.validate(meta)
    assert meta["exposure"] == {
        "exposure_time_us": 20_000,
        "analogue_gain": 2.0,
        "colour_gains": [1.8, 1.4],
    }
    assert meta["sync"]["warning"] is False
    assert left.captured_with and right.captured_with
    for controls in left.captured_with + right.captured_with:
        assert {key: controls[key] for key in LOCKED} == LOCKED


def test_returns_to_auto_exposure_preview_after_each_shot(
    pair: CameraPair, left: AutoCamera, right: AutoCamera, storage: CaptureStorage
):
    after_shot: list[bool] = []

    def triggers() -> Iterator[None]:
        yield
        left.auto = replace(AUTO, exposure_time_us=30_000)
        after_shot.append(left.controls["AeEnable"])
        after_shot.append(wait_for(lambda: right_has_copied(right, left.auto)))

    run(pair, storage, triggers())

    assert after_shot == [True, True]


def test_multiple_triggers_save_separate_captures_without_concurrent_camera_access(
    pair: CameraPair, bus: CameraBus, storage: CaptureStorage, meta_validator
):
    run(pair, storage, [None, None, None])

    directories = captures(storage)
    assert [directory.name for directory in directories] == [
        "20261107-123456-000",
        "20261107-123456-001",
        "20261107-123456-002",
    ]
    for directory in directories:
        meta_validator.validate(
            json.loads((directory / "meta.json").read_text(encoding="utf-8"))
        )
    assert bus.overlaps == []


def test_failed_capture_is_reported_and_the_next_trigger_still_shoots(
    pair: CameraPair,
    left: AutoCamera,
    storage: CaptureStorage,
    caplog: pytest.LogCaptureFixture,
):
    left.failing_captures = 1

    with caplog.at_level(logging.INFO, logger="pivr180_device.app"):
        run(pair, storage, [None, None])

    assert len(captures(storage)) == 1
    [failure] = [record for record in caplog.records if record.levelname == "ERROR"]
    assert "capture failed" in failure.getMessage()
    assert failure.exc_info is not None
    assert "dropped a frame" in str(failure.exc_info[1])


def test_failed_capture_resumes_the_preview_before_the_next_trigger(
    pair: CameraPair, left: AutoCamera, right: AutoCamera, storage: CaptureStorage
):
    left.failing_captures = 1
    resumed: list[bool] = []

    def triggers() -> Iterator[None]:
        yield
        left.auto = replace(AUTO, exposure_time_us=30_000)
        resumed.append(left.controls["AeEnable"])
        resumed.append(wait_for(lambda: right_has_copied(right, left.auto)))
        yield

    run(pair, storage, triggers())

    assert resumed == [True, True]
    assert len(captures(storage)) == 1


def test_stops_with_an_error_when_the_preview_cannot_be_resumed_after_a_shot(
    pair: CameraPair, left: AutoCamera, right: AutoCamera, storage: CaptureStorage
):
    shots_after_failure: list[None] = []

    def triggers() -> Iterator[None]:
        right.rejected_controls = Controls(AeEnable=False, AwbEnable=False)
        yield
        shots_after_failure.append(None)
        yield

    with pytest.raises(RuntimeError, match="camera right rejected"):
        run(pair, storage, triggers())

    assert shots_after_failure == []
    assert len(captures(storage)) == 1
    assert not left.started
    assert not right.started
    assert preview_threads() == []


def test_main_exits_with_failure_when_the_preview_cannot_be_resumed(
    pair: CameraPair, left: AutoCamera, right: AutoCamera, tmp_path: Path
):
    open_pair = OpenPairRecorder(pair)

    class RejectingResumeStdin(io.StringIO):
        def __iter__(self) -> Iterator[str]:
            # Not set before main(): ExposurePreview.start() resumes the preview too.
            right.rejected_controls = Controls(AeEnable=False, AwbEnable=False)
            yield "\n"
            yield "\n"

    code = main(
        ["--shutter", "stdin", "--captures-dir", str(tmp_path / "captures")],
        open_pair=open_pair,
        stdin=RejectingResumeStdin(),
    )

    assert code == EXIT_ERROR
    assert len(list((tmp_path / "captures").iterdir())) == 1
    assert open_pair.closed
    assert not left.started
    assert not right.started
    assert preview_threads() == []


def test_failed_save_is_reported_and_cameras_are_still_released(
    pair: CameraPair,
    left: AutoCamera,
    right: AutoCamera,
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
):
    storage = CaptureStorage(tmp_path / "missing" / "captures")

    with caplog.at_level(logging.ERROR, logger="pivr180_device.app"):
        run(pair, storage, [None])

    assert not (tmp_path / "missing").exists()
    assert any("capture failed" in record.getMessage() for record in caplog.records)
    assert not left.started
    assert not right.started


def test_logs_a_warning_when_the_saved_pair_exceeds_the_sync_threshold(
    pair: CameraPair,
    right: AutoCamera,
    storage: CaptureStorage,
    caplog: pytest.LogCaptureFixture,
):
    original = right._metadata

    def late_metadata() -> FrameMetadata:
        metadata = original()
        return replace(
            metadata, sensor_timestamp_ns=metadata.sensor_timestamp_ns + 5_000_000
        )

    right._metadata = late_metadata

    with caplog.at_level(logging.WARNING, logger="pivr180_device.app"):
        run(pair, storage, [None])

    [directory] = captures(storage)
    assert any(
        record.levelname == "WARNING" and "sync warning" in record.getMessage()
        for record in caplog.records
    )
    meta = json.loads((directory / "meta.json").read_text(encoding="utf-8"))
    assert meta["sync"]["warning"] is True


def test_stops_with_an_error_when_the_preview_sync_dies(
    pair: CameraPair, left: AutoCamera, right: AutoCamera, storage: CaptureStorage
):
    def triggers() -> Iterator[None]:
        left.broken.set()
        assert wait_for(lambda: not preview_threads())
        yield
        yield

    with pytest.raises(RuntimeError, match="exposure preview stopped on error"):
        run(pair, storage, triggers())

    assert captures(storage) == []
    assert not left.started
    assert not right.started


def test_releases_cameras_and_stops_preview_when_triggers_end(
    pair: CameraPair, left: AutoCamera, right: AutoCamera, storage: CaptureStorage
):
    run(pair, storage, [None])

    assert not left.started
    assert not right.started
    assert preview_threads() == []


def test_releases_cameras_and_stops_preview_on_keyboard_interrupt(
    pair: CameraPair, left: AutoCamera, right: AutoCamera, storage: CaptureStorage
):
    def triggers() -> Iterator[None]:
        yield
        raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        run(pair, storage, triggers())

    assert len(captures(storage)) == 1
    assert not left.started
    assert not right.started
    assert preview_threads() == []


def test_lends_the_cameras_to_the_app_once_ready_to_shoot(
    pair: CameraPair, left: AutoCamera, storage: CaptureStorage
):
    slot = CameraSlot()
    ready_while_syncing: list[bool] = []
    lent: list[tuple[object, object, bool]] = []
    sync = left.capture_metadata

    def capture_metadata() -> FrameMetadata:
        if not ready_while_syncing:
            ready_while_syncing.append(slot.ready)
        return sync()

    left.capture_metadata = capture_metadata  # type: ignore[method-assign]

    def triggers() -> Iterator[None]:
        with slot.borrow() as cameras:
            assert cameras is not None
            lent.append((cameras.pair, cameras.exposure, bool(preview_threads())))
        yield from ()

    run(pair, storage, triggers(), slot=slot)

    assert ready_while_syncing == [False]
    [(lent_pair, exposure, previewing)] = lent
    assert lent_pair is pair
    assert isinstance(exposure, ExposureSync)
    assert previewing
    assert not slot.ready


def test_restores_the_saved_settings_before_the_first_shot(
    pair: CameraPair,
    left: AutoCamera,
    right: AutoCamera,
    storage: CaptureStorage,
    tmp_path: Path,
):
    slot = CameraSlot()
    path = tmp_path / "saved_settings.json"
    path.write_text(
        json.dumps({"exposure_value": 1.0, "white_balance": "cloudy", "contrast": 0.5}),
        encoding="utf-8",
    )

    run(
        pair,
        storage,
        [None],
        slot=slot,
        settings=CameraSettingsControl(slot, SettingsFile(path)),
    )

    restored = {"ExposureValue": 1.0, "AwbMode": 6, "Contrast": 0.5}
    for camera in (left, right):
        assert camera.captured_with
        for captured_with in camera.captured_with:
            assert restored.items() <= captured_with.items()


def test_shoots_both_cameras_with_the_saved_manual_exposure(
    pair: CameraPair,
    left: AutoCamera,
    right: AutoCamera,
    storage: CaptureStorage,
    tmp_path: Path,
):
    slot = CameraSlot()
    path = tmp_path / "saved_settings.json"
    path.write_text(
        json.dumps(
            {
                "exposure_value": 0.0,
                "white_balance": "auto",
                "contrast": 1.0,
                "exposure_mode": "manual",
                "exposure_time_us": 2_000,
                "analogue_gain": 4.0,
            }
        ),
        encoding="utf-8",
    )

    run(
        pair,
        storage,
        [None],
        slot=slot,
        settings=CameraSettingsControl(slot, SettingsFile(path)),
    )

    [directory] = storage.root.iterdir()
    meta = json.loads((directory / "meta.json").read_text(encoding="utf-8"))
    for camera in (left, right):
        assert camera.captured_with
        for captured_with in camera.captured_with:
            assert captured_with["ExposureTime"] == 2_000
            assert captured_with["AnalogueGain"] == 4.0
    assert meta["exposure"]["exposure_time_us"] == 2_000
    assert meta["exposure"]["analogue_gain"] == 4.0
    assert left.controls["AeEnable"] is False


def test_takes_the_cameras_back_from_the_app_before_stopping_them(
    pair: CameraPair, left: AutoCamera, storage: CaptureStorage
):
    slot = CameraSlot()
    ready_at_stop: list[bool] = []
    stop = left.stop

    def recording_stop() -> None:
        ready_at_stop.append(slot.ready)
        stop()

    left.stop = recording_stop  # type: ignore[method-assign]

    def triggers() -> Iterator[None]:
        assert slot.ready
        yield
        raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        run(pair, storage, triggers(), slot=slot)

    assert ready_at_stop == [False]


def test_waits_for_both_cameras_to_sync_before_preview(
    pair: CameraPair, left: AutoCamera, right: AutoCamera, storage: CaptureStorage
):
    right.metadata_error = TimeoutError("cameras did not synchronise")
    triggered: list[None] = []

    def triggers() -> Iterator[None]:
        triggered.append(None)
        yield

    with pytest.raises(TimeoutError, match="did not synchronise"):
        run(pair, storage, triggers())

    assert triggered == []
    assert left.controls_history == []
    assert not left.started
    assert not right.started


def switches(modes: ModeControl, *steps: CaptureMode | None) -> Iterator[object]:
    for step in steps:
        if step is None:
            yield None
        else:
            modes.request(step)
            yield MODE_SWITCH


def test_starts_in_photo_mode(
    pair: CameraPair, left: AutoCamera, right: AutoCamera, storage: CaptureStorage
):
    run(pair, storage, [], modes=ModeControl(lambda: None))

    assert left.started_modes == [CaptureMode.PHOTO]
    assert right.started_modes == [CaptureMode.PHOTO]


def test_switching_modes_restarts_the_cameras_and_waits_for_sync_again(
    pair: CameraPair, left: AutoCamera, right: AutoCamera, storage: CaptureStorage
):
    slot = CameraSlot()
    modes = ModeControl(lambda: None)
    log: list[tuple[object, ...]] = []
    start, stop, sync = left.start, left.stop, right.capture_metadata

    def recording_start(mode: CaptureMode = CaptureMode.PHOTO) -> None:
        log.append(("start", mode, slot.ready))
        start(mode)

    def recording_stop() -> None:
        log.append(("stop", slot.ready))
        stop()

    def recording_sync() -> FrameMetadata:
        if log[-1][0] == "start":
            log.append(("sync", slot.ready))
        return sync()

    left.start = recording_start  # type: ignore[method-assign]
    left.stop = recording_stop  # type: ignore[method-assign]
    right.capture_metadata = recording_sync  # type: ignore[method-assign]

    run(
        pair,
        storage,
        switches(modes, CaptureMode.VIDEO, CaptureMode.PHOTO),
        slot=slot,
        modes=modes,
    )

    assert log == [
        ("start", CaptureMode.PHOTO, False),
        ("sync", False),
        ("stop", False),
        ("start", CaptureMode.VIDEO, False),
        ("sync", False),
        ("stop", False),
        ("start", CaptureMode.PHOTO, False),
        ("sync", False),
        ("stop", False),
    ]
    assert right.started_modes == [
        CaptureMode.PHOTO,
        CaptureMode.VIDEO,
        CaptureMode.PHOTO,
    ]


def test_switching_to_the_current_mode_keeps_the_cameras_running(
    pair: CameraPair, left: AutoCamera, storage: CaptureStorage
):
    modes = ModeControl(lambda: None)

    run(pair, storage, [MODE_SWITCH], modes=modes)

    assert left.started_modes == [CaptureMode.PHOTO]
    assert not modes.switching


def test_shows_switching_until_the_cameras_are_ready_in_the_new_mode(
    pair: CameraPair, storage: CaptureStorage
):
    board = StatusBoard(storage, measure_free_bytes=lambda path: 1)
    modes = ModeControl(lambda: None, board)
    states: list[str] = []
    board.subscribe(lambda message: states.append(message["state"]))

    run(
        pair,
        storage,
        switches(modes, CaptureMode.VIDEO, CaptureMode.PHOTO),
        board=board,
        modes=modes,
    )

    assert states == ["idle", "switching", "idle", "switching", "idle"]
    assert not modes.switching


def test_records_in_video_mode_and_shoots_a_photo_again_after_switching_back(
    pair: CameraPair, left: AutoCamera, storage: CaptureStorage
):
    board = StatusRecorder(storage)
    modes = ModeControl(lambda: None, board)
    left.recording_frames = [(b"\xff\xd8video\xff\xd9", 1_000)]

    run(
        pair,
        storage,
        switches(modes, CaptureMode.VIDEO, None, None, CaptureMode.PHOTO, None),
        board=board,
        modes=modes,
        measure_free_bytes=lambda path: PLENTY,
    )

    assert board.statuses == [
        Status.IDLE,
        Status.IDLE,
        Status.IDLE,
        Status.IDLE,
        Status.CAPTURING,
        Status.IDLE,
    ]
    video, photo = captures(storage)
    assert (video / "left.mjpeg").read_bytes() == b"\xff\xd8video\xff\xd9"
    assert read_meta(video)["recording"]["stop_reason"] == "user"
    assert (photo / "left.jpg").read_bytes() == b"left-jpeg"


def video_triggers(modes: ModeControl, *steps: object) -> Iterator[object]:
    modes.request(CaptureMode.VIDEO)
    yield MODE_SWITCH
    for step in steps:
        if isinstance(step, BaseException):
            raise step
        yield step


def read_meta(directory: Path) -> dict[str, Any]:
    return json.loads((directory / "meta.json").read_text(encoding="utf-8"))


def test_shutter_in_video_mode_starts_a_recording_and_the_next_one_stops_it(
    pair: CameraPair,
    left: AutoCamera,
    right: AutoCamera,
    storage: CaptureStorage,
    meta_validator,
):
    board = StatusBoard(storage, measure_free_bytes=lambda path: PLENTY)
    modes = ModeControl(lambda: None, board)
    messages: list[dict[str, Any]] = []
    board.subscribe(messages.append)
    during: list[tuple[bool, bool, bool]] = []

    def steps() -> Iterator[object]:
        yield from video_triggers(modes, None)
        during.append((left.recording, right.recording, modes.is_recording))
        yield None

    run(
        pair,
        storage,
        steps(),
        board=board,
        modes=modes,
        measure_free_bytes=lambda path: PLENTY,
    )

    assert during == [(True, True, True)]
    assert not left.recording
    assert not right.recording
    assert left.recording_controls == [LOCKED]
    assert right.recording_controls == [LOCKED]
    [directory] = captures(storage)
    meta = read_meta(directory)
    meta_validator.validate(meta)
    assert meta["recording"]["stop_reason"] == "user"
    states = [(m["state"], m.get("elapsed_s")) for m in messages]
    assert ("recording", 0) in states
    assert states[-1] == ("idle", None)
    assert messages[-1]["last_capture"] == {
        "id": directory.name,
        "sync_warning": False,
    }


@pytest.mark.parametrize(
    "reason",
    [StopReason.LOW_SPACE, StopReason.DISCONNECTED, StopReason.ERROR],
)
def test_a_stop_request_ends_the_recording_with_its_reason(
    pair: CameraPair, storage: CaptureStorage, reason: StopReason
):
    modes = ModeControl(lambda: None)

    run(
        pair,
        storage,
        video_triggers(modes, None, RecordingStop(reason)),
        modes=modes,
        measure_free_bytes=lambda path: PLENTY,
    )

    [directory] = captures(storage)
    assert read_meta(directory)["recording"]["stop_reason"] == str(reason)


def test_a_stop_request_without_a_recording_is_ignored(
    pair: CameraPair, storage: CaptureStorage
):
    modes = ModeControl(lambda: None)

    run(
        pair,
        storage,
        video_triggers(modes, RecordingStop(StopReason.DISCONNECTED), None),
        modes=modes,
        measure_free_bytes=lambda path: PLENTY,
    )

    [directory] = captures(storage)
    assert read_meta(directory)["recording"]["stop_reason"] == "user"


def test_a_recording_under_way_is_saved_as_the_user_s_when_the_triggers_end(
    pair: CameraPair, left: AutoCamera, storage: CaptureStorage
):
    modes = ModeControl(lambda: None)
    stopped_before_cameras: list[bool] = []
    stop = left.stop

    def recording_stop() -> None:
        stopped_before_cameras.append(not left.recording)
        stop()

    left.stop = recording_stop  # type: ignore[method-assign]

    run(
        pair,
        storage,
        video_triggers(modes, None),
        modes=modes,
        measure_free_bytes=lambda path: PLENTY,
    )

    assert stopped_before_cameras == [True, True]
    [directory] = captures(storage)
    assert read_meta(directory)["recording"]["stop_reason"] == "user"
    assert not modes.is_recording


def test_a_recording_under_way_is_saved_as_an_error_when_the_loop_fails(
    pair: CameraPair, storage: CaptureStorage
):
    modes = ModeControl(lambda: None)

    with pytest.raises(RuntimeError, match="trigger source broke"):
        run(
            pair,
            storage,
            video_triggers(modes, None, RuntimeError("trigger source broke")),
            modes=modes,
            measure_free_bytes=lambda path: PLENTY,
        )

    [directory] = captures(storage)
    assert read_meta(directory)["recording"]["stop_reason"] == "error"


def test_does_not_record_with_less_than_5_gb_free_and_shows_why(
    pair: CameraPair, left: AutoCamera, storage: CaptureStorage
):
    board = StatusRecorder(storage)
    modes = ModeControl(lambda: None, board)
    messages: list[dict[str, Any]] = []
    board.subscribe(messages.append)

    run(
        pair,
        storage,
        video_triggers(modes, None),
        board=board,
        modes=modes,
        measure_free_bytes=lambda path: 4_999_999_999,
    )

    assert captures(storage) == []
    assert left.recording_controls == []
    assert messages[-1]["state"] == "error"
    assert "less than 5 GB" in messages[-1]["error_message"]


def test_a_recording_that_fails_to_start_is_shown_and_the_next_shutter_records(
    pair: CameraPair, right: AutoCamera, storage: CaptureStorage
):
    board = StatusRecorder(storage)
    modes = ModeControl(lambda: None, board)
    messages: list[dict[str, Any]] = []
    board.subscribe(messages.append)
    right.start_recording_error = RuntimeError("no encoder")

    def steps() -> Iterator[object]:
        yield from video_triggers(modes, None)
        errors.append(messages[-1].get("error_message"))
        right.start_recording_error = None
        yield None
        yield None

    errors: list[str | None] = []
    run(
        pair,
        storage,
        steps(),
        board=board,
        modes=modes,
        measure_free_bytes=lambda path: PLENTY,
    )

    assert errors == ["recording failed: no encoder"]
    failed, recorded = captures(storage)
    assert read_meta(failed)["recording"]["stop_reason"] == "error"
    assert read_meta(recorded)["recording"]["stop_reason"] == "user"


def test_a_recording_error_stops_the_recording_through_the_triggers(
    pair: CameraPair, left: AutoCamera, storage: CaptureStorage
):
    board = StatusBoard(storage, measure_free_bytes=lambda path: PLENTY)
    modes = ModeControl(lambda: None, board)
    messages: list[dict[str, Any]] = []
    board.subscribe(messages.append)
    left.recording_error = OSError("disk write failed")
    events: queue.Queue[object] = queue.Queue()
    end = object()

    def steps() -> Iterator[object]:
        yield from video_triggers(modes, None)
        yield from iter(events.get, end)

    def stop_recording(reason: StopReason) -> None:
        events.put(RecordingStop(reason))
        events.put(end)

    run(
        pair,
        storage,
        steps(),
        board=board,
        modes=modes,
        stop_recording=stop_recording,
        measure_free_bytes=lambda path: PLENTY,
    )

    [directory] = captures(storage)
    assert read_meta(directory)["recording"]["stop_reason"] == "error"
    assert messages[-1]["state"] == "error"
    assert messages[-1]["error_message"] == "recording failed: disk write failed"


def test_restores_the_saved_settings_after_each_switch(
    pair: CameraPair,
    left: AutoCamera,
    right: AutoCamera,
    storage: CaptureStorage,
    tmp_path: Path,
):
    slot = CameraSlot()
    modes = ModeControl(lambda: None)
    path = tmp_path / "saved_settings.json"
    path.write_text(
        json.dumps({"exposure_value": 1.0, "white_balance": "cloudy", "contrast": 0.5}),
        encoding="utf-8",
    )

    run(
        pair,
        storage,
        switches(modes, CaptureMode.VIDEO, CaptureMode.PHOTO),
        slot=slot,
        settings=CameraSettingsControl(slot, SettingsFile(path)),
        modes=modes,
    )

    for camera in (left, right):
        restores = [
            controls
            for controls in camera.controls_history
            if controls.get("ExposureValue") == 1.0
        ]
        assert len(restores) == 3


class StatusRecorder(StatusBoard):
    def __init__(self, storage: CaptureStorage) -> None:
        super().__init__(storage, measure_free_bytes=lambda path: 1)
        self.statuses: list[Status] = []

    def show(self, status: Status, error_message: str | None = None) -> None:
        self.statuses.append(status)
        super().show(status, error_message)


def test_shows_idle_when_ready_and_capturing_while_shooting(
    pair: CameraPair, left: AutoCamera, storage: CaptureStorage
):
    board = StatusRecorder(storage)
    statuses = board.statuses
    shown_before_trigger: list[list[Status]] = []
    shown_while_capturing: list[Status] = []
    capture_frame = left.capture_frame

    def recording_capture_frame() -> FakeFrame:
        shown_while_capturing.append(statuses[-1])
        return capture_frame()

    left.capture_frame = recording_capture_frame

    def triggers() -> Iterator[None]:
        shown_before_trigger.append(list(statuses))
        yield
        yield

    run(pair, storage, triggers(), board=board)

    assert shown_before_trigger == [[Status.IDLE]]
    assert statuses == [
        Status.IDLE,
        Status.CAPTURING,
        Status.IDLE,
        Status.CAPTURING,
        Status.IDLE,
    ]
    assert set(shown_while_capturing) == {Status.CAPTURING}
    assert len(captures(storage)) == 2


def test_shows_an_error_after_a_failed_capture_until_the_next_shot(
    pair: CameraPair, left: AutoCamera, storage: CaptureStorage
):
    left.failing_captures = 1
    board = StatusRecorder(storage)
    statuses = board.statuses

    run(pair, storage, [None, None], board=board)

    assert statuses == [
        Status.IDLE,
        Status.CAPTURING,
        Status.ERROR,
        Status.CAPTURING,
        Status.IDLE,
    ]
    assert len(captures(storage)) == 1


def test_shows_nothing_when_the_cameras_fail_to_sync_before_ready(
    pair: CameraPair, right: AutoCamera, storage: CaptureStorage
):
    right.metadata_error = TimeoutError("cameras did not synchronise")
    board = StatusRecorder(storage)
    statuses = board.statuses

    with pytest.raises(TimeoutError):
        run(pair, storage, [None], board=board)

    assert statuses == []


def test_shows_an_error_as_soon_as_the_preview_sync_dies(
    pair: CameraPair, left: AutoCamera, storage: CaptureStorage
):
    board = StatusRecorder(storage)
    statuses = board.statuses
    shown_before_trigger: list[Status] = []

    def triggers() -> Iterator[None]:
        left.broken.set()
        assert wait_for(lambda: not preview_threads())
        shown_before_trigger.append(statuses[-1])
        yield

    with pytest.raises(RuntimeError, match="exposure preview stopped on error"):
        run(pair, storage, triggers(), board=board)

    assert shown_before_trigger == [Status.ERROR]
    assert statuses == [Status.IDLE, Status.ERROR]


def test_keeps_the_error_when_the_preview_sync_dies_before_ready_shows_idle(
    pair: CameraPair,
    left: AutoCamera,
    storage: CaptureStorage,
    caplog: pytest.LogCaptureFixture,
):
    board = StatusRecorder(storage)
    statuses = board.statuses
    shown_before_trigger: list[Status] = []

    class BreakPreviewOnReady(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            if record.getMessage() == "ready to shoot":
                left.broken.set()
                assert wait_for(lambda: not preview_threads())

    def triggers() -> Iterator[None]:
        shown_before_trigger.append(statuses[-1])
        yield

    app_logger = logging.getLogger("pivr180_device.app")
    handler = BreakPreviewOnReady()
    app_logger.addHandler(handler)
    try:
        with (
            caplog.at_level(logging.INFO, logger="pivr180_device.app"),
            pytest.raises(RuntimeError, match="exposure preview stopped on error"),
        ):
            run(pair, storage, triggers(), board=board)
    finally:
        app_logger.removeHandler(handler)

    assert shown_before_trigger == [Status.ERROR]
    assert statuses == [Status.ERROR, Status.IDLE, Status.ERROR]


def test_keeps_the_error_when_the_preview_sync_dies_after_a_shot(
    pair: CameraPair, left: AutoCamera, storage: CaptureStorage
):
    board = StatusRecorder(storage)
    statuses = board.statuses
    capture_frame = left.capture_frame
    shown_after_shot: list[Status] = []

    def breaking_capture_frame() -> FakeFrame:
        frame = capture_frame()
        left.broken.set()
        return frame

    left.capture_frame = breaking_capture_frame

    def triggers() -> Iterator[None]:
        yield
        assert wait_for(lambda: not preview_threads())
        shown_after_shot.append(statuses[-1])
        yield

    with pytest.raises(RuntimeError, match="exposure preview stopped on error"):
        run(pair, storage, triggers(), board=board)

    assert shown_after_shot == [Status.ERROR]
    assert len(captures(storage)) == 1


def status_board(storage: CaptureStorage) -> tuple[StatusBoard, list[dict[str, Any]]]:
    board = StatusBoard(storage, measure_free_bytes=lambda path: 1)
    received: list[dict[str, Any]] = []
    board.subscribe(received.append)
    del received[0]
    return board, received


def test_passes_each_shot_on_to_the_status_board(
    pair: CameraPair, storage: CaptureStorage
):
    board, received = status_board(storage)

    run(pair, storage, [None], board=board)

    last = {"id": "20261107-123456-000", "sync_warning": False}
    assert [
        (message["state"], message["capture_count"], message["last_capture"])
        for message in received
    ] == [("capturing", 0, None), ("capturing", 1, last), ("idle", 1, last)]


def test_passes_a_failed_capture_on_with_its_reason(
    pair: CameraPair, left: AutoCamera, storage: CaptureStorage
):
    left.failing_captures = 1
    board, received = status_board(storage)

    run(pair, storage, [None, None], board=board)

    assert [message["state"] for message in received] == [
        "capturing",
        "error",
        "capturing",
        "capturing",
        "idle",
    ]
    assert received[1]["error_message"] == (
        "capture failed: camera left dropped a frame"
    )
    assert "error_message" not in received[-1]


def test_passes_a_dead_preview_on_with_its_reason(
    pair: CameraPair, left: AutoCamera, storage: CaptureStorage
):
    board, received = status_board(storage)

    def triggers() -> Iterator[None]:
        left.broken.set()
        assert wait_for(lambda: not preview_threads())
        yield

    with pytest.raises(RuntimeError, match="exposure preview stopped on error"):
        run(pair, storage, triggers(), board=board)

    assert received == [
        {
            "type": "status",
            "state": "error",
            "error_message": "camera preview stopped: camera left disconnected",
            "capture_count": 0,
            "free_bytes": 1,
            "last_capture": None,
        }
    ]


@pytest.mark.parametrize(
    ("text", "count"),
    [
        ("", 0),
        ("\n", 1),
        ("\n\n\n", 3),
        ("\nq\n\n", 1),
        ("\n QUIT \n\n", 1),
        ("\nshoot\n", 2),
    ],
)
def test_stdin_triggers_shoot_per_line_until_quit_or_eof(text: str, count: int):
    assert len(list(stdin_triggers(io.StringIO(text)))) == count


def main(argv: list[str] | None = None, **kwargs: Any) -> int:
    # Not the real bus: it would switch whatever phone is plugged into the host.
    kwargs.setdefault("open_usb_bus", lambda: FakeUsbBus([]))
    return capture_main(argv, **kwargs)


class OpenPairRecorder:
    def __init__(self, pair: CameraPair) -> None:
        self.pair = pair
        self.opened_with: list[tuple[int, int]] = []
        self.closed = False

    @contextmanager
    def __call__(self, left_index: int, right_index: int) -> Iterator[CameraPair]:
        self.opened_with.append((left_index, right_index))
        try:
            yield self.pair
        finally:
            self.closed = True


def test_main_shoots_on_each_enter_and_quits_on_q(
    pair: CameraPair, tmp_path: Path, meta_validator
):
    open_pair = OpenPairRecorder(pair)
    root = tmp_path / "captures"

    code = main(
        [
            "--shutter",
            "stdin",
            "--left",
            "1",
            "--right",
            "0",
            "--captures-dir",
            str(root),
        ],
        open_pair=open_pair,
        stdin=io.StringIO("\n\nq\n\n"),
    )

    assert code == EXIT_OK
    assert open_pair.opened_with == [(1, 0)]
    assert open_pair.closed
    directories = sorted(root.iterdir())
    assert len(directories) == 2
    for directory in directories:
        assert {path.name for path in directory.iterdir()} == {
            "left.jpg",
            "right.jpg",
            "meta.json",
        }
        meta_validator.validate(
            json.loads((directory / "meta.json").read_text(encoding="utf-8"))
        )


def test_main_defaults_to_cameras_0_and_1():
    opened: list[tuple[int, int]] = []

    @contextmanager
    def open_pair(left_index: int, right_index: int) -> Iterator[CameraPair]:
        opened.append((left_index, right_index))
        raise RuntimeError("camera index 1 not found; 1 camera(s) attached")
        yield

    assert main([], open_pair=open_pair) == EXIT_ERROR
    assert opened == [(0, 1)]


def test_main_reports_errors_and_exits_with_failure(
    pair: CameraPair,
    left: AutoCamera,
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
):
    open_pair = OpenPairRecorder(pair)
    left.metadata_error = TimeoutError("cameras did not synchronise")

    with caplog.at_level(logging.ERROR, logger="pivr180_device.app"):
        code = main(
            ["--shutter", "stdin", "--captures-dir", str(tmp_path)],
            open_pair=open_pair,
            stdin=io.StringIO("\n"),
        )

    assert code == EXIT_ERROR
    assert open_pair.closed
    [failure] = caplog.records
    assert "stopped on error" in failure.getMessage()
    assert failure.exc_info is not None
    assert "did not synchronise" in str(failure.exc_info[1])


class InterruptingStdin(io.StringIO):
    def __iter__(self) -> Iterator[str]:
        yield "\n"
        raise KeyboardInterrupt


def test_main_releases_cameras_on_ctrl_c(
    pair: CameraPair, left: AutoCamera, right: AutoCamera, tmp_path: Path
):
    open_pair = OpenPairRecorder(pair)
    root = tmp_path / "captures"

    code = main(
        ["--shutter", "stdin", "--captures-dir", str(root)],
        open_pair=open_pair,
        stdin=InterruptingStdin(),
    )

    assert code == EXIT_INTERRUPTED
    assert len(list(root.iterdir())) == 1
    assert open_pair.closed
    assert not left.started
    assert not right.started
    assert preview_threads() == []


class ShutdownRecorder:
    def __init__(self, *observed: Callable[[], object]) -> None:
        self._observed = observed
        self.calls: list[tuple[object, ...]] = []
        self.error: Exception | None = None

    def __call__(self) -> None:
        self.calls.append(tuple(observe() for observe in self._observed))
        if self.error is not None:
            raise self.error


def test_main_does_not_power_off_when_the_cameras_fail_to_start(
    pair: CameraPair, left: AutoCamera, tmp_path: Path
):
    shutdown = ShutdownRecorder()
    left.metadata_error = TimeoutError("cameras did not synchronise")

    code = main(
        ["--captures-dir", str(tmp_path / "captures")],
        open_pair=OpenPairRecorder(pair),
        shutdown=shutdown,
    )

    assert code == EXIT_ERROR
    assert shutdown.calls == []


def test_main_with_stdin_shutter_does_not_power_off_on_quit(
    pair: CameraPair, tmp_path: Path
):
    shutdown = ShutdownRecorder()

    code = main(
        ["--shutter", "stdin", "--captures-dir", str(tmp_path / "captures")],
        open_pair=OpenPairRecorder(pair),
        stdin=io.StringIO("\nq\n"),
        shutdown=shutdown,
    )

    assert code == EXIT_OK
    assert shutdown.calls == []


def test_capture_command_is_installed_as_a_console_script():
    [script] = entry_points(group="console_scripts", name="pivr180-capture")

    assert script.value == "pivr180_device.app:main"


def saved(root: Path) -> list[Path]:
    return sorted(root.iterdir()) if root.exists() else []


class WaitingStdin(io.StringIO):
    def __init__(self, on_wait: Callable[[], None]) -> None:
        super().__init__()
        self._on_wait = on_wait
        self.release = threading.Event()

    def __iter__(self) -> Iterator[str]:
        yield "\n"
        self._on_wait()
        # Not waiting forever: without a way out, a broken request would hang the
        # test instead of failing it.
        self.release.wait(timeout=5.0)


class Phone:
    def __init__(self) -> None:
        self.port = GatedAccessoryPort()
        # Not connected at the first scan: a phone already in accessory mode then
        # is reset before it is opened.
        self.bus = FakeUsbBus([], [fake_accessory((1, 3), self.port)])
        self.answers: list[str | None] = []
        self.shutdown_requested = threading.Event()
        self.requests: list[ShutdownRequest] = []
        self._ids = itertools.count(HELLO["id"] + 1)
        self._greeted = False

    def greet(self) -> None:
        if not self._greeted:
            self.port.feed(encode_frame(json_frame(HELLO)))
            self._greeted = True

    def ask(self, request: dict[str, Any]) -> None:
        self.greet()
        request_id = next(self._ids)
        self.port.feed(encode_frame(json_frame({**request, "id": request_id})))
        answers: list[str] = []

        def answered(written: list[bytes]) -> bool:
            answers[:] = [
                kind
                for kind, answer_id in aoa_answers(written)
                if answer_id == request_id
            ]
            return bool(answers)

        self.port.wait_until(answered)
        self.answers.append(answers[0] if answers else None)

    def shutdown(self) -> None:
        self.ask({"type": "shutdown"})
        # Not done on the ok alone: the session asks main to shut down only once
        # the ok is sent, and the callers rely on the request having been made.
        self.shutdown_requested.wait(timeout=5.0)

    def shoot(self) -> None:
        self.greet()
        # Not sooner: previews come only once the cameras are ready to shoot.
        self.port.wait_until(lambda written: ("PREVIEW", None) in aoa_answers(written))
        self.ask({"type": "shutter"})

    def hang_up(self) -> None:
        for request in self.requests:
            request.request()


@pytest.fixture
def phone(monkeypatch: pytest.MonkeyPatch) -> Phone:
    phone = Phone()
    init = ShutdownRequest.__init__
    request = ShutdownRequest.request

    def recording_init(self: ShutdownRequest) -> None:
        init(self)
        phone.requests.append(self)

    def recording_request(self: ShutdownRequest) -> None:
        request(self)
        phone.shutdown_requested.set()

    monkeypatch.setattr(ShutdownRequest, "__init__", recording_init)
    monkeypatch.setattr(ShutdownRequest, "request", recording_request)
    return phone


def main_with_phone(
    phone: Phone, talk: Callable[[], None], argv: list[str], **kwargs: Any
) -> int:
    def talking() -> None:
        try:
            talk()
        finally:
            # Not left to the talk alone: with the app's shutter only a shutdown
            # request ends main, so a broken one would hang the test.
            phone.hang_up()

    thread = threading.Thread(target=talking)
    thread.start()
    try:
        return main(argv, open_usb_bus=lambda: phone.bus, **kwargs)
    finally:
        thread.join()


def test_main_shoots_and_powers_off_on_the_phone_s_requests_after_releasing_cameras(
    pair: CameraPair,
    left: AutoCamera,
    right: AutoCamera,
    tmp_path: Path,
    phone: Phone,
):
    open_pair = OpenPairRecorder(pair)
    root = tmp_path / "captures"
    shutdown = ShutdownRecorder(
        lambda: open_pair.closed,
        lambda: left.started or right.started,
        lambda: preview_threads(),
        lambda: aoa_link_threads(),
        lambda: len(saved(root)),
    )

    def talk() -> None:
        phone.shoot()
        assert wait_for(lambda: len(saved(root)) == 1)
        phone.shutdown()

    code = main_with_phone(
        phone,
        talk,
        ["--captures-dir", str(root)],
        open_pair=open_pair,
        shutdown=shutdown,
    )

    assert code == EXIT_OK
    assert phone.answers == ["ok", "ok"]
    assert shutdown.calls == [(True, False, [], [], 1)]


class UnreadStdin(io.StringIO):
    def __init__(self) -> None:
        super().__init__()
        self.read = False

    def __iter__(self) -> Iterator[str]:
        self.read = True
        return super().__iter__()


def test_main_keeps_waiting_for_the_phone_without_reading_stdin(
    pair: CameraPair, tmp_path: Path, phone: Phone
):
    root = tmp_path / "captures"
    stdin = UnreadStdin()
    shutdown = ShutdownRecorder(lambda: len(saved(root)))

    def talk() -> None:
        phone.shoot()
        assert wait_for(lambda: len(saved(root)) == 1)
        phone.shutdown()

    code = main_with_phone(
        phone,
        talk,
        ["--captures-dir", str(root)],
        open_pair=OpenPairRecorder(pair),
        stdin=stdin,
        shutdown=shutdown,
    )

    assert code == EXIT_OK
    assert phone.answers == ["ok", "ok"]
    assert shutdown.calls == [(1,)]
    assert not stdin.read


def test_main_saves_the_capture_under_way_then_powers_off_on_a_phone_request(
    pair: CameraPair, left: AutoCamera, tmp_path: Path, phone: Phone
):
    open_pair = OpenPairRecorder(pair)
    root = tmp_path / "captures"
    capturing = threading.Event()
    capture_frame = left.capture_frame

    def capture_frame_waiting_for_shutdown() -> FakeFrame:
        if not capturing.is_set():
            capturing.set()
            assert phone.shutdown_requested.wait(timeout=5.0)
        return capture_frame()

    left.capture_frame = capture_frame_waiting_for_shutdown
    shutdown = ShutdownRecorder(lambda: open_pair.closed, lambda: len(saved(root)))

    def talk() -> None:
        phone.shoot()
        assert capturing.wait(timeout=5.0)
        phone.shutdown()

    code = main_with_phone(
        phone,
        talk,
        ["--captures-dir", str(root)],
        open_pair=open_pair,
        shutdown=shutdown,
    )

    assert code == EXIT_OK
    assert phone.answers == ["ok", "ok"]
    assert shutdown.calls == [(True, 1)]


def test_main_reports_a_failed_power_off(
    pair: CameraPair, tmp_path: Path, phone: Phone, caplog: pytest.LogCaptureFixture
):
    shutdown = ShutdownRecorder()
    shutdown.error = RuntimeError("Interactive authentication required.")

    with caplog.at_level(logging.ERROR, logger="pivr180_device.app"):
        code = main_with_phone(
            phone,
            phone.shutdown,
            ["--captures-dir", str(tmp_path / "captures")],
            open_pair=OpenPairRecorder(pair),
            shutdown=shutdown,
        )

    assert code == EXIT_ERROR
    assert len(shutdown.calls) == 1
    [failure] = caplog.records
    assert "failed to power off" in failure.getMessage()
    assert failure.exc_info is not None


def test_main_still_powers_off_when_releasing_the_cameras_fails(
    pair: CameraPair, tmp_path: Path, phone: Phone, caplog: pytest.LogCaptureFixture
):
    class FailingClosePair(OpenPairRecorder):
        @contextmanager
        def __call__(self, left_index: int, right_index: int) -> Iterator[CameraPair]:
            yield self.pair
            raise RuntimeError("camera close failed")

    shutdown = ShutdownRecorder()

    with caplog.at_level(logging.ERROR, logger="pivr180_device.app"):
        code = main_with_phone(
            phone,
            phone.shutdown,
            ["--captures-dir", str(tmp_path / "captures")],
            open_pair=FailingClosePair(pair),
            shutdown=shutdown,
        )

    assert code == EXIT_ERROR
    assert shutdown.calls == [()]
    assert any("stopped on error" in r.getMessage() for r in caplog.records)


def test_main_with_stdin_shutter_powers_off_on_a_phone_request_while_stdin_waits(
    pair: CameraPair, tmp_path: Path, phone: Phone
):
    open_pair = OpenPairRecorder(pair)
    root = tmp_path / "captures"
    stdin = WaitingStdin(phone.shutdown)
    shutdown = ShutdownRecorder(lambda: open_pair.closed, lambda: len(saved(root)))

    try:
        code = main(
            ["--shutter", "stdin", "--captures-dir", str(root)],
            open_pair=open_pair,
            stdin=stdin,
            shutdown=shutdown,
            open_usb_bus=lambda: phone.bus,
        )
    finally:
        stdin.release.set()

    assert code == EXIT_OK
    assert phone.answers == ["ok"]
    assert shutdown.calls == [(True, 1)]


def test_main_powers_off_on_a_phone_request_even_when_the_capture_fails(
    pair: CameraPair,
    left: AutoCamera,
    right: AutoCamera,
    tmp_path: Path,
    phone: Phone,
):
    capture_frame = left.capture_frame

    def capture_frame_then_reject_resume() -> FakeFrame:
        phone.shutdown()
        right.rejected_controls = Controls(AeEnable=False, AwbEnable=False)
        return capture_frame()

    left.capture_frame = capture_frame_then_reject_resume
    open_pair = OpenPairRecorder(pair)
    stdin = WaitingStdin(lambda: None)
    shutdown = ShutdownRecorder(lambda: open_pair.closed)

    try:
        code = main(
            ["--shutter", "stdin", "--captures-dir", str(tmp_path / "captures")],
            open_pair=open_pair,
            stdin=stdin,
            shutdown=shutdown,
            open_usb_bus=lambda: phone.bus,
        )
    finally:
        stdin.release.set()

    assert code == EXIT_ERROR
    assert shutdown.calls == [(True,)]


def aoa_link_threads() -> list[threading.Thread]:
    return [
        thread
        for thread in threading.enumerate()
        if thread.name == "aoa-link" and thread.is_alive()
    ]


HELLO = {"type": "hello", "id": 1, "protocol_version": 4, "app_version": "0.1.0"}


def aoa_answers(written: list[bytes]) -> list[tuple[str, Any]]:
    answers: list[tuple[str, Any]] = []
    for frame in FrameDecoder().feed(b"".join(written)):
        if frame.kind == FrameKind.JSON:
            message = json.loads(frame.payload)
            answers.append((message["type"], message.get("id")))
        else:
            answers.append((frame.kind.name, None))
    return answers


def test_main_talks_to_the_phone_over_aoa_while_shooting_and_stops_on_exit(
    pair: CameraPair, tmp_path: Path, caplog
):
    port = FakeAccessoryPort([encode_frame(json_frame(HELLO))])
    bus = FakeUsbBus([], [fake_accessory((1, 3), port)])

    class EnterOnceTheAppIsWelcomed:
        def __iter__(self) -> Iterator[str]:
            assert wait_for(lambda: ("status", None) in aoa_answers(port.written))
            yield "\n"

    with caplog.at_level(logging.INFO):
        code = main(
            ["--shutter", "stdin", "--captures-dir", str(tmp_path / "captures")],
            open_pair=OpenPairRecorder(pair),
            stdin=EnterOnceTheAppIsWelcomed(),  # type: ignore[arg-type]
            open_usb_bus=lambda: bus,
        )

    assert code == EXIT_OK
    assert len(list((tmp_path / "captures").iterdir())) == 1
    assert aoa_answers(port.written)[:2] == [("welcome", 1), ("status", None)]
    assert "received hello (id 1)" in caplog.text
    assert port.closed
    assert aoa_link_threads() == []


CHANGED_SETTINGS = {
    "exposure_value": 1.0,
    "white_balance": "cloudy",
    "contrast": 0.5,
    "exposure_mode": "auto",
    "exposure_time_us": 8_000,
    "analogue_gain": 1.0,
}
CHANGED_CONTROLS = {"ExposureValue": 1.0, "AwbMode": 6, "Contrast": 0.5}


class SettingsChangingStdin(io.StringIO):
    def __init__(self, phone: Phone) -> None:
        super().__init__()
        self._phone = phone

    def __iter__(self) -> Iterator[str]:
        self._phone.ask({"type": "set_settings", "settings": CHANGED_SETTINGS})
        yield "\n"
        yield "q\n"


def test_main_changes_the_settings_of_both_cameras_on_a_phone_request(
    pair: CameraPair, left: AutoCamera, right: AutoCamera, tmp_path: Path, phone: Phone
):
    code = main(
        ["--shutter", "stdin", "--captures-dir", str(tmp_path / "captures")],
        open_pair=OpenPairRecorder(pair),
        stdin=SettingsChangingStdin(phone),
        open_usb_bus=lambda: phone.bus,
    )

    assert code == EXIT_OK
    assert phone.answers == ["settings"]
    for camera in (left, right):
        assert camera.captured_with
        for captured_with in camera.captured_with:
            assert CHANGED_CONTROLS.items() <= captured_with.items()


def test_main_keeps_the_settings_changed_on_the_phone_after_a_restart(
    pair: CameraPair, tmp_path: Path, phone: Phone
):
    argv = [
        "--shutter",
        "stdin",
        "--captures-dir",
        str(tmp_path / "captures"),
        "--settings-file",
        str(tmp_path / "kept_settings.json"),
    ]
    assert (
        main(
            argv,
            open_pair=OpenPairRecorder(pair),
            stdin=SettingsChangingStdin(phone),
            open_usb_bus=lambda: phone.bus,
        )
        == EXIT_OK
    )
    bus = CameraBus()
    left, right = AutoCamera("left", bus), AutoCamera("right", bus)

    code = main(
        argv,
        open_pair=OpenPairRecorder(CameraPair(left=left, right=right)),
        stdin=io.StringIO("\nq\n"),
    )

    assert code == EXIT_OK
    for camera in (left, right):
        assert camera.captured_with
        for captured_with in camera.captured_with:
            assert CHANGED_CONTROLS.items() <= captured_with.items()


def test_main_saves_the_settings_to_the_default_file(
    pair: CameraPair, tmp_path: Path, settings_file: Path, phone: Phone
):
    code = main(
        ["--shutter", "stdin", "--captures-dir", str(tmp_path / "captures")],
        open_pair=OpenPairRecorder(pair),
        stdin=SettingsChangingStdin(phone),
        open_usb_bus=lambda: phone.bus,
    )

    assert code == EXIT_OK
    assert json.loads(settings_file.read_text(encoding="utf-8")) == CHANGED_SETTINGS


def test_main_keeps_shooting_when_usb_is_unavailable(pair: CameraPair, tmp_path: Path):
    bus = FakeUsbBus(OSError("libusb is not available"))

    code = main(
        ["--shutter", "stdin", "--captures-dir", str(tmp_path / "captures")],
        open_pair=OpenPairRecorder(pair),
        stdin=io.StringIO("\n"),
        open_usb_bus=lambda: bus,
    )

    assert code == EXIT_OK
    assert len(list((tmp_path / "captures").iterdir())) == 1
    assert aoa_link_threads() == []


def statuses(written: list[bytes]) -> list[str]:
    states: list[str] = []
    for frame in FrameDecoder().feed(b"".join(written)):
        if frame.kind == FrameKind.JSON:
            message = json.loads(frame.payload)
            if message["type"] == "status":
                states.append(message["state"])
    return states


def test_main_switches_to_video_and_back_on_phone_requests_then_shoots_a_photo(
    pair: CameraPair,
    left: AutoCamera,
    right: AutoCamera,
    tmp_path: Path,
    phone: Phone,
):
    root = tmp_path / "captures"

    def switch(mode: str) -> None:
        switched = len(statuses(phone.port.written)) + 2
        phone.ask({"type": "set_mode", "mode": mode})
        assert phone.port.wait_until(
            lambda written: (
                len(statuses(written)) >= switched and statuses(written)[-1] == "idle"
            )
        )

    def talk() -> None:
        phone.greet()
        # Not sooner: previews come only once the cameras are ready to shoot.
        assert phone.port.wait_until(
            lambda written: ("PREVIEW", None) in aoa_answers(written)
        )
        switch("video")
        switch("photo")
        phone.shoot()
        assert wait_for(lambda: len(saved(root)) == 1)
        phone.shutdown()

    code = main_with_phone(
        phone,
        talk,
        ["--captures-dir", str(root)],
        open_pair=OpenPairRecorder(pair),
        shutdown=lambda: None,
    )

    assert code == EXIT_OK
    assert phone.answers == ["mode", "mode", "ok", "ok"]
    assert statuses(phone.port.written)[1:5] == [
        "switching",
        "idle",
        "switching",
        "idle",
    ]
    for camera in (left, right):
        assert camera.started_modes == [
            CaptureMode.PHOTO,
            CaptureMode.VIDEO,
            CaptureMode.PHOTO,
        ]


@pytest.fixture
def any_free_space(monkeypatch: pytest.MonkeyPatch) -> None:
    # Not the disk's real free space: the tests must not depend on the host.
    monkeypatch.setattr("pivr180_device.recording.MIN_FREE_BYTES", 0)


def start_recording_from(phone: Phone) -> None:
    phone.greet()
    # Not sooner: previews come only once the cameras are ready to shoot.
    assert phone.port.wait_until(
        lambda written: ("PREVIEW", None) in aoa_answers(written)
    )
    switched = len(statuses(phone.port.written)) + 2
    phone.ask({"type": "set_mode", "mode": "video"})
    assert phone.port.wait_until(
        lambda written: (
            len(statuses(written)) >= switched and statuses(written)[-1] == "idle"
        )
    )
    phone.ask({"type": "shutter"})
    assert phone.port.wait_until(lambda written: "recording" in statuses(written))


def stop_reasons(root: Path) -> list[str]:
    return [
        read_meta(directory)["recording"]["stop_reason"]
        for directory in saved(root)
        if (directory / "meta.json").exists()
    ]


@pytest.mark.usefixtures("any_free_space")
def test_main_records_on_the_phone_s_shutters_in_video_mode(
    pair: CameraPair, tmp_path: Path, phone: Phone
):
    root = tmp_path / "captures"

    def talk() -> None:
        start_recording_from(phone)
        phone.ask({"type": "shutter"})
        # Not the files: idle comes only once the recording is saved, while
        # the capture directory shows up before its meta.json is written.
        assert phone.port.wait_until(lambda written: statuses(written)[-1] == "idle")
        phone.shutdown()

    code = main_with_phone(
        phone,
        talk,
        ["--captures-dir", str(root)],
        open_pair=OpenPairRecorder(pair),
        shutdown=lambda: None,
    )

    assert code == EXIT_OK
    assert phone.answers == ["mode", "ok", "ok", "ok"]
    assert stop_reasons(root) == ["user"]


@pytest.mark.usefixtures("any_free_space")
def test_main_saves_the_recording_under_way_then_powers_off_on_a_phone_request(
    pair: CameraPair,
    left: AutoCamera,
    right: AutoCamera,
    tmp_path: Path,
    phone: Phone,
):
    open_pair = OpenPairRecorder(pair)
    root = tmp_path / "captures"
    shutdown = ShutdownRecorder(
        lambda: open_pair.closed,
        lambda: left.recording or right.recording,
        lambda: stop_reasons(root),
    )

    def talk() -> None:
        start_recording_from(phone)
        phone.shutdown()

    code = main_with_phone(
        phone,
        talk,
        ["--captures-dir", str(root)],
        open_pair=open_pair,
        shutdown=shutdown,
    )

    assert code == EXIT_OK
    assert shutdown.calls == [(True, False, ["user"])]


@pytest.mark.usefixtures("any_free_space")
def test_main_stops_the_recording_when_the_phone_is_unplugged(
    pair: CameraPair, tmp_path: Path, phone: Phone
):
    root = tmp_path / "captures"

    def talk() -> None:
        start_recording_from(phone)
        phone.port.write_error = OSError(errno.ENODEV, "No such device")
        assert wait_for(lambda: stop_reasons(root) == ["disconnected"])

    code = main_with_phone(
        phone,
        talk,
        ["--captures-dir", str(root)],
        open_pair=OpenPairRecorder(pair),
        shutdown=lambda: None,
    )

    assert code == EXIT_OK
    assert stop_reasons(root) == ["disconnected"]

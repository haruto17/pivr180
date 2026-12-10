import io
import json
import os
import threading
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from pivr180_device.camera import CameraPair, CaptureMode, FrameMetadata
from pivr180_device.camera.fake import FakeCamera, FakeFrame
from pivr180_device.exposure import ExposureSync
from pivr180_device.mode import ModeControl
from pivr180_device.recording import (
    MIN_FREE_BYTES,
    NotEnoughSpaceError,
    Recorder,
    StopReason,
    TimestampLog,
)
from pivr180_device.status import StatusBoard
from pivr180_device.storage import CaptureStorage

LEFT_ID = "/base/axi/pcie@1000120000/rp1/i2c@88000/imx477@1a"
RIGHT_ID = "/base/axi/pcie@1000120000/rp1/i2c@80000/imx477@1a"
STARTED_AT = datetime(2026, 12, 6, 1, 15, 30, 123_000, tzinfo=UTC)
PLENTY = 50_000_000_000
LOCKED_CONTROLS = {
    "AeEnable": False,
    "AwbEnable": False,
    "ExposureTime": 33_000,
    "AnalogueGain": 4.0,
    "ColourGains": (1.9, 2.2),
}


def make_frame() -> FakeFrame:
    return FakeFrame(
        FrameMetadata(
            sensor_timestamp_ns=0,
            exposure_time_us=33_000,
            analogue_gain=4.0,
            colour_gains=(1.9, 2.2),
        )
    )


class Clock:
    def __init__(self) -> None:
        self.now_ns = 1_000_000_000

    def __call__(self) -> int:
        return self.now_ns


class Rig:
    def __init__(self, root: Path) -> None:
        self.left = FakeCamera(LEFT_ID)
        self.right = FakeCamera(RIGHT_ID)
        self.pair = CameraPair(left=self.left, right=self.right)
        self.pair.start(CaptureMode.VIDEO)
        self.exposure = ExposureSync(self.pair, settle_frames=0, stable_frames=1)
        self.exposure.resume_preview()
        self.storage = CaptureStorage(root)
        self.modes = ModeControl(lambda: None)
        self.board = StatusBoard(self.storage, measure_free_bytes=lambda path: PLENTY)
        self.statuses: list[dict[str, Any]] = []
        self.board.subscribe(self.statuses.append)
        self.statuses.clear()
        self.free = PLENTY
        self.stops: list[StopReason] = []
        self.stop_requested = threading.Event()
        self.clock = Clock()

    def recorder(self, tick_s: float = 60.0) -> Recorder:
        return Recorder(
            self.pair,
            self.exposure,
            self.storage,
            self.modes,
            self.request_stop,
            self.board,
            measure_free_bytes=lambda path: self.free,
            clock=lambda: STARTED_AT,
            monotonic_ns=self.clock,
            tick_s=tick_s,
        )

    def request_stop(self, reason: StopReason) -> None:
        self.stops.append(reason)
        self.stop_requested.set()

    def script(
        self,
        left: list[tuple[bytes, int]],
        right: list[tuple[bytes, int]],
    ) -> None:
        self.left.push(make_frame(), make_frame())
        self.right.push(make_frame())
        self.left.recording_frames = left
        self.right.recording_frames = right


LEFT_FRAMES = [
    (b"\xff\xd8L0\xff\xd9", 1_000_000_000),
    (b"\xff\xd8L1\xff\xd9", 1_033_333_333),
]
RIGHT_FRAMES = [
    (b"\xff\xd8R0\xff\xd9", 1_000_250_000),
    (b"\xff\xd8R1\xff\xd9", 1_033_583_333),
]


@pytest.fixture
def rig(tmp_path: Path) -> Rig:
    return Rig(tmp_path / "captures")


def read_meta(directory: Path) -> dict[str, Any]:
    return json.loads((directory / "meta.json").read_text(encoding="utf-8"))


def test_records_both_cameras_and_saves_files_and_meta_on_stop(
    rig: Rig, meta_validator
):
    rig.script(LEFT_FRAMES, RIGHT_FRAMES)
    recorder = rig.recorder()

    recorder.start()
    rig.clock.now_ns += 61_500_000_000
    directory = recorder.stop(StopReason.USER)

    assert directory is not None
    assert (directory / "left.mjpeg").read_bytes() == b"".join(
        jpeg for jpeg, _ in LEFT_FRAMES
    )
    assert (directory / "right.mjpeg").read_bytes() == b"".join(
        jpeg for jpeg, _ in RIGHT_FRAMES
    )
    assert (directory / "timestamps.csv").read_bytes() == (
        b"camera,frame_index,sensor_timestamp_ns\n"
        b"left,0,1000000000\n"
        b"left,1,1033333333\n"
        b"right,0,1000250000\n"
        b"right,1,1033583333\n"
    )
    meta = read_meta(directory)
    meta_validator.validate(meta)
    assert meta["kind"] == "video"
    assert meta["video"] == {
        "width": 2028,
        "height": 1520,
        "fps": 30,
        "jpeg_quality": 100,
    }
    assert meta["recording"] == {
        "started_at": "2026-12-06T01:15:30.123+00:00",
        "duration_ns": 61_500_000_000,
        "stop_reason": "user",
    }
    assert meta["cameras"]["left"]["frame_count"] == 2
    assert meta["cameras"]["right"]["frame_count"] == 2
    assert meta["sync"]["max_diff_ns"] == 250_000
    assert meta["exposure"] == {
        "exposure_time_us": 33_000,
        "analogue_gain": 4.0,
        "colour_gains": [1.9, 2.2],
    }
    assert not rig.left.recording
    assert not rig.right.recording
    assert not recorder.active


def test_locks_left_exposure_on_both_cameras_while_recording_then_resumes_preview(
    rig: Rig,
):
    rig.script(LEFT_FRAMES, RIGHT_FRAMES)
    recorder = rig.recorder()

    recorder.start()
    locked = rig.exposure.locked_settings
    recorder.stop(StopReason.USER)

    assert rig.left.recording_controls == [LOCKED_CONTROLS]
    assert rig.right.recording_controls == [LOCKED_CONTROLS]
    assert locked is not None
    assert rig.exposure.locked_settings is None
    assert rig.left.controls["AeEnable"] is True
    assert rig.right.controls["AeEnable"] is False


def test_marks_the_recording_under_way_until_it_stops(rig: Rig):
    rig.script(LEFT_FRAMES, RIGHT_FRAMES)
    recorder = rig.recorder()

    recorder.start()
    during = (recorder.active, rig.modes.is_recording, rig.storage.list_captures())
    directory = recorder.stop(StopReason.USER)

    assert during == (True, True, [])
    assert not rig.modes.is_recording
    assert rig.storage.list_captures() == [directory]


def test_passes_recording_then_the_saved_capture_then_idle_on(rig: Rig):
    rig.script(LEFT_FRAMES, RIGHT_FRAMES)
    recorder = rig.recorder()

    recorder.start()
    directory = recorder.stop(StopReason.USER)

    assert directory is not None
    last = {"id": directory.name, "sync_warning": False}
    assert [
        (m["state"], m.get("elapsed_s"), m["last_capture"]) for m in rig.statuses
    ] == [
        ("recording", 0, None),
        ("recording", 0, last),
        ("idle", None, last),
    ]


def test_passes_the_elapsed_seconds_on_every_second(tmp_path: Path):
    rig = Rig(tmp_path / "captures")
    rig.script(LEFT_FRAMES, RIGHT_FRAMES)
    recorder = rig.recorder(tick_s=0.01)
    seen = threading.Event()

    def watch(message: dict[str, Any]) -> None:
        if message.get("elapsed_s") == 2:
            seen.set()

    rig.board.subscribe(watch)
    recorder.start()
    for _ in range(3):
        rig.clock.now_ns += 10_000_000
        seen.wait(0.05)
    assert seen.wait(5.0)
    recorder.stop(StopReason.USER)

    elapsed = [m["elapsed_s"] for m in rig.statuses if m["state"] == "recording"]
    assert elapsed[:3] == [0, 1, 2]


def test_refuses_to_start_with_less_than_5_gb_free(rig: Rig):
    rig.script(LEFT_FRAMES, RIGHT_FRAMES)
    rig.free = MIN_FREE_BYTES - 1
    recorder = rig.recorder()

    with pytest.raises(NotEnoughSpaceError, match="less than 5 GB"):
        recorder.start()

    assert not recorder.active
    assert not rig.left.recording
    assert not rig.modes.is_recording
    assert rig.storage.list_captures() == []


def test_asks_to_stop_when_free_space_drops_below_5_gb(tmp_path: Path):
    rig = Rig(tmp_path / "captures")
    rig.script(LEFT_FRAMES, RIGHT_FRAMES)
    recorder = rig.recorder(tick_s=0.01)

    recorder.start()
    rig.free = MIN_FREE_BYTES - 1
    rig.clock.now_ns += 10_000_000
    assert rig.stop_requested.wait(5.0)
    directory = recorder.stop(StopReason.LOW_SPACE)

    assert rig.stops == [StopReason.LOW_SPACE]
    assert directory is not None
    assert read_meta(directory)["recording"]["stop_reason"] == "low_space"
    assert rig.statuses[-1]["state"] == "error"
    assert rig.statuses[-1]["error_message"] == (
        "recording stopped: less than 5 GB left"
    )


def test_asks_to_stop_at_once_on_a_recording_error_and_saves_it_as_error(
    rig: Rig, meta_validator
):
    rig.script(LEFT_FRAMES, RIGHT_FRAMES)
    rig.right.recording_error = OSError("disk write failed")
    recorder = rig.recorder()

    recorder.start()
    assert rig.stop_requested.wait(5.0)
    directory = recorder.stop(StopReason.ERROR)

    assert rig.stops == [StopReason.ERROR]
    assert directory is not None
    assert directory.is_dir()
    meta = read_meta(directory)
    meta_validator.validate(meta)
    assert meta["recording"]["stop_reason"] == "error"
    assert meta["cameras"]["left"]["frame_count"] == 2
    assert rig.statuses[-1]["state"] == "error"
    assert rig.statuses[-1]["error_message"] == "recording failed: disk write failed"


def test_an_error_before_the_user_stops_is_saved_as_error(rig: Rig):
    rig.script(LEFT_FRAMES, RIGHT_FRAMES)
    rig.left.recording_error = RuntimeError("encode failed")
    recorder = rig.recorder()

    recorder.start()
    directory = recorder.stop(StopReason.USER)

    assert directory is not None
    assert read_meta(directory)["recording"]["stop_reason"] == "error"


@pytest.mark.parametrize("reason", [StopReason.USER, StopReason.DISCONNECTED])
def test_a_stop_by_the_user_or_a_disconnect_ends_idle(rig: Rig, reason: StopReason):
    rig.script(LEFT_FRAMES, RIGHT_FRAMES)
    recorder = rig.recorder()

    recorder.start()
    directory = recorder.stop(reason)

    assert directory is not None
    assert read_meta(directory)["recording"]["stop_reason"] == str(reason)
    assert rig.statuses[-1]["state"] == "idle"


def test_a_camera_failing_to_start_saves_what_was_recorded_and_raises(
    rig: Rig, meta_validator
):
    rig.script(LEFT_FRAMES, RIGHT_FRAMES)
    rig.right.start_recording_error = RuntimeError("no encoder")
    recorder = rig.recorder()

    with pytest.raises(RuntimeError, match="no encoder"):
        recorder.start()

    assert not recorder.active
    assert not rig.left.recording
    assert rig.left.recordings_stopped == 1
    assert not rig.modes.is_recording
    assert rig.exposure.locked_settings is None
    [directory] = rig.storage.list_captures()
    meta = read_meta(directory)
    meta_validator.validate(meta)
    assert meta["recording"]["stop_reason"] == "error"
    assert meta["cameras"]["left"]["frame_count"] == 2
    assert meta["cameras"]["right"]["frame_count"] == 0


def test_stop_does_nothing_when_not_recording(rig: Rig):
    assert rig.recorder().stop(StopReason.USER) is None
    assert rig.statuses == []


def test_records_again_after_a_stop(rig: Rig):
    recorder = rig.recorder()
    rig.script(LEFT_FRAMES, RIGHT_FRAMES)
    recorder.start()
    first = recorder.stop(StopReason.USER)
    rig.script(LEFT_FRAMES, RIGHT_FRAMES)

    recorder.start()
    second = recorder.stop(StopReason.USER)

    assert first != second
    assert rig.storage.list_captures() == [second, first]


def test_timestamp_log_numbers_each_camera_s_frames_as_they_arrive():
    file = io.StringIO()
    log = TimestampLog(file)

    log.record("left", 10)
    log.record("right", 11)
    log.record("right", 21)
    log.record("left", 20)

    assert file.getvalue() == (
        "camera,frame_index,sensor_timestamp_ns\n"
        "left,0,10\n"
        "right,0,11\n"
        "right,1,21\n"
        "left,1,20\n"
    )
    assert log.timestamps("left") == [10, 20]
    assert log.timestamps("right") == [11, 21]


def test_timestamp_log_keeps_lines_whole_when_both_cameras_write_at_once():
    file = io.StringIO()
    log = TimestampLog(file)

    def write(camera: str) -> None:
        for timestamp in range(1_000):
            log.record(camera, timestamp)

    threads = [
        threading.Thread(target=write, args=(side,)) for side in ("left", "right")
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    lines = file.getvalue().splitlines()[1:]
    for side in ("left", "right"):
        rows = [line.split(",") for line in lines if line.startswith(f"{side},")]
        assert [int(row[1]) for row in rows] == list(range(1_000))
        assert [int(row[2]) for row in rows] == list(range(1_000))
    assert len(lines) == 2_000


def test_meta_appears_only_once_it_is_written_whole(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
):
    rig.script(LEFT_FRAMES, RIGHT_FRAMES)
    recorder = rig.recorder()
    seen_before_replace: list[bool] = []
    replace = os.replace

    def checking_replace(source: str, target: Path) -> None:
        seen_before_replace.append(Path(target).exists())
        assert json.loads(Path(source).read_text(encoding="utf-8"))["kind"] == "video"
        replace(source, target)

    monkeypatch.setattr("pivr180_device.recording.os.replace", checking_replace)
    recorder.start()
    directory = recorder.stop(StopReason.USER)

    assert directory is not None
    assert seen_before_replace == [False]
    assert sorted(path.name for path in directory.iterdir()) == [
        "left.mjpeg",
        "meta.json",
        "right.mjpeg",
        "timestamps.csv",
    ]


def test_a_failed_meta_write_leaves_no_meta_and_is_shown_as_an_error(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
):
    rig.script(LEFT_FRAMES, RIGHT_FRAMES)
    recorder = rig.recorder()

    def failing_replace(source: str, target: Path) -> None:
        raise OSError("disk full")

    monkeypatch.setattr("pivr180_device.recording.os.replace", failing_replace)
    recorder.start()
    directory = recorder.stop(StopReason.USER)

    assert directory is not None
    assert sorted(path.name for path in directory.iterdir()) == [
        "left.mjpeg",
        "right.mjpeg",
        "timestamps.csv",
    ]
    assert rig.statuses[-1]["error_message"] == "recording failed: disk full"


def test_an_interrupted_stop_still_saves_the_recording_and_resumes_the_preview(
    rig: Rig, meta_validator
):
    rig.script(LEFT_FRAMES, RIGHT_FRAMES)
    recorder = rig.recorder()
    recorder.start()

    def interrupted() -> None:
        raise KeyboardInterrupt

    rig.left.stop_recording = interrupted  # type: ignore[method-assign]

    with pytest.raises(KeyboardInterrupt):
        recorder.stop(StopReason.USER)

    assert rig.right.recordings_stopped == 1
    [directory] = rig.storage.list_captures()
    meta = read_meta(directory)
    meta_validator.validate(meta)
    assert meta["recording"]["stop_reason"] == "user"
    assert meta["cameras"]["left"]["frame_count"] == 2
    assert not recorder.active
    assert not rig.modes.is_recording
    assert rig.exposure.locked_settings is None
    assert rig.left.controls["AeEnable"] is True
    assert rig.statuses[-1]["state"] == "idle"


def test_leaving_on_ctrl_c_saves_the_recording_as_the_user_s(rig: Rig):
    rig.script(LEFT_FRAMES, RIGHT_FRAMES)

    with pytest.raises(KeyboardInterrupt), rig.recorder() as recorder:
        recorder.start()
        raise KeyboardInterrupt

    [directory] = rig.storage.list_captures()
    assert read_meta(directory)["recording"]["stop_reason"] == "user"
    assert not rig.left.recording
    assert not rig.right.recording

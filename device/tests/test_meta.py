import json
from datetime import UTC, datetime

import pytest

from pivr180_device import __version__
from pivr180_device.camera import CameraPair, FrameMetadata
from pivr180_device.camera.fake import FakeCamera, FakeFrame
from pivr180_device.exposure import ExposureSettings
from pivr180_device.meta import (
    RecordedVideo,
    VideoFormat,
    build_meta,
    build_video_meta,
    count_dropped_frames,
    sync_stats,
)
from pivr180_device.sync import SyncedPair

LEFT_ID = "/base/axi/pcie@1000120000/rp1/i2c@88000/imx477@1a"
RIGHT_ID = "/base/axi/pcie@1000120000/rp1/i2c@80000/imx477@1a"


def make_cameras() -> CameraPair:
    return CameraPair(left=FakeCamera(LEFT_ID), right=FakeCamera(RIGHT_ID))


def make_frame(
    timestamp_ns: int,
    exposure_time_us: int = 8_000,
    analogue_gain: float = 1.5,
    colour_gains: tuple[float, float] = (2.1, 1.8),
) -> FakeFrame:
    return FakeFrame(
        FrameMetadata(
            sensor_timestamp_ns=timestamp_ns,
            exposure_time_us=exposure_time_us,
            analogue_gain=analogue_gain,
            colour_gains=colour_gains,
        )
    )


def synced_pair() -> SyncedPair:
    return SyncedPair(
        left=make_frame(123_456_789_012_345),
        right=make_frame(123_456_789_262_345),
        attempts=1,
        warning=False,
    )


def warning_pair() -> SyncedPair:
    return SyncedPair(
        left=make_frame(223_456_789_012_345),
        right=make_frame(223_456_787_512_345),
        attempts=3,
        warning=True,
    )


@pytest.mark.parametrize(
    "pair", [synced_pair(), warning_pair()], ids=["synced", "warning"]
)
def test_meta_conforms_to_schema(meta_validator, pair):
    meta = build_meta(make_cameras(), pair)

    meta_validator.validate(json.loads(json.dumps(meta)))


def test_meta_records_versions():
    meta = build_meta(make_cameras(), synced_pair())

    assert meta["schema_version"] == 2
    assert meta["software_version"] == __version__


def test_meta_records_photo_kind():
    meta = build_meta(make_cameras(), synced_pair())

    assert meta["kind"] == "photo"


def test_meta_records_each_camera_and_its_saved_frame_timestamp():
    cameras = CameraPair(
        left=FakeCamera(LEFT_ID, model="imx477"),
        right=FakeCamera(RIGHT_ID, model="imx477"),
    )

    meta = build_meta(cameras, synced_pair())

    assert meta["cameras"] == {
        "left": {
            "camera_id": LEFT_ID,
            "model": "imx477",
            "sensor_timestamp_ns": 123_456_789_012_345,
        },
        "right": {
            "camera_id": RIGHT_ID,
            "model": "imx477",
            "sensor_timestamp_ns": 123_456_789_262_345,
        },
    }


def test_meta_records_synced_result():
    meta = build_meta(make_cameras(), synced_pair())

    assert meta["sync"] == {
        "timestamp_diff_ns": 250_000,
        "attempts": 1,
        "warning": False,
    }


def test_meta_records_sync_warning():
    meta = build_meta(make_cameras(), warning_pair())

    assert meta["sync"] == {
        "timestamp_diff_ns": 1_500_000,
        "attempts": 3,
        "warning": True,
    }


def test_meta_records_locked_exposure_from_saved_left_frame():
    pair = SyncedPair(
        left=make_frame(
            0, exposure_time_us=33_000, analogue_gain=4.0, colour_gains=(1.9, 2.2)
        ),
        right=make_frame(
            0, exposure_time_us=1, analogue_gain=1.0, colour_gains=(1.0, 1.0)
        ),
        attempts=1,
        warning=False,
    )

    meta = build_meta(make_cameras(), pair)

    assert meta["exposure"] == {
        "exposure_time_us": 33_000,
        "analogue_gain": 4.0,
        "colour_gains": [1.9, 2.2],
    }


VIDEO = VideoFormat(width=2028, height=1520, fps=30, jpeg_quality=100)
FRAME_NS = 33_333_333


def recorded_video(**overrides) -> RecordedVideo:
    fields = {
        "started_at": datetime(2026, 12, 6, 1, 15, 30, 123_000, tzinfo=UTC),
        "duration_ns": 61_500_000_000,
        "stop_reason": "user",
        "left_timestamps_ns": [1_000_000_000, 1_033_333_333],
        "right_timestamps_ns": [1_000_250_000, 1_033_583_333],
        "exposure": ExposureSettings(33_000, 4.0, (1.9, 2.2)),
    }
    fields.update(overrides)
    return RecordedVideo(**fields)


@pytest.mark.parametrize("reason", ["user", "low_space", "disconnected", "error"])
def test_video_meta_conforms_to_schema(meta_validator, reason):
    meta = build_video_meta(make_cameras(), VIDEO, recorded_video(stop_reason=reason))

    meta_validator.validate(json.loads(json.dumps(meta)))


def test_video_meta_with_no_frames_conforms_to_schema(meta_validator):
    meta = build_video_meta(
        make_cameras(),
        VIDEO,
        recorded_video(left_timestamps_ns=[], right_timestamps_ns=[], duration_ns=0),
    )

    meta_validator.validate(json.loads(json.dumps(meta)))


def test_video_meta_records_the_recording_and_its_cameras():
    meta = build_video_meta(make_cameras(), VIDEO, recorded_video())

    assert meta["schema_version"] == 2
    assert meta["software_version"] == __version__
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
    assert meta["cameras"] == {
        "left": {
            "camera_id": LEFT_ID,
            "model": "imx477",
            "frame_count": 2,
            "dropped_frames": 0,
        },
        "right": {
            "camera_id": RIGHT_ID,
            "model": "imx477",
            "frame_count": 2,
            "dropped_frames": 0,
        },
    }
    assert meta["sync"] == {
        "max_diff_ns": 250_000,
        "mean_diff_ns": 250_000,
        "frames_over_1ms": 0,
    }
    assert meta["exposure"] == {
        "exposure_time_us": 33_000,
        "analogue_gain": 4.0,
        "colour_gains": [1.9, 2.2],
    }


@pytest.mark.parametrize(
    ("gaps", "dropped"),
    [
        ([], 0),
        ([FRAME_NS] * 5, 0),
        ([FRAME_NS * 3 // 2], 0),
        ([FRAME_NS * 3 // 2 + 1_000], 1),
        ([FRAME_NS, FRAME_NS * 2, FRAME_NS, FRAME_NS * 4], 2),
    ],
)
def test_dropped_frames_count_gaps_over_one_and_a_half_frame_periods(gaps, dropped):
    timestamps = [1_000_000_000]
    for gap in gaps:
        timestamps.append(timestamps[-1] + gap)

    assert count_dropped_frames(timestamps, 30) == dropped


def test_sync_stats_pair_each_left_frame_with_the_nearest_right_frame():
    left = [1_000_000_000, 1_033_333_333, 1_066_666_666, 1_100_000_000]
    right = [1_099_000_000, 1_000_500_000, 1_034_833_333, 1_066_666_666]

    assert sync_stats(left, right) == {
        "max_diff_ns": 1_500_000,
        "mean_diff_ns": 750_000,
        "frames_over_1ms": 1,
    }


def test_sync_stats_use_a_right_frame_for_several_left_frames_when_right_dropped():
    left = [1_000_000_000, 1_033_333_333, 1_066_666_666]
    right = [1_000_000_000]

    assert sync_stats(left, right)["max_diff_ns"] == 66_666_666


@pytest.mark.parametrize(("left", "right"), [([], [1]), ([1], []), ([], [])])
def test_sync_stats_are_zero_when_either_camera_recorded_nothing(left, right):
    assert sync_stats(left, right) == {
        "max_diff_ns": 0,
        "mean_diff_ns": 0,
        "frames_over_1ms": 0,
    }

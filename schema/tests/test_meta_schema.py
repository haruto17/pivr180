import copy
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from conftest import EXAMPLES_DIR, example_paths, load_json
from jsonschema import Draft202012Validator

META_EXAMPLES = example_paths("meta")
PHOTO_EXAMPLES = [p for p in META_EXAMPLES if load_json(p)["kind"] == "photo"]
VIDEO_EXAMPLES = [p for p in META_EXAMPLES if load_json(p)["kind"] == "video"]
Mutation = Callable[[dict[str, Any]], None]


def valid_meta() -> dict[str, Any]:
    return load_json(EXAMPLES_DIR / "meta" / "synced.json")


def valid_video_meta() -> dict[str, Any]:
    return load_json(EXAMPLES_DIR / "meta" / "video.json")


def test_schema_is_valid_draft_2020_12(meta_schema: dict[str, Any]) -> None:
    Draft202012Validator.check_schema(meta_schema)
    assert meta_schema["$schema"] == "https://json-schema.org/draft/2020-12/schema"
    assert meta_schema["$id"]


def test_meta_examples_exist_for_each_kind() -> None:
    assert PHOTO_EXAMPLES
    assert VIDEO_EXAMPLES


@pytest.mark.parametrize("path", META_EXAMPLES, ids=lambda p: p.stem)
def test_valid_examples_pass(meta_validator: Draft202012Validator, path: Path) -> None:
    meta_validator.validate(load_json(path))


@pytest.mark.parametrize("path", PHOTO_EXAMPLES, ids=lambda p: p.stem)
def test_photo_examples_diff_matches_timestamps(path: Path) -> None:
    meta = load_json(path)
    left = meta["cameras"]["left"]["sensor_timestamp_ns"]
    right = meta["cameras"]["right"]["sensor_timestamp_ns"]
    assert meta["sync"]["timestamp_diff_ns"] == abs(left - right)


@pytest.mark.parametrize(
    "mutate",
    [
        pytest.param(
            lambda m: m["sync"].update(attempts=2), id="within_tolerance_after_retry"
        ),
        pytest.param(
            lambda m: m["sync"].update(timestamp_diff_ns=1_000_000),
            id="diff_exactly_1ms",
        ),
    ],
)
def test_valid_variants_pass(
    meta_validator: Draft202012Validator, mutate: Mutation
) -> None:
    meta = valid_meta()
    mutate(meta)
    meta_validator.validate(meta)


def _delete(*keys: str) -> Mutation:
    def mutate(meta: dict[str, Any]) -> None:
        target = meta
        for key in keys[:-1]:
            target = target[key]
        del target[keys[-1]]

    return mutate


def _set(value: Any, *keys: str) -> Mutation:
    def mutate(meta: dict[str, Any]) -> None:
        target = meta
        for key in keys[:-1]:
            target = target[key]
        target[keys[-1]] = copy.deepcopy(value)

    return mutate


INVALID_CASES = [
    pytest.param(_delete("schema_version"), id="missing_schema_version"),
    pytest.param(_set(1, "schema_version"), id="schema_version_1"),
    pytest.param(_set(3, "schema_version"), id="unknown_schema_version"),
    pytest.param(_delete("kind"), id="missing_kind"),
    pytest.param(_set("video", "kind"), id="photo_fields_as_video"),
    pytest.param(_set("timelapse", "kind"), id="unknown_kind"),
    pytest.param(_set(9000, "cameras", "left", "frame_count"), id="video_camera_field"),
    pytest.param(_set(0, "sync", "max_diff_ns"), id="video_sync_field"),
    pytest.param(_set({}, "recording"), id="video_recording"),
    pytest.param(_delete("software_version"), id="missing_software_version"),
    pytest.param(_set("", "software_version"), id="empty_software_version"),
    pytest.param(_delete("cameras", "right"), id="missing_right_camera"),
    pytest.param(_delete("cameras", "left", "camera_id"), id="missing_camera_id"),
    pytest.param(_delete("cameras", "right", "model"), id="missing_model"),
    pytest.param(
        _delete("cameras", "left", "sensor_timestamp_ns"), id="missing_sensor_timestamp"
    ),
    pytest.param(
        _set(1.5, "cameras", "left", "sensor_timestamp_ns"),
        id="non_integer_sensor_timestamp",
    ),
    pytest.param(
        _set(-1, "cameras", "right", "sensor_timestamp_ns"),
        id="negative_sensor_timestamp",
    ),
    pytest.param(_set("", "cameras", "left", "camera_id"), id="empty_camera_id"),
    pytest.param(_set({}, "cameras", "center"), id="extra_camera"),
    pytest.param(_delete("sync", "timestamp_diff_ns"), id="missing_timestamp_diff"),
    pytest.param(_set(-1, "sync", "timestamp_diff_ns"), id="negative_timestamp_diff"),
    pytest.param(_delete("sync", "warning"), id="missing_warning"),
    pytest.param(_delete("sync", "attempts"), id="missing_attempts"),
    pytest.param(_set(0, "sync", "attempts"), id="zero_attempts"),
    pytest.param(_set(4, "sync", "attempts"), id="too_many_attempts"),
    pytest.param(_set(True, "sync", "warning"), id="warning_within_tolerance"),
    pytest.param(
        _set(1_000_001, "sync", "timestamp_diff_ns"), id="no_warning_beyond_tolerance"
    ),
    pytest.param(
        lambda m: m["sync"].update(
            timestamp_diff_ns=1_500_000, attempts=2, warning=True
        ),
        id="warning_before_final_attempt",
    ),
    pytest.param(_delete("exposure", "exposure_time_us"), id="missing_exposure_time"),
    pytest.param(_set(0, "exposure", "exposure_time_us"), id="zero_exposure_time"),
    pytest.param(
        _set(8000.5, "exposure", "exposure_time_us"), id="non_integer_exposure_time"
    ),
    pytest.param(_delete("exposure", "analogue_gain"), id="missing_analogue_gain"),
    pytest.param(_set(0.5, "exposure", "analogue_gain"), id="analogue_gain_below_1"),
    pytest.param(_delete("exposure", "colour_gains"), id="missing_colour_gains"),
    pytest.param(_set([2.1], "exposure", "colour_gains"), id="colour_gains_too_short"),
    pytest.param(
        _set([2.1, 1.8, 1.0], "exposure", "colour_gains"), id="colour_gains_too_long"
    ),
    pytest.param(_set([0, 1.8], "exposure", "colour_gains"), id="zero_colour_gain"),
    pytest.param(
        _set(["2.1", 1.8], "exposure", "colour_gains"), id="string_colour_gain"
    ),
    pytest.param(
        _set({"red": 2.1, "blue": 1.8}, "exposure", "colour_gains"),
        id="colour_gains_object",
    ),
    pytest.param(_set("x", "notes"), id="extra_top_level_property"),
    pytest.param(_set(1, "cameras", "left", "lens"), id="extra_camera_property"),
    pytest.param(_set(1, "sync", "threshold_ns"), id="extra_sync_property"),
    pytest.param(_set(1, "exposure", "digital_gain"), id="extra_exposure_property"),
]


@pytest.mark.parametrize("mutate", INVALID_CASES)
def test_invalid_examples_fail(
    meta_validator: Draft202012Validator, mutate: Mutation
) -> None:
    meta = valid_meta()
    mutate(meta)
    assert not meta_validator.is_valid(meta)


@pytest.mark.parametrize("path", VIDEO_EXAMPLES, ids=lambda p: p.stem)
def test_video_examples_mean_diff_does_not_exceed_max(path: Path) -> None:
    sync = load_json(path)["sync"]
    assert sync["mean_diff_ns"] <= sync["max_diff_ns"]


def _no_frames(meta: dict[str, Any]) -> None:
    for side in ["left", "right"]:
        meta["cameras"][side].update(frame_count=0, dropped_frames=0)
    meta["sync"] = {"max_diff_ns": 0, "mean_diff_ns": 0, "frames_over_1ms": 0}


@pytest.mark.parametrize(
    "mutate",
    [
        pytest.param(_set(24, "video", "fps"), id="fps_24"),
        pytest.param(_set(85, "video", "jpeg_quality"), id="lower_jpeg_quality"),
        pytest.param(
            _set("2026-12-06T01:15:30Z", "recording", "started_at"), id="utc_started_at"
        ),
        pytest.param(
            _set("2026-12-06T10:15:30+09:00", "recording", "started_at"),
            id="started_at_without_fraction",
        ),
        *[
            pytest.param(_set(reason, "recording", "stop_reason"), id=f"stop_{reason}")
            for reason in ["user", "low_space", "disconnected", "error"]
        ],
        pytest.param(_no_frames, id="no_frames"),
        pytest.param(_set(0, "recording", "duration_ns"), id="zero_duration"),
        pytest.param(_set(250000, "sync", "mean_diff_ns"), id="integer_mean_diff"),
    ],
)
def test_valid_video_variants_pass(
    meta_validator: Draft202012Validator, mutate: Mutation
) -> None:
    meta = valid_video_meta()
    mutate(meta)
    meta_validator.validate(meta)


VIDEO_INVALID_CASES = [
    pytest.param(_set(1, "schema_version"), id="schema_version_1"),
    pytest.param(_delete("kind"), id="missing_kind"),
    pytest.param(_set("photo", "kind"), id="video_fields_as_photo"),
    pytest.param(_delete("software_version"), id="missing_software_version"),
    pytest.param(_delete("video"), id="missing_video"),
    pytest.param(_delete("video", "width"), id="missing_width"),
    pytest.param(_delete("video", "height"), id="missing_height"),
    pytest.param(_delete("video", "fps"), id="missing_fps"),
    pytest.param(_delete("video", "jpeg_quality"), id="missing_jpeg_quality"),
    pytest.param(_set(0, "video", "width"), id="zero_width"),
    pytest.param(_set(0, "video", "fps"), id="zero_fps"),
    pytest.param(_set(29.97, "video", "fps"), id="non_integer_fps"),
    pytest.param(_set(0, "video", "jpeg_quality"), id="zero_jpeg_quality"),
    pytest.param(_set(101, "video", "jpeg_quality"), id="jpeg_quality_over_100"),
    pytest.param(_delete("recording"), id="missing_recording"),
    pytest.param(_delete("recording", "started_at"), id="missing_started_at"),
    pytest.param(
        _set("2026-12-06T10:15:30", "recording", "started_at"),
        id="started_at_without_offset",
    ),
    pytest.param(
        _set("2026-12-06", "recording", "started_at"), id="started_at_date_only"
    ),
    pytest.param(_set(1765000000, "recording", "started_at"), id="started_at_epoch"),
    pytest.param(_delete("recording", "duration_ns"), id="missing_duration"),
    pytest.param(_set(-1, "recording", "duration_ns"), id="negative_duration"),
    pytest.param(_set(300.5, "recording", "duration_ns"), id="non_integer_duration"),
    pytest.param(_delete("recording", "stop_reason"), id="missing_stop_reason"),
    pytest.param(_set("timeout", "recording", "stop_reason"), id="unknown_stop_reason"),
    pytest.param(_delete("cameras", "right"), id="missing_right_camera"),
    pytest.param(_delete("cameras", "left", "camera_id"), id="missing_camera_id"),
    pytest.param(_delete("cameras", "right", "model"), id="missing_model"),
    pytest.param(_delete("cameras", "left", "frame_count"), id="missing_frame_count"),
    pytest.param(_set(-1, "cameras", "left", "frame_count"), id="negative_frame_count"),
    pytest.param(
        _delete("cameras", "right", "dropped_frames"), id="missing_dropped_frames"
    ),
    pytest.param(
        _set(-1, "cameras", "right", "dropped_frames"), id="negative_dropped_frames"
    ),
    pytest.param(
        _set(1, "cameras", "left", "sensor_timestamp_ns"), id="photo_camera_field"
    ),
    pytest.param(_delete("sync", "max_diff_ns"), id="missing_max_diff"),
    pytest.param(_delete("sync", "mean_diff_ns"), id="missing_mean_diff"),
    pytest.param(_delete("sync", "frames_over_1ms"), id="missing_frames_over_1ms"),
    pytest.param(_set(-1, "sync", "max_diff_ns"), id="negative_max_diff"),
    pytest.param(_set(-0.5, "sync", "mean_diff_ns"), id="negative_mean_diff"),
    pytest.param(_set(-1, "sync", "frames_over_1ms"), id="negative_frames_over_1ms"),
    pytest.param(_set(1, "sync", "attempts"), id="photo_sync_attempts"),
    pytest.param(_set(False, "sync", "warning"), id="photo_sync_warning"),
    pytest.param(_delete("exposure"), id="missing_exposure"),
    pytest.param(_set(0, "exposure", "exposure_time_us"), id="zero_exposure_time"),
    pytest.param(_set([2.1], "exposure", "colour_gains"), id="colour_gains_too_short"),
    pytest.param(_set("x", "notes"), id="extra_top_level_property"),
    pytest.param(_set(1, "video", "bitrate"), id="extra_video_property"),
    pytest.param(_set(1, "recording", "ended_at"), id="extra_recording_property"),
    pytest.param(_set(1, "cameras", "left", "lens"), id="extra_camera_property"),
    pytest.param(_set(1, "sync", "threshold_ns"), id="extra_sync_property"),
]


@pytest.mark.parametrize("mutate", VIDEO_INVALID_CASES)
def test_invalid_video_examples_fail(
    meta_validator: Draft202012Validator, mutate: Mutation
) -> None:
    meta = valid_video_meta()
    mutate(meta)
    assert not meta_validator.is_valid(meta)

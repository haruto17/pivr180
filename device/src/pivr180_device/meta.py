from bisect import bisect_left
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from itertools import pairwise
from typing import Any

from pivr180_device import __version__
from pivr180_device.camera.base import Camera, CameraPair, Frame
from pivr180_device.exposure import ExposureSettings
from pivr180_device.sync import MAX_TIMESTAMP_DIFF_NS, SyncedPair

SCHEMA_VERSION = 2
NS_PER_S = 1_000_000_000


@dataclass(frozen=True)
class VideoFormat:
    width: int
    height: int
    fps: int
    jpeg_quality: int


@dataclass(frozen=True)
class RecordedVideo:
    started_at: datetime
    duration_ns: int
    stop_reason: str
    left_timestamps_ns: Sequence[int]
    right_timestamps_ns: Sequence[int]
    exposure: ExposureSettings


def count_dropped_frames(timestamps_ns: Sequence[int], fps: int) -> int:
    # Not compared in floats: gap > 1.5 / fps seconds, scaled to whole numbers.
    return sum(
        1
        for earlier, later in pairwise(timestamps_ns)
        if (later - earlier) * fps * 2 > 3 * NS_PER_S
    )


def sync_stats(
    left_timestamps_ns: Sequence[int], right_timestamps_ns: Sequence[int]
) -> dict[str, Any]:
    if not left_timestamps_ns or not right_timestamps_ns:
        return {"max_diff_ns": 0, "mean_diff_ns": 0, "frames_over_1ms": 0}
    right = sorted(right_timestamps_ns)
    diffs = [_nearest_diff_ns(left, right) for left in left_timestamps_ns]
    return {
        "max_diff_ns": max(diffs),
        "mean_diff_ns": sum(diffs) / len(diffs),
        "frames_over_1ms": sum(1 for diff in diffs if diff > MAX_TIMESTAMP_DIFF_NS),
    }


def build_video_meta(
    cameras: CameraPair, video: VideoFormat, recorded: RecordedVideo
) -> dict[str, Any]:
    exposure = recorded.exposure
    return {
        "schema_version": SCHEMA_VERSION,
        "software_version": __version__,
        "kind": "video",
        "video": {
            "width": video.width,
            "height": video.height,
            "fps": video.fps,
            "jpeg_quality": video.jpeg_quality,
        },
        "recording": {
            "started_at": recorded.started_at.isoformat(timespec="milliseconds"),
            "duration_ns": recorded.duration_ns,
            "stop_reason": recorded.stop_reason,
        },
        "cameras": {
            "left": _video_camera_meta(
                cameras.left, recorded.left_timestamps_ns, video.fps
            ),
            "right": _video_camera_meta(
                cameras.right, recorded.right_timestamps_ns, video.fps
            ),
        },
        "sync": sync_stats(recorded.left_timestamps_ns, recorded.right_timestamps_ns),
        "exposure": {
            "exposure_time_us": exposure.exposure_time_us,
            "analogue_gain": exposure.analogue_gain,
            "colour_gains": list(exposure.colour_gains),
        },
    }


def _video_camera_meta(
    camera: Camera, timestamps_ns: Sequence[int], fps: int
) -> dict[str, Any]:
    return {
        "camera_id": camera.camera_id,
        "model": camera.model,
        "frame_count": len(timestamps_ns),
        "dropped_frames": count_dropped_frames(timestamps_ns, fps),
    }


def _nearest_diff_ns(timestamp_ns: int, sorted_ns: Sequence[int]) -> int:
    index = bisect_left(sorted_ns, timestamp_ns)
    neighbours = sorted_ns[max(index - 1, 0) : index + 1]
    return min(abs(timestamp_ns - other) for other in neighbours)


def build_meta(cameras: CameraPair, synced: SyncedPair) -> dict[str, Any]:
    # Exposure/WB is locked identically on both cameras (ADR 0003), so the left
    # frame alone is recorded instead of reconciling two copies of the same values.
    exposure = synced.left.metadata
    return {
        "schema_version": SCHEMA_VERSION,
        "software_version": __version__,
        "kind": "photo",
        "cameras": {
            "left": _camera_meta(cameras.left, synced.left),
            "right": _camera_meta(cameras.right, synced.right),
        },
        "sync": {
            "timestamp_diff_ns": synced.timestamp_diff_ns,
            "attempts": synced.attempts,
            "warning": synced.warning,
        },
        "exposure": {
            "exposure_time_us": exposure.exposure_time_us,
            "analogue_gain": exposure.analogue_gain,
            "colour_gains": list(exposure.colour_gains),
        },
    }


def _camera_meta(camera: Camera, frame: Frame) -> dict[str, Any]:
    return {
        "camera_id": camera.camera_id,
        "model": camera.model,
        "sensor_timestamp_ns": frame.metadata.sensor_timestamp_ns,
    }

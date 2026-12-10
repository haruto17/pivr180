import json
from io import BytesIO
from pathlib import Path
from typing import Any, Literal

from PIL import Image

from pivr180_device.storage import (
    LEFT_FILENAME,
    LEFT_VIDEO_FILENAME,
    META_FILENAME,
    RIGHT_FILENAME,
    RIGHT_VIDEO_FILENAME,
    TIMESTAMPS_FILENAME,
    CaptureStorage,
)

THUMBNAIL_SIZE = (480, 480)
THUMBNAIL_QUALITY = 80
PHOTO = "photo"
VIDEO = "video"
IMAGE_FILENAMES = {
    PHOTO: {"left": LEFT_FILENAME, "right": RIGHT_FILENAME},
    VIDEO: {"left": LEFT_VIDEO_FILENAME, "right": RIGHT_VIDEO_FILENAME},
}
COMPLETE_FILENAMES = {
    PHOTO: (LEFT_FILENAME, RIGHT_FILENAME),
    VIDEO: (LEFT_VIDEO_FILENAME, RIGHT_VIDEO_FILENAME, TIMESTAMPS_FILENAME),
}
NS_PER_S = 1_000_000_000
Side = Literal["left", "right"]


def summarize_captures(storage: CaptureStorage) -> list[dict[str, Any]]:
    return [_summarize(directory) for directory in storage.list_captures()]


def capture_thumbnail(storage: CaptureStorage, capture_id: str, side: Side) -> bytes:
    directory = storage.find_capture(capture_id)
    kind = _kind(directory, _read_meta(directory / META_FILENAME))
    # Not split out of the MJPEG first: Pillow decodes the first JPEG in the
    # file and stops there.
    return _shrink(directory / IMAGE_FILENAMES[kind][side])


def _summarize(directory: Path) -> dict[str, Any]:
    meta = _read_meta(directory / META_FILENAME)
    kind = _kind(directory, meta)
    complete = meta is not None and all(
        (directory / name).is_file() for name in COMPLETE_FILENAMES[kind]
    )
    summary: dict[str, Any] = {
        "id": directory.name,
        "kind": kind,
        "complete": complete,
        "sync_warning": _sync_warning(meta),
    }
    duration_s = _duration_s(meta) if kind == VIDEO and complete else None
    if duration_s is not None:
        summary["duration_s"] = duration_s
    return summary


def _kind(directory: Path, meta: Any) -> str:
    kind = meta.get("kind") if isinstance(meta, dict) else None
    if kind in (PHOTO, VIDEO):
        return kind
    # Not photo by default: a recording cut off by a power loss has no
    # meta.json, and only its files tell that it is a video.
    has_video = any(
        (directory / name).is_file() for name in IMAGE_FILENAMES[VIDEO].values()
    )
    return VIDEO if has_video else PHOTO


def _duration_s(meta: Any) -> float | None:
    try:
        duration_ns = meta["recording"]["duration_ns"]
    except (KeyError, TypeError):
        return None
    if type(duration_ns) is not int or duration_ns < 0:
        return None
    return duration_ns / NS_PER_S


def _read_meta(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _sync_warning(meta: Any) -> bool | None:
    try:
        warning = meta["sync"]["warning"]
    except (KeyError, TypeError):
        return None
    return warning if isinstance(warning, bool) else None


def _shrink(path: Path) -> bytes:
    with Image.open(path) as image:
        # Not left to thumbnail(): its reducing gap decodes the JPEG at 1/4
        # scale, while draft() lets libjpeg decode straight at 1/8.
        image.draft("RGB", THUMBNAIL_SIZE)
        image.thumbnail(THUMBNAIL_SIZE)
        buffer = BytesIO()
        image.convert("RGB").save(buffer, format="JPEG", quality=THUMBNAIL_QUALITY)
    return buffer.getvalue()

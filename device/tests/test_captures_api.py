import json
from io import BytesIO
from pathlib import Path

import pytest
from PIL import Image

from pivr180_device.captures_api import capture_thumbnail, summarize_captures
from pivr180_device.storage import CaptureNotFoundError, CaptureStorage

STILL_SIZE = (4056, 3040)


def jpeg(size: tuple[int, int], color: str) -> bytes:
    buffer = BytesIO()
    Image.new("RGB", size, color).save(buffer, format="JPEG")
    return buffer.getvalue()


def add_capture(
    root: Path,
    name: str,
    meta: object = None,
    images: tuple[str, ...] = ("left.jpg", "right.jpg"),
) -> Path:
    directory = root / name
    directory.mkdir(parents=True)
    for image, color in zip(images, ("red", "blue"), strict=False):
        (directory / image).write_bytes(jpeg(STILL_SIZE, color))
    if meta is not None:
        (directory / "meta.json").write_text(json.dumps(meta), encoding="utf-8")
    return directory


def meta_with_warning(warning: bool) -> dict[str, object]:
    return {"sync": {"timestamp_diff_ns": 250_000, "attempts": 1, "warning": warning}}


@pytest.fixture
def root(tmp_path: Path) -> Path:
    return tmp_path / "captures"


@pytest.fixture
def storage(root: Path) -> CaptureStorage:
    return CaptureStorage(root)


def test_lists_captures_newest_first_with_their_sync_warning(
    root: Path, storage: CaptureStorage
):
    add_capture(root, "20261107-123456-000", meta_with_warning(False))
    add_capture(root, "20261108-090000-000", meta_with_warning(True))

    assert summarize_captures(storage) == [
        {
            "id": "20261108-090000-000",
            "kind": "photo",
            "complete": True,
            "sync_warning": True,
        },
        {
            "id": "20261107-123456-000",
            "kind": "photo",
            "complete": True,
            "sync_warning": False,
        },
    ]


def test_lists_nothing_before_the_first_capture(storage: CaptureStorage):
    assert summarize_captures(storage) == []


@pytest.mark.parametrize(
    ("meta", "images"),
    [
        (None, ("left.jpg", "right.jpg")),
        (meta_with_warning(False), ("left.jpg",)),
        (meta_with_warning(False), ()),
    ],
    ids=["no-meta", "no-right-image", "no-images"],
)
def test_marks_captures_left_unfinished_as_incomplete(
    root: Path, storage: CaptureStorage, meta: object, images: tuple[str, ...]
):
    add_capture(root, "20261107-123456-000", meta, images)

    [capture] = summarize_captures(storage)

    assert capture["id"] == "20261107-123456-000"
    assert capture["complete"] is False


@pytest.mark.parametrize(
    "meta_text",
    ["{", "[]", '{"sync": {}}', '{"sync": {"warning": "yes"}}'],
    ids=["truncated", "not-an-object", "no-warning", "not-a-bool"],
)
def test_sync_warning_is_unknown_when_meta_does_not_say(
    root: Path, storage: CaptureStorage, meta_text: str
):
    directory = add_capture(root, "20261107-123456-000")
    (directory / "meta.json").write_text(meta_text, encoding="utf-8")

    [capture] = summarize_captures(storage)

    assert capture["sync_warning"] is None


@pytest.mark.parametrize(("side", "color"), [("left", "red"), ("right", "blue")])
def test_thumbnail_is_a_small_jpeg_of_the_side(
    root: Path, storage: CaptureStorage, side: str, color: str
):
    add_capture(root, "20261107-123456-000", meta_with_warning(False))

    thumbnail = capture_thumbnail(storage, "20261107-123456-000", side)  # type: ignore[arg-type]

    with Image.open(BytesIO(thumbnail)) as image:
        assert image.format == "JPEG"
        assert image.size == (480, 360)
        red, _, blue = image.getpixel((240, 180))
    assert (red > blue) == (color == "red")


@pytest.mark.parametrize(
    ("capture_id", "side", "error"),
    [
        ("20261107-123456-001", "left", CaptureNotFoundError),
        ("20261107-123456-002", "right", OSError),
        ("20261107-123456-003", "left", OSError),
        ("../../etc", "left", CaptureNotFoundError),
        ("notes", "left", CaptureNotFoundError),
    ],
    ids=["missing-capture", "missing-image", "broken-image", "traversal", "bad-id"],
)
def test_thumbnail_fails_unless_the_capture_has_the_image(
    root: Path,
    storage: CaptureStorage,
    capture_id: str,
    side: str,
    error: type[Exception],
):
    add_capture(root, "20261107-123456-002", images=("left.jpg",))
    broken = add_capture(root, "20261107-123456-003", images=())
    (broken / "left.jpg").write_bytes(b"not a jpeg")
    (root / "notes").mkdir()
    (root / "notes" / "left.jpg").write_bytes(jpeg((8, 8), "red"))

    with pytest.raises(error):
        capture_thumbnail(storage, capture_id, side)  # type: ignore[arg-type]

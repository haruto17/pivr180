import json
from io import BytesIO
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator
from PIL import Image
from referencing import Registry, Resource

from pivr180_device.captures_api import capture_thumbnail, summarize_captures
from pivr180_device.storage import CaptureNotFoundError, CaptureStorage

AOA_SCHEMA_PATH = Path(__file__).resolve().parents[2] / "schema" / "aoa.schema.json"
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


@pytest.fixture(scope="module")
def captures_validator() -> Draft202012Validator:
    schema = json.loads(AOA_SCHEMA_PATH.read_text(encoding="utf-8"))
    registry = Registry().with_resource(schema["$id"], Resource.from_contents(schema))
    return Draft202012Validator(
        {"$ref": f"{schema['$id']}#/$defs/captures"}, registry=registry
    )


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


VIDEO_FILES = ("left.mjpeg", "right.mjpeg", "timestamps.csv")
VIDEO_SIZE = (2028, 1520)


def video_meta(duration_ns: object = 61_500_000_000) -> dict[str, object]:
    return {
        "kind": "video",
        "recording": {"duration_ns": duration_ns, "stop_reason": "user"},
        "sync": {"max_diff_ns": 0, "mean_diff_ns": 0, "frames_over_1ms": 0},
    }


def add_video(
    root: Path,
    name: str,
    meta: object = None,
    files: tuple[str, ...] = VIDEO_FILES,
) -> Path:
    directory = root / name
    directory.mkdir(parents=True)
    frames = {
        "left.mjpeg": jpeg(VIDEO_SIZE, "red") + jpeg(VIDEO_SIZE, "blue"),
        "right.mjpeg": jpeg(VIDEO_SIZE, "blue") + jpeg(VIDEO_SIZE, "red"),
        "timestamps.csv": b"camera,frame_index,sensor_timestamp_ns\n",
    }
    for file in files:
        (directory / file).write_bytes(frames[file])
    if meta is not None:
        (directory / "meta.json").write_text(json.dumps(meta), encoding="utf-8")
    return directory


def test_lists_a_video_with_its_kind_and_duration(root: Path, storage: CaptureStorage):
    add_capture(
        root, "20261107-123456-000", {"kind": "photo", **meta_with_warning(False)}
    )
    add_video(root, "20261108-090000-000", video_meta())

    assert summarize_captures(storage) == [
        {
            "id": "20261108-090000-000",
            "kind": "video",
            "complete": True,
            "sync_warning": None,
            "duration_s": 61.5,
        },
        {
            "id": "20261107-123456-000",
            "kind": "photo",
            "complete": True,
            "sync_warning": False,
        },
    ]


@pytest.mark.parametrize(
    "files",
    [("left.mjpeg", "right.mjpeg"), ("left.mjpeg", "timestamps.csv"), ()],
)
def test_a_video_missing_a_file_is_incomplete_and_has_no_duration(
    root: Path, storage: CaptureStorage, files: tuple[str, ...]
):
    add_video(root, "20261108-090000-000", video_meta(), files=files)

    [capture] = summarize_captures(storage)

    assert capture["kind"] == "video"
    assert capture["complete"] is False
    assert "duration_s" not in capture


def test_a_recording_cut_off_before_its_meta_is_an_incomplete_video(
    root: Path, storage: CaptureStorage
):
    add_video(root, "20261108-090000-000")

    [capture] = summarize_captures(storage)

    assert capture == {
        "id": "20261108-090000-000",
        "kind": "video",
        "complete": False,
        "sync_warning": None,
    }


@pytest.mark.parametrize("duration_ns", [None, "61.5", -1, 1.5, True])
def test_a_video_whose_duration_cannot_be_read_has_none(
    root: Path, storage: CaptureStorage, duration_ns: object
):
    add_video(root, "20261108-090000-000", video_meta(duration_ns))

    [capture] = summarize_captures(storage)

    assert capture["complete"] is True
    assert "duration_s" not in capture


def test_summaries_conform_to_the_protocol(
    root: Path, storage: CaptureStorage, captures_validator
):
    add_capture(root, "20261107-123456-000", meta_with_warning(True))
    add_video(root, "20261108-090000-000", video_meta())
    add_video(root, "20261108-090000-001")

    captures_validator.validate(
        {"type": "captures", "id": 1, "captures": summarize_captures(storage)}
    )


@pytest.mark.parametrize(("side", "color"), [("left", "red"), ("right", "blue")])
def test_video_thumbnail_is_the_first_frame_of_the_side(
    root: Path, storage: CaptureStorage, side: str, color: str
):
    add_video(root, "20261108-090000-000", video_meta())

    thumbnail = capture_thumbnail(storage, "20261108-090000-000", side)  # type: ignore[arg-type]

    with Image.open(BytesIO(thumbnail)) as image:
        assert image.size == (480, 360)
        red, _, blue = image.getpixel((240, 180))
    assert (red > blue) == (color == "red")


def test_thumbnail_of_a_recording_cut_off_before_its_meta_uses_its_video(
    root: Path, storage: CaptureStorage
):
    add_video(root, "20261108-090000-000")

    thumbnail = capture_thumbnail(storage, "20261108-090000-000", "left")

    with Image.open(BytesIO(thumbnail)) as image:
        red, _, blue = image.getpixel((240, 180))
    assert red > blue

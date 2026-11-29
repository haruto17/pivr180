import io

from PIL import Image

from pivr180_device.camera import CameraPair
from pivr180_device.camera.fake import FakeCamera
from pivr180_device.exposure import ExposureSync
from pivr180_device.preview import PreviewFrames, side_by_side_jpeg
from pivr180_device.slot import CameraSlot, LiveCameras

LEFT_COLOR = (220, 30, 30)
RIGHT_COLOR = (30, 30, 220)
EYE_SIZE = (64, 48)


class FakeClock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += seconds


def live_cameras() -> LiveCameras:
    pair = CameraPair(
        left=FakeCamera("left", preview_size=EYE_SIZE, preview_color=LEFT_COLOR),
        right=FakeCamera("right", preview_size=EYE_SIZE, preview_color=RIGHT_COLOR),
    )
    pair.start()
    return LiveCameras(pair=pair, exposure=ExposureSync(pair))


def assert_close(actual: tuple[int, ...], expected: tuple[int, ...]) -> None:
    assert all(abs(a - e) <= 16 for a, e in zip(actual, expected, strict=True))


def assert_side_by_side(jpeg: bytes) -> None:
    image = Image.open(io.BytesIO(jpeg))
    assert image.format == "JPEG"
    assert image.size == (EYE_SIZE[0] * 2, EYE_SIZE[1])
    assert_close(image.getpixel((EYE_SIZE[0] // 2, EYE_SIZE[1] // 2)), LEFT_COLOR)
    assert_close(image.getpixel((EYE_SIZE[0] * 3 // 2, EYE_SIZE[1] // 2)), RIGHT_COLOR)


def test_side_by_side_jpeg_puts_left_on_the_left_and_right_on_the_right():
    left = Image.new("RGB", EYE_SIZE, LEFT_COLOR)
    right = Image.new("RGB", EYE_SIZE, RIGHT_COLOR)

    assert_side_by_side(side_by_side_jpeg(left, right))


def test_clients_within_the_frame_interval_share_one_capture():
    slot = CameraSlot()
    clock = FakeClock()
    frames = PreviewFrames(slot, min_interval_s=0.2, clock=clock)
    cameras = live_cameras()
    left = cameras.pair.left
    assert isinstance(left, FakeCamera)

    with slot.attach(cameras):
        first = frames.latest()
        clock.sleep(0.1)
        shared = frames.latest()
        clock.sleep(0.1)
        next_frame = frames.latest()

    assert first is not None
    assert shared is first
    assert next_frame is not None and next_frame is not first
    assert left.previews == 2


def test_gives_no_frame_once_the_cameras_are_detached_even_if_one_is_fresh():
    slot = CameraSlot()
    frames = PreviewFrames(slot, min_interval_s=60.0, clock=FakeClock())
    with slot.attach(live_cameras()):
        assert frames.latest() is not None

    assert frames.latest() is None

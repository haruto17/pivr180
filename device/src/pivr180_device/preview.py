import io
import threading
import time
from collections.abc import Callable

from PIL import Image

from pivr180_device.slot import CameraSlot

MAX_FPS = 5.0
JPEG_QUALITY = 70


def side_by_side_jpeg(
    left: Image.Image, right: Image.Image, quality: int = JPEG_QUALITY
) -> bytes:
    canvas = Image.new(
        "RGB", (left.width + right.width, max(left.height, right.height))
    )
    canvas.paste(left.convert("RGB"), (0, 0))
    canvas.paste(right.convert("RGB"), (left.width, 0))
    buffer = io.BytesIO()
    canvas.save(buffer, format="JPEG", quality=quality)
    return buffer.getvalue()


class PreviewFrames:
    def __init__(
        self,
        slot: CameraSlot,
        min_interval_s: float = 1 / MAX_FPS,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._slot = slot
        self._min_interval_s = min_interval_s
        self._clock = clock
        self._lock = threading.Lock()
        self._jpeg: bytes | None = None
        self._taken_at = 0.0

    def latest(self) -> bytes | None:
        with self._lock, self._slot.borrow() as cameras:
            if cameras is None:
                self._jpeg = None
                return None
            now = self._clock()
            # Not captured per client: each phone would cost another capture
            # and JPEG encoding on the Pi, which shares the CPU with shooting.
            if self._jpeg is not None and now - self._taken_at < self._min_interval_s:
                return self._jpeg
            left = cameras.pair.left.capture_preview()
            right = cameras.pair.right.capture_preview()
            self._jpeg = side_by_side_jpeg(left, right)
            self._taken_at = now
            return self._jpeg

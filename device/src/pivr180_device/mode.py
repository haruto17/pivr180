import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass

from pivr180_device.camera.base import CaptureMode
from pivr180_device.status import StatusBoard


class RecordingInProgressError(RuntimeError):
    pass


@dataclass(frozen=True)
class ModeSwitch:
    pass


MODE_SWITCH = ModeSwitch()


class ModeControl:
    def __init__(
        self,
        request_switch: Callable[[], None],
        board: StatusBoard | None = None,
    ) -> None:
        self._request_switch = request_switch
        self._board = board
        self._lock = threading.Lock()
        self._mode = CaptureMode.PHOTO
        self._switching = False
        self._recording = False

    @property
    def mode(self) -> CaptureMode:
        with self._lock:
            return self._mode

    @property
    def switching(self) -> bool:
        with self._lock:
            return self._switching

    @property
    def is_recording(self) -> bool:
        with self._lock:
            return self._recording

    def request(self, mode: CaptureMode) -> None:
        with self._lock:
            if self._recording:
                raise RecordingInProgressError("cannot switch modes while recording")
            if mode == self._mode:
                return
            self._mode = mode
            self._show_switching(True)
        self._request_switch()

    def switched(self, mode: CaptureMode) -> None:
        with self._lock:
            # Not ended when another mode was requested meanwhile: its switch is
            # still queued behind this one.
            if mode != self._mode or not self._switching:
                return
            self._show_switching(False)

    @contextmanager
    def recording(self) -> Iterator[None]:
        with self._lock:
            self._recording = True
        try:
            yield
        finally:
            with self._lock:
                self._recording = False

    def _show_switching(self, active: bool) -> None:
        self._switching = active
        if self._board is not None:
            self._board.switching(active)

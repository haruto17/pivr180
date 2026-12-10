import json
import logging
import os
import tempfile
import threading
import time
from collections.abc import Callable
from contextlib import ExitStack
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from functools import partial
from pathlib import Path
from types import TracebackType
from typing import Self, TextIO

from pivr180_device.camera.base import Camera, CameraPair
from pivr180_device.camera.picamera2 import VIDEO_FRAME_RATE, VIDEO_SIZE
from pivr180_device.exposure import ExposureSettings, ExposureSync
from pivr180_device.meta import RecordedVideo, VideoFormat, build_video_meta
from pivr180_device.mode import ModeControl
from pivr180_device.status import Status, StatusBoard, free_bytes
from pivr180_device.storage import (
    JPEG_QUALITY,
    LEFT_VIDEO_FILENAME,
    META_FILENAME,
    RIGHT_VIDEO_FILENAME,
    TIMESTAMPS_FILENAME,
    CaptureStorage,
)

logger = logging.getLogger(__name__)

MIN_FREE_BYTES = 5_000_000_000
TICK_S = 1.0
TIMESTAMPS_HEADER = "camera,frame_index,sensor_timestamp_ns\n"
VIDEO_FORMAT = VideoFormat(
    width=VIDEO_SIZE[0],
    height=VIDEO_SIZE[1],
    fps=round(VIDEO_FRAME_RATE),
    jpeg_quality=JPEG_QUALITY,
)
LEFT = "left"
RIGHT = "right"


class StopReason(StrEnum):
    USER = "user"
    LOW_SPACE = "low_space"
    DISCONNECTED = "disconnected"
    ERROR = "error"


@dataclass(frozen=True)
class RecordingStop:
    reason: StopReason


class NotEnoughSpaceError(RuntimeError):
    pass


def _utc_now() -> datetime:
    return datetime.now(UTC)


class TimestampLog:
    def __init__(self, file: TextIO) -> None:
        self._file = file
        self._lock = threading.Lock()
        self._timestamps: dict[str, list[int]] = {LEFT: [], RIGHT: []}
        file.write(TIMESTAMPS_HEADER)
        file.flush()

    def record(self, camera: str, timestamp_ns: int) -> None:
        with self._lock:
            timestamps = self._timestamps[camera]
            # Not kept back until the recording stops: lines already flushed
            # survive the Pi losing power.
            self._file.write(f"{camera},{len(timestamps)},{timestamp_ns}\n")
            self._file.flush()
            timestamps.append(timestamp_ns)

    def timestamps(self, camera: str) -> list[int]:
        with self._lock:
            return list(self._timestamps[camera])


@dataclass
class _Active:
    directory: Path
    exposure: ExposureSettings
    started_at: datetime
    started_ns: int
    held: ExitStack
    files: ExitStack = field(default_factory=ExitStack)
    log: TimestampLog | None = None
    recording: list[Camera] = field(default_factory=list)
    lock: threading.Lock = field(default_factory=threading.Lock)
    error: BaseException | None = None
    wake: threading.Event = field(default_factory=threading.Event)
    stopping: threading.Event = field(default_factory=threading.Event)
    watch: threading.Thread | None = None


class Recorder:
    def __init__(
        self,
        pair: CameraPair,
        exposure: ExposureSync,
        storage: CaptureStorage,
        modes: ModeControl,
        request_stop: Callable[[StopReason], None],
        board: StatusBoard | None = None,
        *,
        measure_free_bytes: Callable[[Path], int] = free_bytes,
        clock: Callable[[], datetime] = _utc_now,
        monotonic_ns: Callable[[], int] = time.monotonic_ns,
        tick_s: float = TICK_S,
    ) -> None:
        self._pair = pair
        self._exposure = exposure
        self._storage = storage
        self._modes = modes
        self._request_stop = request_stop
        self._board = board
        self._measure_free_bytes = measure_free_bytes
        self._clock = clock
        self._monotonic_ns = monotonic_ns
        self._tick_ns = round(tick_s * 1_000_000_000)
        self._active: _Active | None = None

    @property
    def active(self) -> bool:
        return self._active is not None

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        # Not error on every exception: Ctrl+C is the user stopping the program.
        failed = exc_type is not None and issubclass(exc_type, Exception)
        self.stop(StopReason.ERROR if failed else StopReason.USER)

    def start(self) -> None:
        if self._active is not None:
            raise RuntimeError("a recording is already under way")
        free = self._measure_free_bytes(self._storage.root)
        if free < MIN_FREE_BYTES:
            raise NotEnoughSpaceError(
                f"less than 5 GB left to record ({free} bytes free)"
            )
        with ExitStack() as held:
            held.enter_context(self._modes.recording())
            settings = held.enter_context(self._exposure.locked())
            directory = held.enter_context(self._storage.new_recording())
            active = _Active(
                directory=directory,
                exposure=settings,
                started_at=self._clock(),
                started_ns=self._monotonic_ns(),
                held=held.pop_all(),
            )
        self._active = active
        try:
            self._begin(active)
        except Exception:
            logger.exception("failed to start recording %s", directory)
            # Not left half started: what was opened is saved like any recording
            # that failed, and the cameras go back to the preview.
            self.stop(StopReason.ERROR)
            raise
        logger.info("recording %s", directory)
        if self._board is not None:
            self._board.recording(0)
        active.watch = threading.Thread(
            target=self._watch, args=(active,), name="recording-watch", daemon=True
        )
        active.watch.start()

    def stop(self, reason: StopReason) -> Path | None:
        active = self._active
        if active is None:
            return None
        duration_ns = self._monotonic_ns() - active.started_ns
        failures: list[BaseException] = []
        outcome = [reason]

        def attempt(step: Callable[[], object], message: str, *args: object) -> None:
            try:
                step()
            except Exception as error:
                logger.exception(message, *args)
                failures.append(error)

        def save() -> None:
            with active.lock:
                if active.error is not None:
                    failures.insert(0, active.error)
            if failures:
                outcome[0] = StopReason.ERROR
            attempt(
                lambda: self._save(active, duration_ns, outcome[0]),
                "failed to save the meta of %s",
                active.directory,
            )

        # Not one step after another: each step must run even when an earlier
        # one is interrupted (Ctrl+C), so that the files are closed, meta.json
        # is written and the cameras go back to the preview before it goes on.
        with ExitStack() as steps:
            steps.callback(self._forget, active)
            steps.callback(lambda: self._report(active.directory, outcome[0], failures))
            steps.callback(active.held.close)
            steps.callback(save)
            steps.callback(
                attempt,
                active.files.close,
                "failed to close the files of %s",
                active.directory,
            )
            for camera in reversed(active.recording):
                steps.callback(
                    attempt,
                    camera.stop_recording,
                    "camera %s failed to stop recording",
                    camera.camera_id,
                )
            steps.callback(self._stop_watch, active)
        return active.directory

    def _stop_watch(self, active: _Active) -> None:
        active.stopping.set()
        active.wake.set()
        if active.watch is not None:
            active.watch.join()

    def _save(self, active: _Active, duration_ns: int, reason: StopReason) -> None:
        log = active.log
        recorded = RecordedVideo(
            started_at=active.started_at,
            duration_ns=duration_ns,
            stop_reason=str(reason),
            left_timestamps_ns=[] if log is None else log.timestamps(LEFT),
            right_timestamps_ns=[] if log is None else log.timestamps(RIGHT),
            exposure=active.exposure,
        )
        _write_meta(
            active.directory, build_video_meta(self._pair, VIDEO_FORMAT, recorded)
        )
        logger.info(
            "saved %s (%s): %d left and %d right frames",
            active.directory,
            reason,
            len(recorded.left_timestamps_ns),
            len(recorded.right_timestamps_ns),
        )

    def _forget(self, active: _Active) -> None:
        if self._active is active:
            self._active = None

    def _begin(self, active: _Active) -> None:
        directory = active.directory
        files = active.files
        left = files.enter_context((directory / LEFT_VIDEO_FILENAME).open("wb"))
        right = files.enter_context((directory / RIGHT_VIDEO_FILENAME).open("wb"))
        timestamps = files.enter_context(
            (directory / TIMESTAMPS_FILENAME).open("w", encoding="utf-8", newline="")
        )
        log = TimestampLog(timestamps)
        active.log = log
        for side, camera, output in (
            (LEFT, self._pair.left, left),
            (RIGHT, self._pair.right, right),
        ):
            camera.start_recording(
                output, partial(log.record, side), partial(self._failed, active, side)
            )
            active.recording.append(camera)

    def _failed(self, active: _Active, side: str, error: BaseException) -> None:
        logger.error("%s camera failed to record: %s", side, _describe(error))
        with active.lock:
            if active.error is None:
                active.error = error
        active.wake.set()

    def _watch(self, active: _Active) -> None:
        elapsed_s = 0
        while True:
            next_tick_ns = active.started_ns + (elapsed_s + 1) * self._tick_ns
            timeout_s = max(next_tick_ns - self._monotonic_ns(), 0) / 1_000_000_000
            active.wake.wait(timeout_s)
            if active.stopping.is_set():
                return
            with active.lock:
                failed = active.error is not None
            if failed:
                self._request_stop(StopReason.ERROR)
                return
            elapsed_s = (self._monotonic_ns() - active.started_ns) // self._tick_ns
            if self._board is not None:
                self._board.recording(elapsed_s)
            try:
                free = self._measure_free_bytes(self._storage.root)
            except OSError as error:
                logger.warning("could not measure the free space (%s)", error)
                continue
            if free < MIN_FREE_BYTES:
                logger.warning("%d bytes left; stopping the recording", free)
                self._request_stop(StopReason.LOW_SPACE)
                return

    def _report(
        self, directory: Path, reason: StopReason, failures: list[BaseException]
    ) -> None:
        if self._board is None:
            return
        # Not a sync warning: a video has no single left/right pair to warn
        # about, and its timestamp statistics are in meta.json.
        self._board.saved(directory.name, sync_warning=False)
        if failures:
            self._board.show(
                Status.ERROR, f"recording failed: {_describe(failures[0])}"
            )
        elif reason == StopReason.ERROR:
            self._board.show(Status.ERROR, "recording failed; see the Pi log")
        elif reason == StopReason.LOW_SPACE:
            self._board.show(Status.ERROR, "recording stopped: less than 5 GB left")
        else:
            self._board.show(Status.IDLE)


def _write_meta(directory: Path, meta: dict[str, object]) -> None:
    text = json.dumps(meta, indent=2, allow_nan=False) + "\n"
    # Not written in place: the app's list and rsync to the Mac may read it
    # while it is being written, and would see it empty or cut short.
    descriptor, temporary = tempfile.mkstemp(
        dir=directory, prefix=f".{META_FILENAME}.", suffix=".tmp"
    )
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as file:
            file.write(text)
            file.flush()
            os.fsync(file.fileno())
        os.replace(temporary, directory / META_FILENAME)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise


def _describe(error: BaseException) -> str:
    return str(error) or type(error).__name__

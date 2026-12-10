from collections import deque
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import BinaryIO

from PIL import Image

from pivr180_device.camera.base import CaptureMode, Controls, FrameMetadata


@dataclass
class FakeFrame:
    metadata: FrameMetadata
    image: bytes = b""
    size: tuple[int, int] = (4056, 3040)
    saves: list[tuple[Path, int]] = field(default_factory=list)

    def save(self, path: Path, quality: int) -> None:
        path.write_bytes(self.image)
        self.saves.append((path, quality))


class FakeCamera:
    def __init__(
        self,
        camera_id: str,
        model: str = "imx477",
        frames: Iterable[FakeFrame] = (),
        preview_size: tuple[int, int] = (64, 48),
        preview_color: tuple[int, int, int] = (128, 128, 128),
    ) -> None:
        self._camera_id = camera_id
        self._model = model
        self._frames: deque[FakeFrame] = deque(frames)
        self.preview_size = preview_size
        self.preview_color = preview_color
        self.previews = 0
        self.started = False
        self.started_modes: list[CaptureMode] = []
        self.controls_history: list[Controls] = []
        self.recording_frames: list[tuple[bytes, int]] = []
        self.recording_error: BaseException | None = None
        self.start_recording_error: BaseException | None = None
        self.recording = False
        self.recording_controls: list[Controls] = []
        self.recordings_stopped = 0

    @property
    def camera_id(self) -> str:
        return self._camera_id

    @property
    def model(self) -> str:
        return self._model

    @property
    def controls(self) -> Controls:
        merged: Controls = {}
        for controls in self.controls_history:
            merged.update(controls)
        return merged

    def push(self, *frames: FakeFrame) -> None:
        self._frames.extend(frames)

    def start(self, mode: CaptureMode = CaptureMode.PHOTO) -> None:
        self.started = True
        self.started_modes.append(mode)

    def stop(self) -> None:
        self.started = False

    def set_controls(self, controls: Controls) -> None:
        self.controls_history.append(Controls(**controls))

    def capture_metadata(self) -> FrameMetadata:
        return self._next_frame().metadata

    def capture_frame(self) -> FakeFrame:
        return self._next_frame()

    def capture_preview(self) -> Image.Image:
        if not self.started:
            raise RuntimeError(f"camera {self._camera_id} is not started")
        self.previews += 1
        return Image.new("RGB", self.preview_size, self.preview_color)

    def start_recording(
        self,
        output: BinaryIO,
        on_frame: Callable[[int], None],
        on_error: Callable[[BaseException], None],
    ) -> None:
        if not self.started:
            raise RuntimeError(f"camera {self._camera_id} is not started")
        if self.start_recording_error is not None:
            raise self.start_recording_error
        self.recording = True
        self.recording_controls.append(self.controls)
        for jpeg, timestamp_ns in self.recording_frames:
            output.write(jpeg)
            on_frame(timestamp_ns)
        if self.recording_error is not None:
            on_error(self.recording_error)

    def stop_recording(self) -> None:
        self.recording = False
        self.recordings_stopped += 1

    def _next_frame(self) -> FakeFrame:
        if not self.started:
            raise RuntimeError(f"camera {self._camera_id} is not started")
        if not self._frames:
            raise RuntimeError(f"camera {self._camera_id} has no scripted frames left")
        return self._frames.popleft()

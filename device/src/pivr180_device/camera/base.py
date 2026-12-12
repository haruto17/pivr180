from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import BinaryIO, Protocol, TypedDict

from PIL.Image import Image


class CaptureMode(StrEnum):
    PHOTO = "photo"
    VIDEO = "video"


@dataclass(frozen=True)
class FrameMetadata:
    sensor_timestamp_ns: int
    exposure_time_us: int
    analogue_gain: float
    colour_gains: tuple[float, float]


class Controls(TypedDict, total=False):
    ExposureTime: int
    AnalogueGain: float
    ColourGains: tuple[float, float]
    AeEnable: bool
    AwbEnable: bool
    ExposureValue: float
    AwbMode: int
    Contrast: float


class Frame(Protocol):
    @property
    def metadata(self) -> FrameMetadata: ...

    @property
    def size(self) -> tuple[int, int]: ...

    def save(self, path: Path, quality: int) -> None: ...


class Camera(Protocol):
    @property
    def camera_id(self) -> str: ...

    @property
    def model(self) -> str: ...

    def start(self, mode: CaptureMode = CaptureMode.PHOTO) -> None: ...

    def stop(self) -> None: ...

    def set_controls(self, controls: Controls) -> None: ...

    def capture_metadata(self) -> FrameMetadata: ...

    def capture_frame(self) -> Frame: ...

    def capture_preview(self) -> Image: ...

    def start_recording(
        self,
        output: BinaryIO,
        on_frame: Callable[[int], None],
        on_error: Callable[[BaseException], None],
    ) -> None: ...

    def stop_recording(self) -> None: ...


@dataclass(frozen=True)
class CameraPair:
    left: Camera
    right: Camera

    def start(self, mode: CaptureMode = CaptureMode.PHOTO) -> None:
        self.left.start(mode)
        try:
            self.right.start(mode)
        except BaseException:
            self.left.stop()
            raise

    def stop(self) -> None:
        try:
            self.left.stop()
        finally:
            self.right.stop()

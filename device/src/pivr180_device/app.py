import argparse
import logging
import sys
import threading
from collections.abc import Callable, Iterable, Iterator, Sequence
from contextlib import AbstractContextManager, ExitStack
from functools import partial
from pathlib import Path
from typing import TextIO

from pivr180_device.aoa.base import UsbBus
from pivr180_device.aoa.link import AoaLink
from pivr180_device.aoa.pyusb import PyUsbBus
from pivr180_device.aoa.session import AoaServices, AoaSession
from pivr180_device.camera.base import CameraPair, CaptureMode
from pivr180_device.camera.picamera2 import open_camera_pair
from pivr180_device.camera_settings import (
    DEFAULT_SETTINGS_FILE,
    CameraSettingsControl,
    SettingsFile,
)
from pivr180_device.exposure import ExposurePreview, ExposureSettings, ExposureSync
from pivr180_device.mode import MODE_SWITCH, ModeControl, ModeSwitch
from pivr180_device.power import power_off
from pivr180_device.preview import PreviewFrames
from pivr180_device.recording import (
    NotEnoughSpaceError,
    Recorder,
    RecordingStop,
    StopReason,
)
from pivr180_device.shutdown import ShutdownRequest
from pivr180_device.slot import CameraSlot, LiveCameras
from pivr180_device.status import Status, StatusBoard, free_bytes
from pivr180_device.storage import DEFAULT_CAPTURE_ROOT, CaptureStorage
from pivr180_device.sync import SyncedPair, capture_synced_pair

logger = logging.getLogger(__name__)

QUIT_COMMANDS = frozenset({"q", "quit"})
EXIT_OK = 0
EXIT_ERROR = 1
EXIT_INTERRUPTED = 130
SHUTTER_APP = "app"
SHUTTER_STDIN = "stdin"
APP_SHUTTER = "app"

OpenPair = Callable[[int, int], AbstractContextManager[CameraPair]]


def app_triggers() -> Iterator[None]:
    # Not ending: the end of the triggers stops the program, and only the app's
    # shutdown request may do that.
    threading.Event().wait()
    yield


def stdin_triggers(stream: TextIO) -> Iterator[None]:
    for line in stream:
        if line.strip().lower() in QUIT_COMMANDS:
            return
        yield


def shoot(
    pair: CameraPair, exposure: ExposureSync, storage: CaptureStorage
) -> tuple[Path, SyncedPair]:
    def capture(settings: ExposureSettings) -> tuple[Path, SyncedPair]:
        synced = capture_synced_pair(pair)
        return storage.save_capture(pair, synced), synced

    return exposure.shoot(capture)


def run(
    pair: CameraPair,
    storage: CaptureStorage,
    triggers: Iterable[object],
    slot: CameraSlot | None = None,
    board: StatusBoard | None = None,
    settings: CameraSettingsControl | None = None,
    modes: ModeControl | None = None,
    stop_recording: Callable[[StopReason], None] | None = None,
    *,
    measure_free_bytes: Callable[[Path], int] = free_bytes,
) -> None:
    if slot is None:
        slot = CameraSlot()
    if modes is None:
        modes = ModeControl(lambda: None)
    if stop_recording is None:
        stop_recording = _ignore_stop
    pending = iter(triggers)

    def report(status: Status, error_message: str | None = None) -> None:
        if board is not None:
            board.show(status, error_message)

    def run_in(mode: CaptureMode) -> CaptureMode | None:
        def preview_failed() -> None:
            report(Status.ERROR, f"camera preview stopped: {_describe(preview.error)}")

        pair.start(mode)
        try:
            # Not left to the first preview frame or shot: waiting for SyncReady
            # on both cameras here makes a sync timeout fail at startup, and
            # "ready" is logged only once a shot no longer has to wait for it.
            pair.left.capture_metadata()
            pair.right.capture_metadata()
            exposure = ExposureSync(pair)
            preview = ExposurePreview(exposure, on_error=preview_failed)
            recorder = Recorder(
                pair,
                exposure,
                storage,
                modes,
                stop_recording,
                board,
                measure_free_bytes=measure_free_bytes,
            )
            # Not stopped after the cameras are taken back or the preview ends:
            # a recording under way is saved first, whatever ends the loop.
            with (
                preview,
                slot.attach(LiveCameras(pair=pair, exposure=exposure)),
                recorder,
            ):
                if settings is not None:
                    settings.restore()
                logger.info("ready to shoot")
                report(Status.IDLE)
                modes.switched(mode)
                # Not trusting idle alone: the preview may have died before it
                # was shown, and its error is recorded before on_error shows it.
                if preview.error is not None:
                    preview_failed()
                for trigger in pending:
                    if isinstance(trigger, ModeSwitch):
                        requested = modes.mode
                        if requested != mode:
                            logger.info("switching to %s mode", requested)
                            return requested
                        modes.switched(mode)
                        continue
                    if isinstance(trigger, RecordingStop):
                        recorder.stop(trigger.reason)
                        continue
                    if recorder.active:
                        recorder.stop(StopReason.USER)
                        continue
                    # Not shooting on: the preview thread dies only on a camera
                    # error, and leaving the block makes stop() raise it instead
                    # of hiding it.
                    if not preview.running:
                        break
                    if mode == CaptureMode.VIDEO:
                        try:
                            recorder.start()
                        except NotEnoughSpaceError as error:
                            logger.warning("not recording: %s", error)
                            report(Status.ERROR, str(error))
                        except Exception as error:
                            # Not continuing while still locked: as after a
                            # failed shot, left AE/AWB and the copy would not run.
                            if exposure.locked_settings is not None:
                                raise
                            logger.exception("recording failed; back to preview")
                            report(
                                Status.ERROR, f"recording failed: {_describe(error)}"
                            )
                        continue
                    report(Status.CAPTURING)
                    try:
                        directory, synced = shoot(pair, exposure, storage)
                    except Exception as error:
                        # Not continuing while still locked: a failed resume
                        # leaves sync_once a no-op, so left AE/AWB and the copy
                        # would not run.
                        if exposure.locked_settings is not None:
                            raise
                        logger.exception("capture failed; back to preview")
                        report(Status.ERROR, f"capture failed: {_describe(error)}")
                        continue
                    if board is not None:
                        board.saved(directory.name, synced.warning)
                    report(Status.IDLE)
                    # Not trusting idle alone: the preview may have died during
                    # the shot, and its error is recorded before on_error shows it.
                    if preview.error is not None:
                        preview_failed()
                    if synced.warning:
                        logger.warning(
                            "saved %s with sync warning: timestamp diff %d ns "
                            "after %d attempts",
                            directory,
                            synced.timestamp_diff_ns,
                            synced.attempts,
                        )
                    else:
                        logger.info("saved %s", directory)
        finally:
            pair.stop()
        return None

    next_mode: CaptureMode | None = modes.mode
    while next_mode is not None:
        next_mode = run_in(next_mode)


def _ignore_stop(reason: StopReason) -> None:
    pass


def _describe(error: BaseException | None) -> str:
    if error is None:
        return "unknown error"
    return str(error) or type(error).__name__


def _parse_args(argv: Sequence[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="pivr180-capture",
        description=(
            "Preview with left exposure/WB copied to the right camera, and shoot "
            "a left/right pair on each shutter press from the Android app over "
            "AOA. A shutdown request from the app powers off."
        ),
    )
    parser.add_argument("--left", type=int, default=0, help="left camera index")
    parser.add_argument("--right", type=int, default=1, help="right camera index")
    parser.add_argument(
        "--captures-dir",
        type=Path,
        default=DEFAULT_CAPTURE_ROOT,
        help=f"directory to save captures in (default: {DEFAULT_CAPTURE_ROOT})",
    )
    parser.add_argument(
        "--settings-file",
        type=Path,
        default=DEFAULT_SETTINGS_FILE,
        help=(
            "file to keep the camera settings in across restarts "
            f"(default: {DEFAULT_SETTINGS_FILE})"
        ),
    )
    parser.add_argument(
        "--shutter",
        choices=(SHUTTER_APP, SHUTTER_STDIN),
        default=SHUTTER_APP,
        help=(
            "app: the Android app's shutter only; stdin: Enter to shoot, "
            "q + Enter to quit, besides the app's shutter (default: app)"
        ),
    )
    return parser.parse_args(argv)


def main(
    argv: Sequence[str] | None = None,
    *,
    open_pair: OpenPair = open_camera_pair,
    stdin: TextIO | None = None,
    shutdown: Callable[[], None] = power_off,
    open_usb_bus: Callable[[], UsbBus] = PyUsbBus,
) -> int:
    args = _parse_args(argv)
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )
    storage = CaptureStorage(args.captures_dir)
    slot = CameraSlot()
    camera_settings = CameraSettingsControl(slot, SettingsFile(args.settings_file))
    shutdown_request = ShutdownRequest()
    board = StatusBoard(storage)
    modes = ModeControl(lambda: shutdown_request.trigger(MODE_SWITCH), board)

    def stop_recording(reason: StopReason) -> None:
        shutdown_request.trigger(RecordingStop(reason))

    aoa_services = AoaServices(
        slot=slot,
        storage=storage,
        settings=camera_settings,
        board=board,
        preview=PreviewFrames(slot).latest,
        shutter=lambda: shutdown_request.trigger(APP_SHUTTER),
        request_shutdown=shutdown_request.request,
        modes=modes,
        disconnected=partial(stop_recording, StopReason.DISCONNECTED),
    )
    code = EXIT_OK
    try:
        with ExitStack() as stack:
            stack.enter_context(
                AoaLink(open_usb_bus(), partial(AoaSession, services=aoa_services))
            )
            triggers: Iterable[object]
            if args.shutter == SHUTTER_APP:
                triggers = app_triggers()
            else:
                triggers = stdin_triggers(sys.stdin if stdin is None else stdin)
            with open_pair(args.left, args.right) as pair:
                run(
                    pair,
                    storage,
                    shutdown_request.until_requested(triggers),
                    slot,
                    board,
                    camera_settings,
                    modes,
                    stop_recording,
                )
    except KeyboardInterrupt:
        logger.info("interrupted; cameras released")
        return EXIT_INTERRUPTED
    except Exception:
        logger.exception("capture stopped on error; cameras released")
        code = EXIT_ERROR
    # Not skipped after an error: the phone's request was the user's, and by now
    # the capture under way has ended and the cameras are released.
    if shutdown_request.requested:
        logger.info("powering off")
        try:
            shutdown()
        except Exception:
            logger.exception("failed to power off")
            return EXIT_ERROR
    return code

package io.github.haruto17.pivr180.capture

import io.github.haruto17.pivr180.protocol.CaptureMode
import io.github.haruto17.pivr180.protocol.CaptureSummary
import io.github.haruto17.pivr180.protocol.DeviceState
import io.github.haruto17.pivr180.protocol.Status

data class CaptureState<out I>(
    val status: Status? = null,
    val mode: ModeState = ModeState.Loading,
    val lastCapture: LastCaptureThumbnails<I>? = null,
    val shutterPending: Boolean = false,
    val shutdown: ShutdownState = ShutdownState.NONE,
    val notice: Notice? = null,
    val captureList: CaptureListState<I> = CaptureListState(),
    val settings: SettingsState = SettingsState.NotLoaded,
) {
    val recording: Boolean get() = status?.state == DeviceState.RECORDING

    val canShutter: Boolean
        get() =
            status != null &&
                status.state != DeviceState.CAPTURING &&
                mode !is ModeState.Switching &&
                !shutterPending &&
                shutdown == ShutdownState.NONE

    val canShutdown: Boolean get() = shutdown == ShutdownState.NONE

    val canChangeMode: Boolean
        get() =
            status != null &&
                status.state != DeviceState.CAPTURING &&
                !recording &&
                mode != ModeState.Loading &&
                mode !is ModeState.Switching &&
                !shutterPending &&
                shutdown == ShutdownState.NONE

    val canDelete: Boolean get() = !recording

    val canChangeSettings: Boolean get() = !recording
}

sealed interface ModeState {
    data object Loading : ModeState

    data class Known(
        val mode: CaptureMode,
    ) : ModeState

    data object Unknown : ModeState

    data class Switching(
        val mode: CaptureMode,
        val previous: ModeState,
    ) : ModeState
}

data class LastCaptureThumbnails<out I>(
    val captureId: String,
    val left: Thumbnail<I> = Thumbnail.Loading,
    val right: Thumbnail<I> = Thumbnail.Loading,
)

sealed interface Thumbnail<out I> {
    data object Loading : Thumbnail<Nothing>

    data class Loaded<I>(
        val image: I,
    ) : Thumbnail<I>

    data class Unavailable(
        val detail: String,
    ) : Thumbnail<Nothing>
}

enum class ShutdownState {
    NONE,
    REQUESTED,
    ACCEPTED,
    DONE,
}

data class Notice(
    val kind: NoticeKind,
    val detail: String,
)

enum class NoticeKind {
    SHUTTER_FAILED,
    SHUTDOWN_FAILED,
    MODE_FAILED,
    MODE_SWITCH_FAILED,
    RECORDING_START_FAILED,
    RECORDING_STOP_FAILED,
    RECORDING_STOPPED,
    PREVIEW_FAILED,
    MESSAGE_REJECTED,
}

data class CaptureListState<out I>(
    val items: List<CaptureListItem<I>>? = null,
    val loading: Boolean = false,
    val notice: CaptureListNotice? = null,
)

data class CaptureListItem<out I>(
    val summary: CaptureSummary,
    val left: Thumbnail<I> = Thumbnail.Loading,
    val right: Thumbnail<I> = Thumbnail.Loading,
    val deleting: Boolean = false,
)

data class CaptureListNotice(
    val kind: CaptureListNoticeKind,
    val captureId: String?,
    val detail: String,
)

enum class CaptureListNoticeKind {
    LOAD_FAILED,
    DELETE_FAILED,
    ALREADY_DELETED,
}

package io.github.haruto17.pivr180.capture

import io.github.haruto17.pivr180.protocol.AppMessage
import io.github.haruto17.pivr180.protocol.CaptureMode
import io.github.haruto17.pivr180.protocol.DeviceState
import io.github.haruto17.pivr180.protocol.ErrorCode
import io.github.haruto17.pivr180.protocol.ErrorMessage
import io.github.haruto17.pivr180.protocol.GetMode
import io.github.haruto17.pivr180.protocol.Mode
import io.github.haruto17.pivr180.protocol.Ok
import io.github.haruto17.pivr180.protocol.SetMode
import io.github.haruto17.pivr180.protocol.Shutter
import io.github.haruto17.pivr180.protocol.Status
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class CaptureControllerVideoTest {
    private val deadlines = ManualDeadlineScheduler()
    private val sent = mutableListOf<AppMessage>()
    private val states = mutableListOf<CaptureState<String>>()
    private val state: CaptureState<String> get() = states.last()

    private fun started(mode: CaptureMode = CaptureMode.PHOTO) =
        CaptureController<String>(send = { sent += it }, deadlines = deadlines, previewWanted = true) { states += it }.also {
            it.start()
            it.receive(Mode(1, mode))
            it.receive(idle())
            sent.clear()
        }

    private fun idle() = Status(DeviceState.IDLE, captureCount = 3, freeBytes = 1_000, lastCapture = null)

    private fun recording(elapsedS: Int) =
        Status(DeviceState.RECORDING, captureCount = 3, freeBytes = 1_000, lastCapture = null, elapsedS = elapsedS)

    private fun error(message: String) = Status(DeviceState.ERROR, message, captureCount = 4, freeBytes = 1_000, lastCapture = null)

    private inline fun <reified M : AppMessage> sentOnly(): M = sent.filterIsInstance<M>().single()

    @Test
    fun `switches the mode and shows it as switching until the device answers`() {
        val controller = started()

        controller.setMode(CaptureMode.VIDEO)
        val request = sentOnly<SetMode>()
        assertEquals(CaptureMode.VIDEO, request.mode)
        assertEquals(ModeState.Switching(CaptureMode.VIDEO, ModeState.Known(CaptureMode.PHOTO)), state.mode)
        assertFalse(state.canShutter)
        assertFalse(state.canChangeMode)

        controller.receive(Mode(request.id, CaptureMode.VIDEO))

        assertEquals(ModeState.Known(CaptureMode.VIDEO), state.mode)
        assertTrue(state.canShutter)
        assertTrue(state.canChangeMode)
    }

    @Test
    fun `does not send a switch to the mode it is already in`() {
        val controller = started()

        controller.setMode(CaptureMode.PHOTO)

        assertEquals(emptyList<AppMessage>(), sent)
    }

    @Test
    fun `sends one switch at a time`() {
        val controller = started()

        controller.setMode(CaptureMode.VIDEO)
        controller.setMode(CaptureMode.PHOTO)

        sentOnly<SetMode>()
    }

    @Test
    fun `waits for the current mode before allowing a switch`() {
        val controller =
            CaptureController<String>(send = { sent += it }, deadlines = deadlines, previewWanted = true) { states += it }.also {
                it.start()
                it.receive(idle())
                sent.clear()
            }

        controller.setMode(CaptureMode.VIDEO)

        assertFalse(state.canChangeMode)
        assertEquals(emptyList<AppMessage>(), sent)
    }

    @Test
    fun `goes back to the previous mode and shows why when the device refuses the switch`() {
        val controller = started()
        controller.setMode(CaptureMode.VIDEO)

        controller.receive(ErrorMessage(sentOnly<SetMode>().id, ErrorCode.CAMERAS_NOT_READY, "cameras are not ready"))

        assertEquals(ModeState.Known(CaptureMode.PHOTO), state.mode)
        assertEquals(Notice(NoticeKind.MODE_SWITCH_FAILED, "cameras_not_ready: cameras are not ready"), state.notice)
    }

    @Test
    fun `asks for the mode again when the switch is not answered in time`() {
        val controller = started()
        controller.setMode(CaptureMode.VIDEO)
        val request = sentOnly<SetMode>()
        sent.clear()

        deadlines.fireAll()
        val getMode = sentOnly<GetMode>()
        assertEquals(ModeState.Switching(CaptureMode.VIDEO, ModeState.Known(CaptureMode.PHOTO)), state.mode)

        controller.receive(Mode(request.id, CaptureMode.VIDEO))
        controller.receive(Mode(getMode.id, CaptureMode.VIDEO))

        assertEquals(ModeState.Known(CaptureMode.VIDEO), state.mode)
    }

    @Test
    fun `starts and stops recording with the shutter in video mode`() {
        val controller = started(CaptureMode.VIDEO)

        controller.shutter()
        controller.receive(Ok(sentOnly<Shutter>().id))
        controller.receive(recording(elapsedS = 0))
        assertTrue(state.recording)
        assertTrue(state.canShutter)
        sent.clear()

        controller.receive(recording(elapsedS = 1))
        controller.shutter()
        controller.receive(Ok(sentOnly<Shutter>().id))
        controller.receive(idle())

        assertFalse(state.recording)
        assertEquals(1, sent.size)
    }

    @Test
    fun `shows the elapsed time the device sends while recording`() {
        val controller = started(CaptureMode.VIDEO)

        controller.receive(recording(elapsedS = 0))
        controller.receive(recording(elapsedS = 75))

        assertEquals(75, state.status?.elapsedS)
    }

    @Test
    fun `does not allow switching the mode, deleting or changing settings while recording`() {
        val controller = started(CaptureMode.VIDEO)

        controller.receive(recording(elapsedS = 3))
        controller.setMode(CaptureMode.PHOTO)

        assertFalse(state.canChangeMode)
        assertFalse(state.canDelete)
        assertFalse(state.canChangeSettings)
        assertEquals(emptyList<AppMessage>(), sent)
    }

    @Test
    fun `allows switching the mode, deleting and changing settings again once recording stops`() {
        val controller = started(CaptureMode.VIDEO)
        controller.receive(recording(elapsedS = 3))

        controller.receive(idle())

        assertTrue(state.canChangeMode)
        assertTrue(state.canDelete)
        assertTrue(state.canChangeSettings)
    }

    @Test
    fun `shows why recording could not start`() {
        val controller = started(CaptureMode.VIDEO)
        controller.shutter()

        controller.receive(ErrorMessage(sentOnly<Shutter>().id, ErrorCode.CAMERAS_NOT_READY, "cameras are not ready"))

        assertEquals(Notice(NoticeKind.RECORDING_START_FAILED, "cameras_not_ready: cameras are not ready"), state.notice)
    }

    @Test
    fun `shows why recording could not stop`() {
        val controller = started(CaptureMode.VIDEO)
        controller.receive(recording(elapsedS = 3))
        controller.shutter()

        controller.receive(ErrorMessage(sentOnly<Shutter>().id, ErrorCode.INTERNAL_ERROR, "encoder stuck"))

        assertEquals(Notice(NoticeKind.RECORDING_STOP_FAILED, "internal_error: encoder stuck"), state.notice)
    }

    @Test
    fun `shows why the device stopped recording on its own`() {
        val controller = started(CaptureMode.VIDEO)
        controller.receive(recording(elapsedS = 3))

        controller.receive(error("less than 5 GB free"))

        assertEquals(Notice(NoticeKind.RECORDING_STOPPED, "less than 5 GB free"), state.notice)
        assertFalse(state.recording)
    }

    @Test
    fun `does not treat an error outside recording as a stopped recording`() {
        val controller = started(CaptureMode.VIDEO)

        controller.receive(error("left camera failed"))

        assertEquals(null, state.notice)
    }
}

package io.github.haruto17.pivr180.ui

import org.junit.Assert.assertEquals
import org.junit.Test

class DurationsTest {
    @Test
    fun `shows a duration under an hour as minutes and seconds`() {
        assertEquals("0:00", formatDuration(0))
        assertEquals("0:07", formatDuration(7))
        assertEquals("1:15", formatDuration(75))
        assertEquals("59:59", formatDuration(3599))
    }

    @Test
    fun `shows a duration of an hour or more with hours`() {
        assertEquals("1:00:00", formatDuration(3600))
        assertEquals("2:03:04", formatDuration(7384))
    }

    @Test
    fun `drops the fraction of a second of a video length`() {
        assertEquals("0:59", formatDuration(59.6))
        assertEquals("1:00", formatDuration(60.0))
    }
}

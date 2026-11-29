package io.github.haruto17.pivr180.ui

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test
import java.time.LocalDate
import java.time.LocalDateTime

class CaptureDatesTest {
    @Test
    fun `reads the date and time a capture was taken from its id`() {
        assertEquals(LocalDateTime.of(2026, 11, 28, 15, 59, 47), captureTime("20261128-155947-000"))
        assertEquals(LocalDateTime.of(2026, 1, 2, 3, 4, 5), captureTime("20260102-030405-123"))
    }

    @Test
    fun `gives no time for an id that is not a capture timestamp`() {
        assertNull(captureTime("capture"))
        assertNull(captureTime("20261128-155947"))
        assertNull(captureTime("20261128-155947-000-extra"))
        assertNull(captureTime("20261332-155947-000"))
        assertNull(captureTime("20260230-120000-000"))
        assertNull(captureTime("20261128-246000-000"))
    }

    @Test
    fun `shows a date in English with the month spelled out`() {
        assertEquals("November 28, 2026", formatCaptureDate(LocalDate.of(2026, 11, 28)))
        assertEquals("January 2, 2026", formatCaptureDate(LocalDate.of(2026, 1, 2)))
    }

    @Test
    fun `shows a time with seconds on a 24-hour clock`() {
        assertEquals("15:59:47", formatCaptureTime(LocalDateTime.of(2026, 11, 28, 15, 59, 47)))
        assertEquals("09:05:03", formatCaptureTime(LocalDateTime.of(2026, 11, 28, 9, 5, 3)))
    }

    @Test
    fun `groups captures by date in the order they come`() {
        val ids = listOf("20261128-155947-000", "20261128-102228-000", "20261127-235959-001", "20261126-080000-000")

        val groups = groupByCaptureDate(ids) { it }

        assertEquals(
            listOf(
                CaptureDateGroup(LocalDate.of(2026, 11, 28), listOf("20261128-155947-000", "20261128-102228-000")),
                CaptureDateGroup(LocalDate.of(2026, 11, 27), listOf("20261127-235959-001")),
                CaptureDateGroup(LocalDate.of(2026, 11, 26), listOf("20261126-080000-000")),
            ),
            groups,
        )
    }

    @Test
    fun `puts captures whose id has no date in a last group of their own`() {
        val ids = listOf("broken", "20261128-155947-000", "also-broken", "20261127-235959-001")

        val groups = groupByCaptureDate(ids) { it }

        assertEquals(
            listOf(
                CaptureDateGroup(LocalDate.of(2026, 11, 28), listOf("20261128-155947-000")),
                CaptureDateGroup(LocalDate.of(2026, 11, 27), listOf("20261127-235959-001")),
                CaptureDateGroup(null, listOf("broken", "also-broken")),
            ),
            groups,
        )
    }

    @Test
    fun `gives no groups for no captures`() {
        assertEquals(emptyList<CaptureDateGroup<String>>(), groupByCaptureDate(emptyList<String>()) { it })
    }
}

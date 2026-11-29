package io.github.haruto17.pivr180.ui

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class WindowLayoutTest {
    @Test
    fun `a window wider than tall is landscape`() {
        assertTrue(isLandscape(width = 800f, height = 360f))
    }

    @Test
    fun `a window taller than wide is portrait`() {
        assertFalse(isLandscape(width = 412f, height = 800f))
    }

    @Test
    fun `a square window is portrait`() {
        assertFalse(isLandscape(width = 500f, height = 500f))
    }

    @Test
    fun `the gallery shows one column in portrait`() {
        assertEquals(1, galleryColumns(landscape = false))
    }

    @Test
    fun `the gallery shows two columns in landscape`() {
        assertEquals(2, galleryColumns(landscape = true))
    }
}

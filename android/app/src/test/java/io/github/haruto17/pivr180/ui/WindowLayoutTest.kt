package io.github.haruto17.pivr180.ui

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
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

    @Test
    fun `back in the portrait gallery while selecting exits the selection`() {
        assertEquals(GalleryBack.EXIT_SELECTION, galleryBack(landscape = false, selecting = true))
    }

    @Test
    fun `back in the landscape gallery while selecting exits the selection`() {
        assertEquals(GalleryBack.EXIT_SELECTION, galleryBack(landscape = true, selecting = true))
    }

    @Test
    fun `back in the landscape gallery returns to the camera`() {
        assertEquals(GalleryBack.TO_CAMERA, galleryBack(landscape = true, selecting = false))
    }

    @Test
    fun `back in the portrait gallery is left to the system`() {
        assertNull(galleryBack(landscape = false, selecting = false))
    }
}

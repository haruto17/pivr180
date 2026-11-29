package io.github.haruto17.pivr180.ui

import org.junit.Assert.assertEquals
import org.junit.Test

class PreviewSizeTest {
    private val ratio = 1280f / 480f

    @Test
    fun `fills the width of a portrait phone`() {
        assertEquals(412f, cappedPreviewWidth(412f, 800f, ratio, 0.4f), 0.001f)
    }

    @Test
    fun `narrows the preview so its height stays within the fraction of a short window`() {
        val width = cappedPreviewWidth(800f, 360f, ratio, 0.4f)

        assertEquals(384f, width, 0.001f)
        assertEquals(144f, width / ratio, 0.001f)
    }
}

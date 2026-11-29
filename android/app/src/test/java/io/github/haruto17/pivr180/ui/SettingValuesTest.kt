package io.github.haruto17.pivr180.ui

import org.junit.Assert.assertEquals
import org.junit.Test

class SettingValuesTest {
    @Test
    fun `shows zero exposure compensation with a plus-minus sign`() {
        assertEquals("±0.0", SettingValues.exposureValueLabel(0.0))
        assertEquals("±0.0", SettingValues.exposureValueLabel(-0.0))
        assertEquals("±0.0", SettingValues.exposureValueLabel(0.04))
    }

    @Test
    fun `shows exposure compensation with its sign and one decimal`() {
        assertEquals("+0.3", SettingValues.exposureValueLabel(0.3))
        assertEquals("+2.0", SettingValues.exposureValueLabel(2.0))
        assertEquals("−1.0", SettingValues.exposureValueLabel(-1.0))
        assertEquals("−0.1", SettingValues.exposureValueLabel(-0.1))
    }

    @Test
    fun `shows contrast with one decimal`() {
        assertEquals("1.0", SettingValues.contrastLabel(1.0))
        assertEquals("0.0", SettingValues.contrastLabel(0.0))
        assertEquals("1.3", SettingValues.contrastLabel(1.26))
    }

    @Test
    fun `shows manual exposure as shutter speed and ISO`() {
        assertEquals("1/250 · ISO 400", SettingValues.manualExposureLabel(4_000, 4.0))
        assertEquals("1/15 · ISO 100", SettingValues.manualExposureLabel(66_667, 1.0))
    }

    @Test
    fun `moves a value by whole steps of 0_1`() {
        assertEquals(0.1, SettingValues.stepped(0.0, 1, SettingValues.exposureValueRange), 0.0)
        assertEquals(-0.1, SettingValues.stepped(0.0, -1, SettingValues.exposureValueRange), 0.0)
        assertEquals(0.3, SettingValues.stepped(0.2, 1, SettingValues.exposureValueRange), 0.0)
        assertEquals(1.1, SettingValues.stepped(1.0, 1, SettingValues.contrastRange), 0.0)
    }

    @Test
    fun `lands a value from the device back on a step when moving it`() {
        assertEquals(0.4, SettingValues.stepped(0.33, 1, SettingValues.exposureValueRange), 0.0)
    }

    @Test
    fun `stops a stepped value at the ends of its range`() {
        assertEquals(2.0, SettingValues.stepped(2.0, 1, SettingValues.exposureValueRange), 0.0)
        assertEquals(-2.0, SettingValues.stepped(-2.0, -1, SettingValues.exposureValueRange), 0.0)
        assertEquals(0.0, SettingValues.stepped(0.0, -1, SettingValues.contrastRange), 0.0)
        assertEquals(2.0, SettingValues.stepped(1.95, 1, SettingValues.contrastRange), 0.0)
    }

    @Test
    fun `places a slider stop on every 0_1 between the ends`() {
        assertEquals(39, SettingValues.sliderSteps(SettingValues.exposureValueRange))
        assertEquals(19, SettingValues.sliderSteps(SettingValues.contrastRange))
    }

    @Test
    fun `rounds a slider position to the nearest step`() {
        assertEquals(0.7, SettingValues.toStep(0.6999), 0.0)
        assertEquals(-1.2, SettingValues.toStep(-1.23), 0.0)
    }
}

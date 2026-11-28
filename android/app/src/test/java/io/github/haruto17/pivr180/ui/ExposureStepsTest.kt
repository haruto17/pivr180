package io.github.haruto17.pivr180.ui

import io.github.haruto17.pivr180.protocol.protocolJson
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.double
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.File

class ExposureStepsTest {
    private val settingsSchema: JsonObject =
        protocolJson
            .parseToJsonElement(File(System.getProperty("pivr180.repoRoot"), "schema/aoa.schema.json").readText())
            .jsonObject["\$defs"]!!
            .jsonObject["camera_settings"]!!
            .jsonObject["properties"]!!
            .jsonObject

    private fun limits(property: String): ClosedFloatingPointRange<Double> {
        val schema = settingsSchema[property]!!.jsonObject
        return schema["minimum"]!!.jsonPrimitive.double..schema["maximum"]!!.jsonPrimitive.double
    }

    @Test
    fun `every shutter speed is within the schema limits, from fastest to slowest`() {
        val times = ExposureSteps.exposureTimesUs

        assertTrue(times.all { it.toDouble() in limits("exposure_time_us") })
        assertEquals(times.sorted(), times)
        assertEquals(66_667, times.last())
    }

    @Test
    fun `every ISO is an analogue gain within the schema limits`() {
        val gains = ExposureSteps.analogueGains

        assertTrue(gains.all { it in limits("analogue_gain") })
        assertEquals(listOf(1.0, 2.0, 4.0, 8.0, 16.0), gains)
    }

    @Test
    fun `labels a shutter speed as a fraction of a second`() {
        assertEquals("1/4000", ExposureSteps.shutterLabel(250))
        assertEquals("1/125", ExposureSteps.shutterLabel(8_000))
        assertEquals("1/15", ExposureSteps.shutterLabel(66_667))
    }

    @Test
    fun `labels every step with its own shutter speed`() {
        assertEquals(ExposureSteps.shutterDenominators.map { "1/$it" }, ExposureSteps.exposureTimesUs.map(ExposureSteps::shutterLabel))
    }

    @Test
    fun `gives ISO 100 for an analogue gain of 1`() {
        assertEquals(100, ExposureSteps.iso(1.0))
        assertEquals(1600, ExposureSteps.iso(16.0))
        assertEquals(125, ExposureSteps.iso(1.25))
    }

    @Test
    fun `places a value from the device on the nearest step`() {
        assertEquals(5, ExposureSteps.nearestExposureTimeIndex(8_000))
        assertEquals(5, ExposureSteps.nearestExposureTimeIndex(9_000))
        assertEquals(0, ExposureSteps.nearestExposureTimeIndex(100))
        assertEquals(1, ExposureSteps.nearestAnalogueGainIndex(2.0))
        assertEquals(1, ExposureSteps.nearestAnalogueGainIndex(2.4))
    }
}

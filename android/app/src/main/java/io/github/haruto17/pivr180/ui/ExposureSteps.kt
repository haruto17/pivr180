package io.github.haruto17.pivr180.ui

import kotlin.math.abs
import kotlin.math.roundToInt

private const val MICROSECONDS_PER_SECOND = 1_000_000.0
private const val ISO_PER_GAIN = 100

object ExposureSteps {
    val shutterDenominators: List<Int> = listOf(4000, 2000, 1000, 500, 250, 125, 60, 30, 15)

    val exposureTimesUs: List<Int> = shutterDenominators.map { (MICROSECONDS_PER_SECOND / it).roundToInt() }

    val isoSpeeds: List<Int> = listOf(100, 200, 400, 800, 1600)

    val analogueGains: List<Double> = isoSpeeds.map { it.toDouble() / ISO_PER_GAIN }

    fun shutterLabel(exposureTimeUs: Int): String = "1/${(MICROSECONDS_PER_SECOND / exposureTimeUs).roundToInt()}"

    fun iso(analogueGain: Double): Int = (analogueGain * ISO_PER_GAIN).roundToInt()

    fun nearestExposureTimeIndex(exposureTimeUs: Int): Int = nearestIndex(exposureTimesUs.map { it.toDouble() }, exposureTimeUs.toDouble())

    fun nearestAnalogueGainIndex(analogueGain: Double): Int = nearestIndex(analogueGains, analogueGain)

    private fun nearestIndex(
        steps: List<Double>,
        value: Double,
    ): Int = steps.indices.minBy { abs(steps[it] - value) }
}

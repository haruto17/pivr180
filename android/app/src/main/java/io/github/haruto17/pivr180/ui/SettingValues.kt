package io.github.haruto17.pivr180.ui

import java.util.Locale
import kotlin.math.abs
import kotlin.math.roundToInt

private const val STEPS_PER_UNIT = 10
private const val MINUS_SIGN = '−'

object SettingValues {
    const val STEP = 1.0 / STEPS_PER_UNIT
    val exposureValueRange: ClosedFloatingPointRange<Double> = -2.0..2.0
    val contrastRange: ClosedFloatingPointRange<Double> = 0.0..2.0

    fun sliderSteps(range: ClosedFloatingPointRange<Double>): Int = ((range.endInclusive - range.start) * STEPS_PER_UNIT).roundToInt() - 1

    fun toStep(value: Double): Double = (value * STEPS_PER_UNIT).roundToInt().toDouble() / STEPS_PER_UNIT

    fun stepped(
        value: Double,
        steps: Int,
        range: ClosedFloatingPointRange<Double>,
    ): Double = toStep(value + steps * STEP).coerceIn(range)

    fun exposureValueLabel(value: Double): String {
        val tenths = (value * STEPS_PER_UNIT).roundToInt()
        val sign =
            when {
                tenths > 0 -> '+'
                tenths < 0 -> MINUS_SIGN
                else -> '±'
            }
        return sign + String.format(Locale.ROOT, "%.1f", abs(tenths).toDouble() / STEPS_PER_UNIT)
    }

    fun contrastLabel(value: Double): String = String.format(Locale.ROOT, "%.1f", toStep(value))

    fun manualExposureLabel(
        exposureTimeUs: Int,
        analogueGain: Double,
    ): String = "${ExposureSteps.shutterLabel(exposureTimeUs)} · ISO ${ExposureSteps.iso(analogueGain)}"
}

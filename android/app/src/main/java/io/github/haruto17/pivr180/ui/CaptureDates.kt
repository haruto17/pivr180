package io.github.haruto17.pivr180.ui

import java.time.LocalDate
import java.time.LocalDateTime
import java.time.format.DateTimeFormatter
import java.time.format.DateTimeParseException
import java.time.format.ResolverStyle
import java.util.Locale

private val captureIdPattern = Regex("""(\d{8}-\d{6})-\d+""")
private val captureIdFormat = DateTimeFormatter.ofPattern("uuuuMMdd-HHmmss").withResolverStyle(ResolverStyle.STRICT)
private val dateFormat = DateTimeFormatter.ofPattern("MMMM d, uuuu", Locale.US)
private val timeFormat = DateTimeFormatter.ofPattern("HH:mm:ss", Locale.US)

data class CaptureDateGroup<out T>(
    val date: LocalDate?,
    val items: List<T>,
)

fun captureTime(captureId: String): LocalDateTime? {
    val stamp = captureIdPattern.matchEntire(captureId)?.groupValues?.get(1) ?: return null
    return try {
        LocalDateTime.parse(stamp, captureIdFormat)
    } catch (_: DateTimeParseException) {
        null
    }
}

fun formatCaptureDate(date: LocalDate): String = date.format(dateFormat)

fun formatCaptureTime(time: LocalDateTime): String = time.format(timeFormat)

fun <T> groupByCaptureDate(
    items: List<T>,
    captureId: (T) -> String,
): List<CaptureDateGroup<T>> {
    val byDate = items.groupBy { captureTime(captureId(it))?.toLocalDate() }
    val dated = byDate.filterKeys { it != null }.map { (date, group) -> CaptureDateGroup(date, group) }
    val undated = byDate[null]?.let { listOf(CaptureDateGroup(null, it)) }.orEmpty()
    return dated + undated
}

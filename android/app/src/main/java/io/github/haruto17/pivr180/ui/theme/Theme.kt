package io.github.haruto17.pivr180.ui.theme

import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.darkColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.ui.graphics.Color

val Orange = Color(0xFFF5B04A)
val OrangeTint = Color(0xFF2A2117)
val LiveGreen = Color(0xFF4ADE80)
val WarningAmber = Color(0xFFFFB454)
val RecordingRed = Color(0xFFFF3B30)

private val colors =
    darkColorScheme(
        primary = Orange,
        onPrimary = Color(0xFF1A1206),
        primaryContainer = OrangeTint,
        onPrimaryContainer = Orange,
        secondary = Orange,
        onSecondary = Color(0xFF1A1206),
        secondaryContainer = OrangeTint,
        onSecondaryContainer = Orange,
        background = Color(0xFF0B0C0F),
        onBackground = Color(0xFFF2F2F4),
        surface = Color(0xFF0B0C0F),
        onSurface = Color(0xFFF2F2F4),
        surfaceVariant = Color(0xFF1C1E23),
        onSurfaceVariant = Color(0xFF9A9CA3),
        surfaceContainerLowest = Color(0xFF08090B),
        surfaceContainerLow = Color(0xFF121418),
        surfaceContainer = Color(0xFF16181C),
        surfaceContainerHigh = Color(0xFF1E2025),
        surfaceContainerHighest = Color(0xFF26292F),
        outline = Color(0xFF34373E),
        outlineVariant = Color(0xFF26292F),
        error = Color(0xFFFF6B6B),
        onError = Color(0xFF1A0505),
        errorContainer = Color(0xFF3A1618),
        onErrorContainer = Color(0xFFFFB4B4),
    )

@Composable
fun Pivr180Theme(content: @Composable () -> Unit) {
    MaterialTheme(colorScheme = colors, content = content)
}

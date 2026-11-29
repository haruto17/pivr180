package io.github.haruto17.pivr180.ui

fun cappedPreviewWidth(
    availableWidth: Float,
    availableHeight: Float,
    aspectRatio: Float,
    maxHeightFraction: Float,
): Float = minOf(availableWidth, availableHeight * maxHeightFraction * aspectRatio)

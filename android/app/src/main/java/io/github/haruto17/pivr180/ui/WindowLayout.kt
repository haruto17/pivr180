package io.github.haruto17.pivr180.ui

fun isLandscape(
    width: Float,
    height: Float,
): Boolean = width > height

fun galleryColumns(landscape: Boolean): Int = if (landscape) 2 else 1

package io.github.haruto17.pivr180.ui

fun isLandscape(
    width: Float,
    height: Float,
): Boolean = width > height

fun galleryColumns(landscape: Boolean): Int = if (landscape) 2 else 1

enum class GalleryBack { EXIT_SELECTION, TO_CAMERA }

fun galleryBack(
    landscape: Boolean,
    selecting: Boolean,
): GalleryBack? =
    when {
        selecting -> GalleryBack.EXIT_SELECTION
        landscape -> GalleryBack.TO_CAMERA
        else -> null
    }

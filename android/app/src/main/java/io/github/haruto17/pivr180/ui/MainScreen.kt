package io.github.haruto17.pivr180.ui

import androidx.annotation.DrawableRes
import androidx.annotation.StringRes
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.displayCutout
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.union
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.NavigationBar
import androidx.compose.material3.NavigationBarItem
import androidx.compose.material3.NavigationBarItemDefaults
import androidx.compose.material3.Scaffold
import androidx.compose.material3.ScaffoldDefaults
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.res.stringResource
import io.github.haruto17.pivr180.R

enum class Destination(
    @param:StringRes val label: Int,
    @param:DrawableRes val icon: Int,
) {
    CAMERA(R.string.destination_camera, R.drawable.ic_camera),
    GALLERY(R.string.destination_gallery, R.drawable.ic_grid),
}

@Composable
fun MainScreen(content: @Composable (destination: Destination, landscape: Boolean, navigate: (Destination) -> Unit) -> Unit) {
    var destination by rememberSaveable { mutableStateOf(Destination.CAMERA) }
    BoxWithConstraints(modifier = Modifier.fillMaxSize()) {
        val landscape = isLandscape(maxWidth.value, maxHeight.value)
        Scaffold(
            bottomBar = {
                if (!landscape) {
                    NavigationBar(containerColor = MaterialTheme.colorScheme.surfaceContainerLow) {
                        Destination.entries.forEach {
                            NavigationBarItem(
                                selected = it == destination,
                                onClick = { destination = it },
                                icon = { Icon(painterResource(it.icon), contentDescription = null) },
                                label = { Text(stringResource(it.label)) },
                                colors =
                                    NavigationBarItemDefaults.colors(
                                        selectedIconColor = MaterialTheme.colorScheme.primary,
                                        selectedTextColor = MaterialTheme.colorScheme.primary,
                                        indicatorColor = Color.Transparent,
                                    ),
                            )
                        }
                    }
                }
            },
            contentWindowInsets =
                if (landscape) {
                    ScaffoldDefaults.contentWindowInsets.union(WindowInsets.displayCutout)
                } else {
                    ScaffoldDefaults.contentWindowInsets
                },
        ) { padding ->
            Box(
                modifier =
                    Modifier
                        .fillMaxSize()
                        .padding(padding),
            ) {
                content(destination, landscape) { destination = it }
            }
        }
    }
}

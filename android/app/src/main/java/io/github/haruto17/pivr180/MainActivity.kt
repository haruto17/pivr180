package io.github.haruto17.pivr180

import android.content.Intent
import android.graphics.Color
import android.hardware.usb.UsbAccessory
import android.hardware.usb.UsbManager
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.SystemBarStyle
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.activity.viewModels
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.getValue
import androidx.core.content.IntentCompat
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import io.github.haruto17.pivr180.capture.AppScreen
import io.github.haruto17.pivr180.capture.appScreen
import io.github.haruto17.pivr180.connection.ConnectionViewModel
import io.github.haruto17.pivr180.ui.CaptureListScreen
import io.github.haruto17.pivr180.ui.CaptureScreen
import io.github.haruto17.pivr180.ui.ConnectionScreen
import io.github.haruto17.pivr180.ui.Destination
import io.github.haruto17.pivr180.ui.MainScreen
import io.github.haruto17.pivr180.ui.ShutDownScreen
import io.github.haruto17.pivr180.ui.theme.Pivr180Theme

class MainActivity : ComponentActivity() {
    private val viewModel: ConnectionViewModel by viewModels()

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        enableEdgeToEdge(
            statusBarStyle = SystemBarStyle.dark(Color.TRANSPARENT),
            navigationBarStyle = SystemBarStyle.dark(Color.TRANSPARENT),
        )
        connect(intent)
        setContent {
            Pivr180Theme {
                val connection by viewModel.state.collectAsStateWithLifecycle()
                val capture by viewModel.capture.collectAsStateWithLifecycle()
                when (val screen = appScreen(connection, capture)) {
                    is AppScreen.Connection -> {
                        ConnectionScreen(screen.state)
                    }

                    AppScreen.ShutDown -> {
                        ShutDownScreen()
                    }

                    is AppScreen.Capture -> {
                        MainScreen { destination, landscape, navigate ->
                            when (destination) {
                                Destination.CAMERA -> {
                                    DisposableEffect(Unit) {
                                        viewModel.setPreviewShown(true)
                                        onDispose {
                                            // Not hidden across a configuration change: the new activity shows it again right away and would only restart it.
                                            if (!isChangingConfigurations) viewModel.setPreviewShown(false)
                                        }
                                    }
                                    val preview by viewModel.preview.collectAsStateWithLifecycle()
                                    CaptureScreen(
                                        state = screen.state,
                                        preview = preview,
                                        onShutter = viewModel::shutter,
                                        onSetMode = viewModel::setMode,
                                        onShutdown = viewModel::shutdown,
                                        onDismissNotice = viewModel::dismissNotice,
                                        onLoadSettings = viewModel::loadSettings,
                                        onChangeSettings = viewModel::changeSettings,
                                        onOpenGallery = { navigate(Destination.GALLERY) },
                                        landscape = landscape,
                                    )
                                }

                                Destination.GALLERY -> {
                                    CaptureListScreen(
                                        state = screen.state.captureList,
                                        onRefresh = viewModel::refreshCaptures,
                                        onVisibleCapturesChanged = viewModel::showCaptures,
                                        onDelete = viewModel::deleteCapture,
                                        onDismissNotice = viewModel::dismissCaptureListNotice,
                                        landscape = landscape,
                                        onBack = { navigate(Destination.CAMERA) },
                                        canDelete = screen.state.canDelete,
                                    )
                                }
                            }
                        }
                    }
                }
            }
        }
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        connect(intent)
    }

    override fun onStart() {
        super.onStart()
        viewModel.setPreviewWanted(true)
    }

    override fun onStop() {
        super.onStop()
        // Not stopped across a configuration change: the new activity starts right away and would only restart it.
        if (!isChangingConfigurations) viewModel.setPreviewWanted(false)
    }

    override fun onResume() {
        super.onResume()
        viewModel.connectToAttachedAccessory()
    }

    private fun connect(intent: Intent) {
        if (intent.action != UsbManager.ACTION_USB_ACCESSORY_ATTACHED) return
        IntentCompat
            .getParcelableExtra(intent, UsbManager.EXTRA_ACCESSORY, UsbAccessory::class.java)
            ?.let(viewModel::connect)
    }
}

package io.github.haruto17.pivr180.ui

import android.text.format.Formatter
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.aspectRatio
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.ImageBitmap
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.res.pluralStringResource
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.tooling.preview.Preview
import androidx.compose.ui.unit.dp
import io.github.haruto17.pivr180.R
import io.github.haruto17.pivr180.capture.CaptureState
import io.github.haruto17.pivr180.capture.LastCaptureThumbnails
import io.github.haruto17.pivr180.capture.ModeState
import io.github.haruto17.pivr180.capture.Notice
import io.github.haruto17.pivr180.capture.NoticeKind
import io.github.haruto17.pivr180.capture.SettingsState
import io.github.haruto17.pivr180.capture.ShutdownState
import io.github.haruto17.pivr180.capture.Thumbnail
import io.github.haruto17.pivr180.protocol.CameraSettings
import io.github.haruto17.pivr180.protocol.CaptureMode
import io.github.haruto17.pivr180.protocol.DeviceState
import io.github.haruto17.pivr180.protocol.ExposureMode
import io.github.haruto17.pivr180.protocol.LastCapture
import io.github.haruto17.pivr180.protocol.Status
import io.github.haruto17.pivr180.protocol.WhiteBalance
import io.github.haruto17.pivr180.ui.theme.LiveGreen
import io.github.haruto17.pivr180.ui.theme.Orange
import io.github.haruto17.pivr180.ui.theme.Pivr180Theme

private const val PREVIEW_ASPECT_RATIO = 1280f / 480f
private const val OVERLAY_ALPHA = 0.55f
private const val LANDSCAPE_SETTINGS_WEIGHT = 0.6f

@Composable
fun CaptureScreen(
    state: CaptureState<ImageBitmap>,
    preview: ImageBitmap?,
    onShutter: () -> Unit,
    onShutdown: () -> Unit,
    onDismissNotice: () -> Unit,
    onLoadSettings: () -> Unit,
    onChangeSettings: (CameraSettings) -> Unit,
    onOpenGallery: () -> Unit,
    landscape: Boolean = false,
) {
    var confirmingShutdown by rememberSaveable { mutableStateOf(false) }
    var dismissedSyncWarning by rememberSaveable { mutableStateOf<String?>(null) }
    var settingTab by rememberSaveable { mutableStateOf(SettingTab.EXPOSURE) }
    LaunchedEffect(Unit) { onLoadSettings() }
    val status = state.status
    val banners: @Composable () -> Unit = {
        if (status?.state == DeviceState.ERROR) {
            NoticeBanner(stringResource(R.string.device_error, status.errorMessage.orEmpty()), onDismiss = null)
        }
        state.notice?.let { NoticeBanner(stringResource(noticeText(it.kind), it.detail), onDismissNotice) }
        val lastCapture = status?.lastCapture
        if (lastCapture?.syncWarning == true && lastCapture.id != dismissedSyncWarning) {
            NoticeBanner(stringResource(R.string.sync_warning), onDismiss = { dismissedSyncWarning = lastCapture.id })
        }
    }
    val settingsPanel: @Composable (Modifier) -> Unit = { modifier ->
        SettingsPanel(
            state = state.settings,
            tab = settingTab,
            onSelectTab = { settingTab = it },
            onLoad = onLoadSettings,
            onChange = onChangeSettings,
            modifier = modifier,
            landscape = landscape,
        )
    }
    if (landscape) {
        Row(
            horizontalArrangement = Arrangement.spacedBy(16.dp),
            modifier =
                Modifier
                    .fillMaxSize()
                    .padding(end = 16.dp, bottom = 12.dp),
        ) {
            Column(
                modifier =
                    Modifier
                        .weight(1f)
                        .fillMaxHeight(),
            ) {
                StatusRow(state, onShutdown = { confirmingShutdown = true })
                Column(
                    verticalArrangement = Arrangement.spacedBy(8.dp),
                    modifier =
                        Modifier
                            .verticalScroll(rememberScrollState())
                            .padding(start = 16.dp),
                ) {
                    banners()
                }
                Box(
                    contentAlignment = Alignment.Center,
                    modifier =
                        Modifier
                            .weight(1f)
                            .fillMaxWidth()
                            .padding(start = 16.dp, top = 8.dp),
                ) {
                    LivePreview(preview, Modifier.clip(RoundedCornerShape(16.dp)))
                }
            }
            settingsPanel(
                Modifier
                    .weight(LANDSCAPE_SETTINGS_WEIGHT)
                    .fillMaxHeight()
                    .padding(top = 12.dp),
            )
            Column(
                verticalArrangement = Arrangement.SpaceBetween,
                horizontalAlignment = Alignment.CenterHorizontally,
                modifier =
                    Modifier
                        .fillMaxHeight()
                        .padding(top = 12.dp),
            ) {
                ModeToggle(state.mode, vertical = true)
                ShutterButton(enabled = state.canShutter, onClick = onShutter)
                LastCaptureButton(state.lastCapture, onOpenGallery)
            }
        }
    } else {
        Column(modifier = Modifier.fillMaxSize()) {
            StatusRow(state, onShutdown = { confirmingShutdown = true })
            LivePreview(preview, Modifier.fillMaxWidth())
            BoxWithConstraints(modifier = Modifier.weight(1f)) {
                Column(
                    verticalArrangement = Arrangement.SpaceBetween,
                    horizontalAlignment = Alignment.CenterHorizontally,
                    modifier =
                        Modifier
                            .verticalScroll(rememberScrollState())
                            .heightIn(min = maxHeight)
                            .padding(horizontal = 16.dp, vertical = 8.dp),
                ) {
                    Column(
                        verticalArrangement = Arrangement.spacedBy(8.dp),
                        modifier = Modifier.padding(bottom = 12.dp),
                    ) {
                        banners()
                    }
                    Column(
                        verticalArrangement = Arrangement.spacedBy(12.dp),
                        horizontalAlignment = Alignment.CenterHorizontally,
                    ) {
                        settingsPanel(Modifier.fillMaxWidth())
                        ModeToggle(state.mode, vertical = false)
                    }
                }
            }
            ShutterRow(state, onShutter, onOpenGallery)
        }
    }
    if (confirmingShutdown) {
        AlertDialog(
            onDismissRequest = { confirmingShutdown = false },
            title = { Text(stringResource(R.string.shutdown_confirm_title)) },
            text = { Text(stringResource(R.string.shutdown_confirm_text)) },
            confirmButton = {
                TextButton(onClick = {
                    confirmingShutdown = false
                    onShutdown()
                }) {
                    Text(stringResource(R.string.shutdown_confirm))
                }
            },
            dismissButton = {
                TextButton(onClick = { confirmingShutdown = false }) {
                    Text(stringResource(R.string.cancel))
                }
            },
        )
    }
}

@Composable
private fun StatusRow(
    state: CaptureState<ImageBitmap>,
    onShutdown: () -> Unit,
) {
    val status = state.status
    Row(
        verticalAlignment = Alignment.CenterVertically,
        modifier =
            Modifier
                .fillMaxWidth()
                .padding(start = 16.dp, end = 4.dp, top = 8.dp, bottom = 8.dp),
    ) {
        StatusPill(state)
        Text(
            text =
                status
                    ?.let {
                        pluralStringResource(
                            R.plurals.shots_free,
                            it.captureCount,
                            it.captureCount,
                            Formatter.formatFileSize(LocalContext.current, it.freeBytes),
                        )
                    }.orEmpty(),
            style = MaterialTheme.typography.bodySmall,
            color = MaterialTheme.colorScheme.onSurfaceVariant,
            textAlign = TextAlign.End,
            maxLines = 1,
            overflow = TextOverflow.Ellipsis,
            modifier =
                Modifier
                    .weight(1f)
                    .padding(start = 8.dp),
        )
        IconButton(onClick = onShutdown, enabled = state.canShutdown) {
            Icon(painterResource(R.drawable.ic_power), contentDescription = stringResource(R.string.shutdown))
        }
    }
}

@Composable
private fun StatusPill(state: CaptureState<ImageBitmap>) {
    val status = state.status
    val colors = MaterialTheme.colorScheme
    val (dot, text) =
        when {
            state.shutdown != ShutdownState.NONE -> Orange to stringResource(R.string.shutdown_requested)
            status == null -> colors.onSurfaceVariant to stringResource(R.string.status_waiting)
            status.state == DeviceState.IDLE -> LiveGreen to stringResource(R.string.status_ready)
            status.state == DeviceState.CAPTURING -> Orange to stringResource(R.string.status_capturing)
            else -> colors.error to stringResource(R.string.status_error)
        }
    Row(
        verticalAlignment = Alignment.CenterVertically,
        modifier =
            Modifier
                .clip(CircleShape)
                .background(colors.surfaceContainer)
                .border(1.dp, colors.outline, CircleShape)
                .padding(horizontal = 14.dp, vertical = 8.dp),
    ) {
        Box(
            modifier =
                Modifier
                    .size(8.dp)
                    .background(dot, CircleShape),
        )
        Spacer(modifier = Modifier.width(8.dp))
        Text(text, style = MaterialTheme.typography.labelLarge, fontWeight = FontWeight.Bold, maxLines = 1)
    }
}

@Composable
private fun LivePreview(
    preview: ImageBitmap?,
    modifier: Modifier,
) {
    Box(
        modifier =
            modifier
                .aspectRatio(PREVIEW_ASPECT_RATIO)
                .background(Color.Black),
        contentAlignment = Alignment.Center,
    ) {
        if (preview == null) {
            Text(stringResource(R.string.preview_waiting), color = MaterialTheme.colorScheme.onSurfaceVariant)
        } else {
            Image(
                bitmap = preview,
                contentDescription = stringResource(R.string.preview_description),
                contentScale = ContentScale.Fit,
                modifier = Modifier.fillMaxSize(),
            )
        }
        Row(modifier = Modifier.matchParentSize()) {
            PreviewHalf(stringResource(R.string.side_left), Modifier.weight(1f))
            Spacer(
                modifier =
                    Modifier
                        .width(1.dp)
                        .fillMaxHeight()
                        .background(MaterialTheme.colorScheme.outline),
            )
            PreviewHalf(stringResource(R.string.side_right), Modifier.weight(1f))
        }
        if (preview != null) {
            Row(
                verticalAlignment = Alignment.CenterVertically,
                modifier =
                    Modifier
                        .align(Alignment.TopEnd)
                        .padding(8.dp)
                        .background(Color.Black.copy(alpha = OVERLAY_ALPHA), RoundedCornerShape(6.dp))
                        .padding(horizontal = 8.dp, vertical = 3.dp),
            ) {
                Box(
                    modifier =
                        Modifier
                            .size(6.dp)
                            .background(LiveGreen, CircleShape),
                )
                Spacer(modifier = Modifier.width(5.dp))
                Text(
                    stringResource(R.string.live),
                    style = MaterialTheme.typography.labelMedium,
                    fontWeight = FontWeight.Bold,
                    color = Color.White,
                )
            }
        }
    }
}

@Composable
private fun PreviewHalf(
    label: String,
    modifier: Modifier,
) {
    Box(modifier = modifier.fillMaxHeight()) {
        Text(
            text = label,
            style = MaterialTheme.typography.labelMedium,
            fontWeight = FontWeight.Bold,
            color = Color.White,
            modifier =
                Modifier
                    .align(Alignment.BottomStart)
                    .padding(8.dp)
                    .background(Color.Black.copy(alpha = OVERLAY_ALPHA), RoundedCornerShape(4.dp))
                    .padding(horizontal = 6.dp, vertical = 2.dp),
        )
    }
}

private fun noticeText(kind: NoticeKind): Int =
    when (kind) {
        NoticeKind.SHUTTER_FAILED -> R.string.notice_shutter_failed
        NoticeKind.SHUTDOWN_FAILED -> R.string.notice_shutdown_failed
        NoticeKind.MODE_FAILED -> R.string.notice_mode_failed
        NoticeKind.PREVIEW_FAILED -> R.string.notice_preview_failed
        NoticeKind.MESSAGE_REJECTED -> R.string.notice_message_rejected
    }

@Composable
private fun ModeToggle(
    mode: ModeState,
    vertical: Boolean,
) {
    SegmentedControl(
        options = listOf(stringResource(R.string.mode_photo), stringResource(R.string.mode_video)),
        selected = if (mode == ModeState.Known(CaptureMode.PHOTO)) 0 else null,
        onSelect = {},
        enabled = { it == 0 },
        fill = false,
        vertical = vertical,
    )
}

@Composable
private fun ShutterRow(
    state: CaptureState<ImageBitmap>,
    onShutter: () -> Unit,
    onOpenGallery: () -> Unit,
) {
    Row(
        verticalAlignment = Alignment.CenterVertically,
        modifier =
            Modifier
                .fillMaxWidth()
                .padding(horizontal = 24.dp, vertical = 12.dp),
    ) {
        Box(modifier = Modifier.weight(1f)) {
            LastCaptureButton(state.lastCapture, onOpenGallery)
        }
        ShutterButton(enabled = state.canShutter, onClick = onShutter)
        Spacer(modifier = Modifier.weight(1f))
    }
}

@Composable
private fun LastCaptureButton(
    lastCapture: LastCaptureThumbnails<ImageBitmap>?,
    onClick: () -> Unit,
) {
    Surface(
        onClick = onClick,
        shape = RoundedCornerShape(12.dp),
        color = MaterialTheme.colorScheme.surfaceContainer,
        border = BorderStroke(1.dp, MaterialTheme.colorScheme.outline),
        modifier = Modifier.size(64.dp),
    ) {
        if (lastCapture == null) {
            Icon(
                painter = painterResource(R.drawable.ic_grid),
                contentDescription = stringResource(R.string.open_gallery),
                tint = MaterialTheme.colorScheme.onSurfaceVariant,
                modifier = Modifier.padding(20.dp),
            )
        } else {
            Row {
                ThumbnailImage(
                    thumbnail = lastCapture.left,
                    contentDescription = stringResource(R.string.open_gallery),
                    showText = false,
                    modifier =
                        Modifier
                            .weight(1f)
                            .fillMaxHeight(),
                )
                ThumbnailImage(
                    thumbnail = lastCapture.right,
                    contentDescription = stringResource(R.string.open_gallery),
                    showText = false,
                    modifier =
                        Modifier
                            .weight(1f)
                            .fillMaxHeight(),
                )
            }
        }
    }
}

@Composable
private fun ShutterButton(
    enabled: Boolean,
    onClick: () -> Unit,
) {
    val description = stringResource(R.string.shutter)
    Box(
        modifier =
            Modifier
                .size(80.dp)
                .alpha(if (enabled) 1f else DISABLED_ALPHA)
                .clip(CircleShape)
                .border(4.dp, Color.White, CircleShape)
                .clickable(enabled = enabled, role = Role.Button, onClick = onClick)
                .semantics { contentDescription = description }
                .padding(9.dp)
                .background(Color.White, CircleShape),
    )
}

@Preview(heightDp = 800)
@Preview(widthDp = 800, heightDp = 360)
@Composable
private fun CaptureScreenPreview() {
    Pivr180Theme {
        Surface {
            BoxWithConstraints {
                CaptureScreen(
                    state =
                        CaptureState(
                            status =
                                Status(
                                    DeviceState.IDLE,
                                    captureCount = 6,
                                    freeBytes = 466_000_000_000,
                                    lastCapture = LastCapture("20261128-155947-000", true),
                                ),
                            mode = ModeState.Known(CaptureMode.PHOTO),
                            lastCapture =
                                LastCaptureThumbnails(
                                    "20261128-155947-000",
                                    Thumbnail.Loading,
                                    Thumbnail.Unavailable("capture_not_found"),
                                ),
                            notice = Notice(NoticeKind.SHUTTER_FAILED, "cameras_not_ready: cameras are not ready"),
                            settings = SettingsState.Loaded(CameraSettings(0.0, WhiteBalance.DAYLIGHT, 1.0, ExposureMode.AUTO, 4000, 4.0)),
                        ),
                    preview = null,
                    onShutter = {},
                    onShutdown = {},
                    onDismissNotice = {},
                    onLoadSettings = {},
                    onChangeSettings = {},
                    onOpenGallery = {},
                    landscape = isLandscape(maxWidth.value, maxHeight.value),
                )
            }
        }
    }
}

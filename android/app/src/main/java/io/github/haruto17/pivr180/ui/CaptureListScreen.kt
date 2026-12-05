package io.github.haruto17.pivr180.ui

import androidx.activity.compose.BackHandler
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.aspectRatio
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.grid.GridCells
import androidx.compose.foundation.lazy.grid.GridItemSpan
import androidx.compose.foundation.lazy.grid.LazyVerticalGrid
import androidx.compose.foundation.lazy.grid.items
import androidx.compose.foundation.lazy.grid.rememberLazyGridState
import androidx.compose.foundation.selection.toggleable
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.runtime.snapshotFlow
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.ImageBitmap
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.res.pluralStringResource
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.tooling.preview.Preview
import androidx.compose.ui.unit.dp
import io.github.haruto17.pivr180.R
import io.github.haruto17.pivr180.capture.CaptureListItem
import io.github.haruto17.pivr180.capture.CaptureListNotice
import io.github.haruto17.pivr180.capture.CaptureListNoticeKind
import io.github.haruto17.pivr180.capture.CaptureListState
import io.github.haruto17.pivr180.capture.Thumbnail
import io.github.haruto17.pivr180.protocol.CaptureKind
import io.github.haruto17.pivr180.protocol.CaptureSummary
import io.github.haruto17.pivr180.ui.theme.Pivr180Theme
import io.github.haruto17.pivr180.ui.theme.WarningAmber
import kotlinx.coroutines.flow.distinctUntilChanged

private const val DATE_HEADER = "date_header"
private const val CAPTURE_CARD = "capture_card"
private const val DELETING_ALPHA = 0.45f

@Composable
fun CaptureListScreen(
    state: CaptureListState<ImageBitmap>,
    onRefresh: () -> Unit,
    onVisibleCapturesChanged: (List<String>) -> Unit,
    onDelete: (String) -> Unit,
    onDismissNotice: () -> Unit,
    landscape: Boolean = false,
    onBack: () -> Unit = {},
    canDelete: Boolean = true,
) {
    var selecting by rememberSaveable { mutableStateOf(false) }
    var selected by rememberSaveable { mutableStateOf(emptySet<String>()) }
    var confirmingDelete by rememberSaveable { mutableStateOf(false) }
    val items = state.items.orEmpty()
    val selectedIds = items.map { it.summary.id }.filter { it in selected }
    val listState = rememberLazyGridState()
    val currentOnVisibleCapturesChanged by rememberUpdatedState(onVisibleCapturesChanged)
    LaunchedEffect(Unit) { onRefresh() }
    LaunchedEffect(listState) {
        snapshotFlow {
            listState.layoutInfo.visibleItemsInfo
                .filter { it.contentType == CAPTURE_CARD }
                .map { it.key as String }
        }.distinctUntilChanged()
            .collect { currentOnVisibleCapturesChanged(it) }
    }
    DisposableEffect(Unit) { onDispose { currentOnVisibleCapturesChanged(emptyList()) } }

    fun stopSelecting() {
        selecting = false
        selected = emptySet()
    }

    val back = galleryBack(landscape, selecting)
    BackHandler(enabled = back != null) {
        when (back) {
            GalleryBack.EXIT_SELECTION -> stopSelecting()
            GalleryBack.TO_CAMERA -> onBack()
            null -> Unit
        }
    }

    Column(modifier = Modifier.fillMaxSize()) {
        GalleryHeader(
            state = state,
            onBack = onBack.takeIf { landscape },
            selecting = selecting,
            selectedCount = selectedIds.size,
            canDelete = canDelete,
            onRefresh = onRefresh,
            onSelect = { selecting = true },
            onDelete = { confirmingDelete = true },
            onCancel = ::stopSelecting,
        )
        state.notice?.let {
            NoticeBanner(
                text = listNoticeText(it),
                onDismiss = onDismissNotice,
                modifier = Modifier.padding(horizontal = 16.dp, vertical = 4.dp),
            )
        }
        Box(modifier = Modifier.weight(1f)) {
            LazyVerticalGrid(
                columns = GridCells.Fixed(galleryColumns(landscape)),
                state = listState,
                contentPadding = PaddingValues(start = 16.dp, end = 16.dp, bottom = 16.dp),
                verticalArrangement = Arrangement.spacedBy(12.dp),
                horizontalArrangement = Arrangement.spacedBy(12.dp),
                modifier = Modifier.fillMaxSize(),
            ) {
                groupByCaptureDate(items) { it.summary.id }.forEach { group ->
                    item(
                        key = "header:${group.date ?: "undated"}",
                        span = { GridItemSpan(maxLineSpan) },
                        contentType = DATE_HEADER,
                    ) {
                        Text(
                            text = group.date?.let(::formatCaptureDate) ?: stringResource(R.string.gallery_undated),
                            style = MaterialTheme.typography.titleSmall,
                            fontWeight = FontWeight.Bold,
                            color = MaterialTheme.colorScheme.onSurfaceVariant,
                            modifier = Modifier.padding(top = 8.dp, start = 4.dp),
                        )
                    }
                    items(group.items, key = { it.summary.id }, contentType = { CAPTURE_CARD }) { item ->
                        val id = item.summary.id
                        CaptureCard(
                            item = item,
                            selecting = selecting,
                            selected = id in selected,
                            onToggle = { selected = if (id in selected) selected - id else selected + id },
                        )
                    }
                }
            }
            if (items.isEmpty()) {
                Text(
                    text = emptyListText(state),
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                    modifier = Modifier.align(Alignment.Center),
                )
            }
        }
    }
    if (confirmingDelete) {
        AlertDialog(
            onDismissRequest = { confirmingDelete = false },
            title = { Text(pluralStringResource(R.plurals.delete_confirm_title, selectedIds.size, selectedIds.size)) },
            text = { Text(stringResource(R.string.delete_confirm_text)) },
            confirmButton = {
                TextButton(onClick = {
                    confirmingDelete = false
                    selectedIds.forEach(onDelete)
                    stopSelecting()
                }) {
                    Text(stringResource(R.string.delete))
                }
            },
            dismissButton = {
                TextButton(onClick = { confirmingDelete = false }) {
                    Text(stringResource(R.string.cancel))
                }
            },
        )
    }
}

@Composable
private fun GalleryHeader(
    state: CaptureListState<ImageBitmap>,
    onBack: (() -> Unit)?,
    selecting: Boolean,
    selectedCount: Int,
    canDelete: Boolean,
    onRefresh: () -> Unit,
    onSelect: () -> Unit,
    onDelete: () -> Unit,
    onCancel: () -> Unit,
) {
    Row(
        verticalAlignment = Alignment.CenterVertically,
        modifier =
            Modifier
                .fillMaxWidth()
                .padding(start = if (onBack == null || selecting) 20.dp else 4.dp, end = 8.dp, top = 8.dp, bottom = 4.dp),
    ) {
        if (selecting) {
            Text(
                text = stringResource(R.string.gallery_selected, selectedCount),
                style = MaterialTheme.typography.titleLarge,
                fontWeight = FontWeight.Bold,
                modifier = Modifier.weight(1f),
            )
            val deletable = canDelete && selectedCount > 0
            TextButton(onClick = onDelete, enabled = deletable) {
                Text(stringResource(R.string.delete), color = if (deletable) MaterialTheme.colorScheme.error else Color.Unspecified)
            }
            TextButton(onClick = onCancel) {
                Text(stringResource(R.string.cancel), fontWeight = FontWeight.Bold)
            }
        } else {
            if (onBack != null) {
                IconButton(onClick = onBack) {
                    Icon(painterResource(R.drawable.ic_arrow_back), contentDescription = stringResource(R.string.gallery_back))
                }
            }
            Text(
                text = stringResource(R.string.destination_gallery),
                style = MaterialTheme.typography.titleLarge,
                fontWeight = FontWeight.Bold,
            )
            Spacer(modifier = Modifier.width(8.dp))
            Text(
                text = itemCountText(state),
                style = MaterialTheme.typography.bodyMedium,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
                modifier = Modifier.weight(1f),
            )
            IconButton(onClick = onRefresh, enabled = !state.loading) {
                Icon(painterResource(R.drawable.ic_refresh), contentDescription = stringResource(R.string.gallery_refresh))
            }
            TextButton(onClick = onSelect, enabled = canDelete && !state.items.isNullOrEmpty()) {
                Text(stringResource(R.string.gallery_select), fontWeight = FontWeight.Bold)
            }
        }
    }
}

@Composable
private fun itemCountText(state: CaptureListState<ImageBitmap>): String {
    val items = state.items
    return when {
        items == null && state.loading -> stringResource(R.string.captures_loading)
        items == null -> ""
        else -> pluralStringResource(R.plurals.gallery_items, items.size, items.size)
    }
}

@Composable
private fun emptyListText(state: CaptureListState<ImageBitmap>): String =
    when {
        state.loading -> stringResource(R.string.captures_loading)
        state.items == null -> stringResource(R.string.captures_not_loaded)
        else -> stringResource(R.string.captures_none)
    }

@Composable
private fun listNoticeText(notice: CaptureListNotice): String =
    when (notice.kind) {
        CaptureListNoticeKind.LOAD_FAILED -> {
            stringResource(R.string.notice_captures_load_failed, notice.detail)
        }

        CaptureListNoticeKind.DELETE_FAILED -> {
            stringResource(R.string.notice_delete_failed, notice.captureId.orEmpty(), notice.detail)
        }

        CaptureListNoticeKind.ALREADY_DELETED -> {
            stringResource(R.string.notice_already_deleted, notice.captureId.orEmpty())
        }
    }

@Composable
private fun CaptureCard(
    item: CaptureListItem<ImageBitmap>,
    selecting: Boolean,
    selected: Boolean,
    onToggle: () -> Unit,
) {
    val colors = MaterialTheme.colorScheme
    val toggle =
        if (selecting) {
            Modifier.toggleable(value = selected, enabled = !item.deleting, role = Role.Checkbox, onValueChange = { onToggle() })
        } else {
            Modifier
        }
    Surface(
        shape = RoundedCornerShape(16.dp),
        color = colors.surfaceContainer,
        border = if (selected) BorderStroke(2.dp, colors.primary) else BorderStroke(1.dp, colors.outlineVariant),
        modifier =
            Modifier
                .fillMaxWidth()
                .alpha(if (item.deleting) DELETING_ALPHA else 1f)
                .then(toggle),
    ) {
        Column {
            Box {
                Row(modifier = Modifier.background(colors.outline)) {
                    ThumbnailImage(
                        thumbnail = item.left,
                        contentDescription = stringResource(R.string.side_left),
                        modifier =
                            Modifier
                                .weight(1f)
                                .aspectRatio(THUMBNAIL_ASPECT_RATIO),
                    )
                    Spacer(modifier = Modifier.width(1.dp))
                    ThumbnailImage(
                        thumbnail = item.right,
                        contentDescription = stringResource(R.string.side_right),
                        modifier =
                            Modifier
                                .weight(1f)
                                .aspectRatio(THUMBNAIL_ASPECT_RATIO),
                    )
                }
                CaptureBadge(item.summary)
                if (selecting) {
                    SelectionMark(selected, Modifier.align(Alignment.TopEnd).padding(10.dp))
                }
            }
            CaptureCaption(item)
        }
    }
}

@Composable
private fun CaptureCaption(item: CaptureListItem<ImageBitmap>) {
    val summary = item.summary
    val warnings =
        listOfNotNull(
            stringResource(R.string.deleting).takeIf { item.deleting },
            stringResource(incompleteText(summary.kind)).takeIf { !summary.complete },
            stringResource(R.string.capture_sync_warning).takeIf { summary.syncWarning == true },
        )
    Column(modifier = Modifier.padding(horizontal = 16.dp, vertical = 12.dp)) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Text(
                text = captureTime(summary.id)?.let(::formatCaptureTime).orEmpty(),
                style = MaterialTheme.typography.titleMedium,
                fontWeight = FontWeight.Bold,
                modifier = Modifier.weight(1f),
            )
            Text(
                text = summary.id,
                style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
            )
        }
        if (warnings.isNotEmpty()) {
            Text(
                text = warnings.joinToString(" · "),
                style = MaterialTheme.typography.bodySmall,
                color = if (item.deleting) MaterialTheme.colorScheme.onSurfaceVariant else WarningAmber,
                modifier = Modifier.padding(top = 4.dp),
            )
        }
    }
}

@Composable
private fun CaptureBadge(summary: CaptureSummary) {
    val duration = summary.durationS
    Row(
        verticalAlignment = Alignment.CenterVertically,
        modifier =
            Modifier
                .padding(10.dp)
                .background(Color.Black.copy(alpha = 0.55f), RoundedCornerShape(6.dp))
                .padding(horizontal = 8.dp, vertical = 3.dp),
    ) {
        if (summary.kind == CaptureKind.VIDEO) {
            Icon(
                painter = painterResource(R.drawable.ic_video),
                contentDescription = null,
                tint = Color.White,
                modifier = Modifier.size(14.dp),
            )
            Spacer(modifier = Modifier.width(4.dp))
        }
        Text(
            text =
                when {
                    summary.kind == CaptureKind.PHOTO -> stringResource(R.string.capture_badge)
                    duration == null -> stringResource(R.string.capture_badge_video)
                    else -> stringResource(R.string.capture_badge_video_duration, formatDuration(duration))
                },
            style = MaterialTheme.typography.labelMedium,
            fontWeight = FontWeight.Bold,
            color = Color.White,
        )
    }
}

private fun incompleteText(kind: CaptureKind): Int =
    when (kind) {
        CaptureKind.PHOTO -> R.string.capture_incomplete
        CaptureKind.VIDEO -> R.string.capture_incomplete_video
    }

@Composable
private fun SelectionMark(
    selected: Boolean,
    modifier: Modifier,
) {
    val colors = MaterialTheme.colorScheme
    Box(
        contentAlignment = Alignment.Center,
        modifier =
            modifier
                .size(26.dp)
                .background(if (selected) colors.primary else Color.Black.copy(alpha = 0.35f), CircleShape)
                .border(2.dp, if (selected) colors.primary else Color.White, CircleShape),
    ) {
        if (selected) {
            Icon(
                painter = painterResource(R.drawable.ic_check),
                contentDescription = null,
                tint = colors.onPrimary,
                modifier = Modifier.size(16.dp),
            )
        }
    }
}

@Preview
@Preview(widthDp = 800, heightDp = 360)
@Composable
private fun CaptureListScreenPreview() {
    Pivr180Theme {
        Surface {
            BoxWithConstraints {
                CaptureListScreen(
                    state =
                        CaptureListState(
                            items =
                                listOf(
                                    CaptureListItem(
                                        CaptureSummary("20261128-155947-000", CaptureKind.PHOTO, complete = true, syncWarning = true),
                                    ),
                                    CaptureListItem(
                                        CaptureSummary(
                                            "20261128-160312-000",
                                            CaptureKind.VIDEO,
                                            complete = true,
                                            syncWarning = false,
                                            durationS = 83.4,
                                        ),
                                    ),
                                    CaptureListItem(
                                        CaptureSummary("20261128-154506-000", CaptureKind.PHOTO, complete = false, syncWarning = null),
                                        right = Thumbnail.Unavailable("capture_not_found: no right image"),
                                        deleting = true,
                                    ),
                                    CaptureListItem(
                                        CaptureSummary("20261127-102228-000", CaptureKind.PHOTO, complete = true, syncWarning = false),
                                    ),
                                ),
                            notice = CaptureListNotice(CaptureListNoticeKind.DELETE_FAILED, "20261128-154506-000", "internal_error: busy"),
                        ),
                    onRefresh = {},
                    onVisibleCapturesChanged = {},
                    onDelete = {},
                    onDismissNotice = {},
                    landscape = isLandscape(maxWidth.value, maxHeight.value),
                )
            }
        }
    }
}

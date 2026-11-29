package io.github.haruto17.pivr180.ui

import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.IntrinsicSize
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.selection.selectable
import androidx.compose.foundation.selection.selectableGroup
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.ImageBitmap
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import io.github.haruto17.pivr180.R
import io.github.haruto17.pivr180.capture.Thumbnail

internal const val THUMBNAIL_ASPECT_RATIO = 4f / 3f
internal const val DISABLED_ALPHA = 0.38f

@Composable
internal fun ThumbnailImage(
    thumbnail: Thumbnail<ImageBitmap>,
    contentDescription: String,
    modifier: Modifier = Modifier,
    showText: Boolean = true,
) {
    Box(modifier = modifier.background(Color.Black), contentAlignment = Alignment.Center) {
        when (thumbnail) {
            Thumbnail.Loading -> {
                if (showText) {
                    Text(
                        text = stringResource(R.string.thumbnail_loading),
                        style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                    )
                }
            }

            is Thumbnail.Unavailable -> {
                if (showText) {
                    Text(
                        text = stringResource(R.string.thumbnail_unavailable, thumbnail.detail),
                        textAlign = TextAlign.Center,
                        style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                        modifier = Modifier.padding(8.dp),
                    )
                }
            }

            is Thumbnail.Loaded -> {
                Image(
                    bitmap = thumbnail.image,
                    contentDescription = contentDescription,
                    contentScale = ContentScale.Crop,
                    modifier = Modifier.fillMaxSize(),
                )
            }
        }
    }
}

@Composable
internal fun SegmentedControl(
    options: List<String>,
    selected: Int?,
    onSelect: (Int) -> Unit,
    modifier: Modifier = Modifier,
    enabled: (Int) -> Boolean = { true },
    fill: Boolean = true,
    vertical: Boolean = false,
) {
    val colors = MaterialTheme.colorScheme
    val container =
        modifier
            .selectableGroup()
            .clip(RoundedCornerShape(14.dp))
            .background(colors.surfaceContainer)
            .border(1.dp, colors.outline, RoundedCornerShape(14.dp))
            .padding(4.dp)
    if (vertical) {
        Column(modifier = container.width(IntrinsicSize.Max)) {
            options.forEachIndexed { index, option ->
                Segment(option, index == selected, enabled(index), { onSelect(index) }, Modifier.fillMaxWidth())
            }
        }
    } else {
        Row(modifier = container) {
            options.forEachIndexed { index, option ->
                Segment(option, index == selected, enabled(index), { onSelect(index) }, if (fill) Modifier.weight(1f) else Modifier)
            }
        }
    }
}

@Composable
private fun Segment(
    option: String,
    selected: Boolean,
    enabled: Boolean,
    onSelect: () -> Unit,
    modifier: Modifier,
) {
    val colors = MaterialTheme.colorScheme
    Box(
        contentAlignment = Alignment.Center,
        modifier =
            modifier
                .clip(RoundedCornerShape(10.dp))
                .background(if (selected) colors.onSurface else Color.Transparent)
                .selectable(selected = selected, enabled = enabled, role = Role.Tab, onClick = onSelect)
                .alpha(if (enabled) 1f else DISABLED_ALPHA)
                .padding(horizontal = 20.dp, vertical = 10.dp),
    ) {
        Text(
            text = option,
            style = MaterialTheme.typography.titleSmall,
            fontWeight = FontWeight.Bold,
            color = if (selected) colors.surface else colors.onSurfaceVariant,
        )
    }
}

@Composable
internal fun NoticeBanner(
    text: String,
    onDismiss: (() -> Unit)?,
    modifier: Modifier = Modifier,
) {
    Row(
        verticalAlignment = Alignment.CenterVertically,
        modifier =
            modifier
                .fillMaxWidth()
                .clip(RoundedCornerShape(12.dp))
                .background(MaterialTheme.colorScheme.errorContainer)
                .padding(start = 12.dp, end = if (onDismiss == null) 12.dp else 0.dp),
    ) {
        Text(
            text = text,
            style = MaterialTheme.typography.bodySmall,
            color = MaterialTheme.colorScheme.onErrorContainer,
            modifier =
                Modifier
                    .weight(1f)
                    .padding(vertical = 10.dp),
        )
        if (onDismiss != null) {
            IconButton(onClick = onDismiss, modifier = Modifier.size(40.dp)) {
                Icon(
                    painter = painterResource(R.drawable.ic_close),
                    contentDescription = stringResource(R.string.dismiss),
                    tint = MaterialTheme.colorScheme.onErrorContainer,
                    modifier = Modifier.size(18.dp),
                )
            }
        }
    }
}

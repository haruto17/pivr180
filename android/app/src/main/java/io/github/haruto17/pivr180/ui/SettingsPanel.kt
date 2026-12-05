package io.github.haruto17.pivr180.ui

import androidx.annotation.StringRes
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Slider
import androidx.compose.material3.SliderDefaults
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.tooling.preview.Preview
import androidx.compose.ui.unit.dp
import io.github.haruto17.pivr180.R
import io.github.haruto17.pivr180.capture.SaveResult
import io.github.haruto17.pivr180.capture.SettingsState
import io.github.haruto17.pivr180.capture.UnavailableReason
import io.github.haruto17.pivr180.protocol.CameraSettings
import io.github.haruto17.pivr180.protocol.ExposureMode
import io.github.haruto17.pivr180.protocol.WhiteBalance
import io.github.haruto17.pivr180.ui.theme.Pivr180Theme
import kotlin.math.roundToInt

internal enum class SettingTab(
    @param:StringRes val title: Int,
    @param:StringRes val shortTitle: Int,
) {
    EXPOSURE(R.string.setting_exposure, R.string.setting_exposure),
    WHITE_BALANCE(R.string.setting_white_balance, R.string.setting_white_balance_short),
    CONTRAST(R.string.setting_contrast, R.string.setting_contrast),
}

@Composable
internal fun SettingsPanel(
    state: SettingsState,
    tab: SettingTab,
    onSelectTab: (SettingTab) -> Unit,
    onLoad: () -> Unit,
    onChange: (CameraSettings) -> Unit,
    modifier: Modifier = Modifier,
    landscape: Boolean = false,
    enabled: Boolean = true,
) {
    val settings = (state as? SettingsState.Loaded)?.settings
    Column(modifier = modifier, verticalArrangement = Arrangement.spacedBy(12.dp)) {
        if (landscape) {
            SettingCards(settings, tab, onSelectTab, shortTitles = true)
            Surface(
                shape = RoundedCornerShape(16.dp),
                color = MaterialTheme.colorScheme.surfaceContainerLow,
                border = BorderStroke(1.dp, MaterialTheme.colorScheme.outline),
                modifier =
                    Modifier
                        .fillMaxWidth()
                        .weight(1f),
            ) {
                Column(
                    verticalArrangement = Arrangement.spacedBy(12.dp),
                    modifier =
                        Modifier
                            .verticalScroll(rememberScrollState())
                            .padding(16.dp),
                ) {
                    SettingContent(state, tab, onLoad, onChange, enabled)
                }
            }
        } else {
            SettingContent(state, tab, onLoad, onChange, enabled)
            SettingCards(settings, tab, onSelectTab, shortTitles = false)
        }
    }
}

@Composable
private fun SettingContent(
    state: SettingsState,
    tab: SettingTab,
    onLoad: () -> Unit,
    onChange: (CameraSettings) -> Unit,
    enabled: Boolean,
) {
    when (state) {
        SettingsState.NotLoaded, SettingsState.Loading -> {
            PanelMessage(stringResource(R.string.settings_loading))
        }

        is SettingsState.Unavailable -> {
            Row(verticalAlignment = Alignment.CenterVertically) {
                PanelMessage(
                    text = stringResource(unavailableText(state.reason), state.detail),
                    error = true,
                    modifier = Modifier.weight(1f),
                )
                TextButton(onClick = onLoad) {
                    Text(stringResource(R.string.settings_reload), fontWeight = FontWeight.Bold)
                }
            }
        }

        is SettingsState.Loaded -> {
            when (tab) {
                SettingTab.EXPOSURE -> {
                    ExposurePanel(state.settings, enabled, onChange)
                }

                SettingTab.WHITE_BALANCE -> {
                    WhiteBalancePanel(
                        state.settings.whiteBalance,
                        enabled,
                    ) { onChange(state.settings.copy(whiteBalance = it)) }
                }

                SettingTab.CONTRAST -> {
                    ContrastPanel(state.settings.contrast, enabled) { onChange(state.settings.copy(contrast = it)) }
                }
            }
            if (!enabled) {
                PanelMessage(stringResource(R.string.settings_locked_recording))
            }
            val result = state.result
            if (result is SaveResult.Failed) {
                PanelMessage(stringResource(R.string.settings_save_failed, result.detail), error = true)
            }
        }
    }
}

@Composable
private fun SettingCards(
    settings: CameraSettings?,
    tab: SettingTab,
    onSelectTab: (SettingTab) -> Unit,
    shortTitles: Boolean,
) {
    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        SettingTab.entries.forEach {
            SettingCard(
                title = stringResource(if (shortTitles) it.shortTitle else it.title),
                value = settings?.let { loaded -> cardValue(it, loaded) } ?: stringResource(R.string.setting_unknown),
                selected = it == tab,
                onClick = { onSelectTab(it) },
                modifier = Modifier.weight(1f),
            )
        }
    }
}

@Composable
private fun PanelMessage(
    text: String,
    modifier: Modifier = Modifier,
    error: Boolean = false,
) {
    Text(
        text = text,
        style = MaterialTheme.typography.bodySmall,
        color = if (error) MaterialTheme.colorScheme.error else MaterialTheme.colorScheme.onSurfaceVariant,
        modifier = modifier.padding(vertical = 8.dp),
    )
}

private fun unavailableText(reason: UnavailableReason): Int =
    when (reason) {
        UnavailableReason.LOAD_FAILED -> R.string.settings_load_failed
        UnavailableReason.SAVE_UNCONFIRMED -> R.string.settings_save_unconfirmed
    }

@Composable
private fun cardValue(
    tab: SettingTab,
    settings: CameraSettings,
): String =
    when (tab) {
        SettingTab.EXPOSURE -> {
            when (settings.exposureMode) {
                ExposureMode.AUTO -> stringResource(R.string.exposure_card_auto, SettingValues.exposureValueLabel(settings.exposureValue))
                ExposureMode.MANUAL -> SettingValues.manualExposureLabel(settings.exposureTimeUs, settings.analogueGain)
            }
        }

        SettingTab.WHITE_BALANCE -> {
            stringResource(whiteBalanceText(settings.whiteBalance))
        }

        SettingTab.CONTRAST -> {
            SettingValues.contrastLabel(settings.contrast)
        }
    }

@Composable
private fun SettingCard(
    title: String,
    value: String,
    selected: Boolean,
    onClick: () -> Unit,
    modifier: Modifier,
) {
    val colors = MaterialTheme.colorScheme
    Surface(
        onClick = onClick,
        shape = RoundedCornerShape(14.dp),
        color = if (selected) colors.primaryContainer else colors.surfaceContainer,
        border = if (selected) BorderStroke(1.5.dp, colors.primary) else BorderStroke(1.dp, colors.outline),
        modifier = modifier,
    ) {
        Column(
            horizontalAlignment = Alignment.CenterHorizontally,
            modifier = Modifier.padding(horizontal = 8.dp, vertical = 10.dp),
        ) {
            Text(
                text = title,
                style = MaterialTheme.typography.labelMedium,
                color = if (selected) colors.primary else colors.onSurfaceVariant,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis,
            )
            Text(
                text = value,
                style = MaterialTheme.typography.titleSmall,
                fontWeight = FontWeight.Bold,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis,
            )
        }
    }
}

@Composable
private fun ExposurePanel(
    settings: CameraSettings,
    enabled: Boolean,
    onChange: (CameraSettings) -> Unit,
) {
    Column(verticalArrangement = Arrangement.spacedBy(12.dp)) {
        SegmentedControl(
            options = ExposureMode.entries.map { stringResource(exposureModeText(it)) },
            selected = settings.exposureMode.ordinal,
            onSelect = { onChange(settings.copy(exposureMode = ExposureMode.entries[it])) },
            modifier = Modifier.fillMaxWidth(),
            enabled = { enabled },
        )
        when (settings.exposureMode) {
            ExposureMode.AUTO -> {
                StepperSlider(
                    label = stringResource(R.string.exposure_compensation),
                    unit = stringResource(R.string.unit_ev),
                    value = settings.exposureValue,
                    range = SettingValues.exposureValueRange,
                    valueText = SettingValues::exposureValueLabel,
                    middleText = "0",
                    enabled = enabled,
                ) { onChange(settings.copy(exposureValue = it)) }
            }

            ExposureMode.MANUAL -> {
                IndexSlider(
                    label = stringResource(R.string.shutter_speed),
                    stepTexts = ExposureSteps.exposureTimesUs.map(ExposureSteps::shutterLabel),
                    currentText = ExposureSteps.shutterLabel(settings.exposureTimeUs),
                    index = ExposureSteps.nearestExposureTimeIndex(settings.exposureTimeUs),
                    enabled = enabled,
                ) { onChange(settings.copy(exposureTimeUs = ExposureSteps.exposureTimesUs[it])) }
                IndexSlider(
                    label = stringResource(R.string.iso),
                    stepTexts = ExposureSteps.isoSpeeds.map(Int::toString),
                    currentText = ExposureSteps.iso(settings.analogueGain).toString(),
                    index = ExposureSteps.nearestAnalogueGainIndex(settings.analogueGain),
                    enabled = enabled,
                ) { onChange(settings.copy(analogueGain = ExposureSteps.analogueGains[it])) }
            }
        }
    }
}

private fun exposureModeText(mode: ExposureMode): Int =
    when (mode) {
        ExposureMode.AUTO -> R.string.exposure_mode_auto
        ExposureMode.MANUAL -> R.string.exposure_mode_manual
    }

@Composable
private fun ContrastPanel(
    contrast: Double,
    enabled: Boolean,
    onChange: (Double) -> Unit,
) {
    StepperSlider(
        label = stringResource(R.string.setting_contrast),
        unit = null,
        value = contrast,
        range = SettingValues.contrastRange,
        valueText = SettingValues::contrastLabel,
        middleText = SettingValues.contrastLabel((SettingValues.contrastRange.start + SettingValues.contrastRange.endInclusive) / 2),
        enabled = enabled,
        onChange = onChange,
    )
}

@Composable
private fun WhiteBalancePanel(
    selected: WhiteBalance,
    enabled: Boolean,
    onSelect: (WhiteBalance) -> Unit,
) {
    val colors = MaterialTheme.colorScheme
    Row(
        horizontalArrangement = Arrangement.spacedBy(8.dp),
        modifier =
            Modifier
                .horizontalScroll(rememberScrollState())
                .alpha(if (enabled) 1f else DISABLED_ALPHA),
    ) {
        WhiteBalance.entries.forEach {
            val isSelected = it == selected
            Surface(
                onClick = { onSelect(it) },
                enabled = enabled,
                shape = CircleShape,
                color = if (isSelected) colors.primaryContainer else colors.surfaceContainer,
                border = if (isSelected) BorderStroke(1.5.dp, colors.primary) else BorderStroke(1.dp, colors.outline),
            ) {
                Text(
                    text = stringResource(whiteBalanceText(it)),
                    style = MaterialTheme.typography.labelLarge,
                    fontWeight = if (isSelected) FontWeight.Bold else FontWeight.Normal,
                    color = if (isSelected) colors.primary else colors.onSurface,
                    modifier = Modifier.padding(horizontal = 16.dp, vertical = 10.dp),
                )
            }
        }
    }
}

private fun whiteBalanceText(whiteBalance: WhiteBalance): Int =
    when (whiteBalance) {
        WhiteBalance.AUTO -> R.string.white_balance_auto
        WhiteBalance.INCANDESCENT -> R.string.white_balance_incandescent
        WhiteBalance.TUNGSTEN -> R.string.white_balance_tungsten
        WhiteBalance.FLUORESCENT -> R.string.white_balance_fluorescent
        WhiteBalance.INDOOR -> R.string.white_balance_indoor
        WhiteBalance.DAYLIGHT -> R.string.white_balance_daylight
        WhiteBalance.CLOUDY -> R.string.white_balance_cloudy
    }

@Composable
private fun StepperSlider(
    label: String,
    unit: String?,
    value: Double,
    range: ClosedFloatingPointRange<Double>,
    valueText: (Double) -> String,
    middleText: String,
    enabled: Boolean,
    onChange: (Double) -> Unit,
) {
    // Not sent on every move: each set_settings makes the Pi apply the controls and save them to its SD card.
    var dragging by remember { mutableStateOf<Float?>(null) }
    val shown = dragging?.let { SettingValues.toStep(it.toDouble()) } ?: value
    Column {
        Row(verticalAlignment = Alignment.CenterVertically) {
            StepButton(R.drawable.ic_minus, R.string.decrease, enabled = enabled && value > range.start) {
                onChange(SettingValues.stepped(value, -1, range))
            }
            Column(horizontalAlignment = Alignment.CenterHorizontally, modifier = Modifier.weight(1f)) {
                Text(label, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                Row(verticalAlignment = Alignment.Bottom) {
                    Text(valueText(shown), style = MaterialTheme.typography.headlineSmall, fontWeight = FontWeight.Bold)
                    if (unit != null) {
                        Spacer(modifier = Modifier.width(4.dp))
                        Text(
                            text = unit,
                            style = MaterialTheme.typography.bodyMedium,
                            color = MaterialTheme.colorScheme.onSurfaceVariant,
                            modifier = Modifier.padding(bottom = 2.dp),
                        )
                    }
                }
            }
            StepButton(R.drawable.ic_plus, R.string.increase, enabled = enabled && value < range.endInclusive) {
                onChange(SettingValues.stepped(value, 1, range))
            }
        }
        Slider(
            value = dragging ?: value.toFloat(),
            onValueChange = { dragging = it },
            onValueChangeFinished = {
                dragging?.let { onChange(SettingValues.toStep(it.toDouble())) }
                dragging = null
            },
            valueRange = range.start.toFloat()..range.endInclusive.toFloat(),
            enabled = enabled,
            steps = SettingValues.sliderSteps(range),
            colors = sliderColors(),
        )
        Row {
            RangeLabel(valueText(range.start))
            Spacer(modifier = Modifier.weight(1f))
            RangeLabel(middleText)
            Spacer(modifier = Modifier.weight(1f))
            RangeLabel(valueText(range.endInclusive))
        }
    }
}

@Composable
private fun RangeLabel(text: String) {
    Text(text, style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
}

@Composable
private fun StepButton(
    icon: Int,
    @StringRes description: Int,
    enabled: Boolean,
    onClick: () -> Unit,
) {
    Surface(
        onClick = onClick,
        enabled = enabled,
        shape = RoundedCornerShape(12.dp),
        color = MaterialTheme.colorScheme.surfaceContainerHigh,
        border = BorderStroke(1.dp, MaterialTheme.colorScheme.outline),
        modifier = Modifier.size(52.dp),
    ) {
        Icon(
            painter = painterResource(icon),
            contentDescription = stringResource(description),
            tint = if (enabled) MaterialTheme.colorScheme.onSurface else MaterialTheme.colorScheme.outline,
            modifier = Modifier.padding(14.dp),
        )
    }
}

@Composable
private fun IndexSlider(
    label: String,
    stepTexts: List<String>,
    currentText: String,
    index: Int,
    enabled: Boolean,
    onChange: (Int) -> Unit,
) {
    // Not sent on every move, for the same reason as StepperSlider.
    var dragging by remember { mutableStateOf<Float?>(null) }
    val shown = dragging?.let { stepTexts[it.roundToInt()] } ?: currentText
    Column {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Text(
                text = label,
                style = MaterialTheme.typography.bodyMedium,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
                modifier = Modifier.weight(1f),
            )
            Text(shown, style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.Bold)
        }
        Slider(
            value = dragging ?: index.toFloat(),
            onValueChange = { dragging = it },
            onValueChangeFinished = {
                dragging?.let { onChange(it.roundToInt()) }
                dragging = null
            },
            valueRange = 0f..stepTexts.lastIndex.toFloat(),
            enabled = enabled,
            steps = stepTexts.size - 2,
            colors = sliderColors(),
        )
        Row {
            RangeLabel(stepTexts.first())
            Spacer(modifier = Modifier.weight(1f))
            RangeLabel(stepTexts.last())
        }
    }
}

@Composable
private fun sliderColors() =
    SliderDefaults.colors(
        thumbColor = MaterialTheme.colorScheme.primary,
        activeTrackColor = MaterialTheme.colorScheme.primary,
        inactiveTrackColor = MaterialTheme.colorScheme.surfaceContainerHighest,
        activeTickColor = Color.Transparent,
        inactiveTickColor = Color.Transparent,
    )

@Preview
@Composable
private fun SettingsPanelPreview() {
    Pivr180Theme {
        Surface {
            SettingsPanel(
                state =
                    SettingsState.Loaded(
                        CameraSettings(0.0, WhiteBalance.DAYLIGHT, 1.0, ExposureMode.AUTO, 4000, 4.0),
                        result = SaveResult.Failed("cameras_not_ready: cameras are not ready"),
                    ),
                tab = SettingTab.EXPOSURE,
                onSelectTab = {},
                onLoad = {},
                onChange = {},
                modifier = Modifier.padding(16.dp),
            )
        }
    }
}

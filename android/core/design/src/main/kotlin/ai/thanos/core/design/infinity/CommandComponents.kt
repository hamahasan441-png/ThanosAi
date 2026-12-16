package ai.thanos.core.design.infinity

import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clipToBounds
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.PathEffect
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.drawscope.clipRect
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import kotlin.math.abs
import kotlin.math.max
import kotlin.math.min
import kotlin.math.roundToInt

// WP4: Command Desk cards and report charts. Every number shown comes from a
// stored immutable report DTO; these composables compute nothing but layout.

private val cardShape = RoundedCornerShape(CommandDimens.radius)

@Composable
private fun CommandCard(modifier: Modifier = Modifier, accent: Color? = null, content: @Composable () -> Unit) {
    val c = Infinity.colors
    Column(
        modifier
            .fillMaxWidth()
            .background(c.panelRaised, cardShape)
            .border(1.dp, accent?.copy(alpha = 0.6f) ?: c.line, cardShape)
            .padding(CommandDimens.cardPadding),
        verticalArrangement = Arrangement.spacedBy(Infinity.spacing.xs),
    ) { content() }
}

/** Big number + label + caveat. The caveat is never hidden. */
@Composable
fun MetricCard(
    label: String,
    value: String,
    caveat: String,
    modifier: Modifier = Modifier,
    color: Color? = null,
) {
    val c = Infinity.colors
    CommandCard(modifier.semantics(mergeDescendants = true) { contentDescription = "$label: $value. $caveat" }) {
        Text(value, style = MetricStyle, color = color ?: c.text)
        Text(label, style = MaterialTheme.typography.labelSmall, color = c.textMuted)
        if (caveat.isNotBlank()) Text(caveat, style = MaterialTheme.typography.bodySmall, color = c.textMuted)
    }
}

enum class VerdictTone { Robust, Rejected, Neutral }

/**
 * Result card. Robust and rejected results get the same size, place and weight;
 * only the tone colour differs. NOT LIVE is always printed.
 */
@Composable
fun ResultCard(
    symbol: String,
    timeframe: String,
    window: String,
    verdict: String,
    maxDrawdown: String,
    winRate: String,
    trades: String,
    tone: VerdictTone,
    onClick: (() -> Unit)? = null,
    modifier: Modifier = Modifier,
) {
    val c = Infinity.colors
    val accent = when (tone) {
        VerdictTone.Robust -> c.emerald
        VerdictTone.Rejected -> c.red
        VerdictTone.Neutral -> c.textMuted
    }
    CommandCard(
        modifier = (if (onClick != null) modifier.clickable(onClick = onClick) else modifier)
            .heightIn(min = 148.dp)
            .testTag("result-card-$symbol-$timeframe-$window")
            .semantics(mergeDescendants = true) {
                contentDescription = "$symbol $timeframe $window: $verdict. NOT LIVE. " +
                    "Max drawdown $maxDrawdown, win rate $winRate, $trades trades."
            },
    ) {
        Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(Infinity.spacing.s)) {
            Text("$symbol $timeframe", style = MaterialTheme.typography.titleMedium, color = c.text, modifier = Modifier.weight(1f))
            StatusChip(verdict, accent)
        }
        Text(window, style = MaterialTheme.typography.labelSmall, color = c.textMuted)
        Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(Infinity.spacing.m)) {
            SmallStat("Max DD", maxDrawdown, accent)
            SmallStat("Win rate", winRate, c.text)
            SmallStat("Trades", trades, c.text)
        }
        Text("NOT LIVE · historical simulation only", style = MaterialTheme.typography.labelSmall, color = c.amber)
        if (onClick != null) Text("Open report", style = MaterialTheme.typography.labelMedium, color = c.cyan)
    }
}

@Composable
private fun SmallStat(label: String, value: String, color: Color) {
    val c = Infinity.colors
    Column {
        Text(value, style = MaterialTheme.typography.titleMedium.copy(fontFamily = FontFamily.Monospace, fontFeatureSettings = "tnum"), color = color)
        Text(label, style = MaterialTheme.typography.labelSmall, color = c.textMuted)
    }
}

@Composable
fun InstrumentCard(
    symbol: String,
    name: String,
    source: String,
    quality: String,
    modifier: Modifier = Modifier,
) {
    val c = Infinity.colors
    CommandCard(modifier.semantics(mergeDescendants = true) {}) {
        Text(symbol, style = MaterialTheme.typography.titleMedium, color = c.text)
        Text(name, style = MaterialTheme.typography.bodySmall, color = c.textMuted)
        Text("Best source: $source", style = MaterialTheme.typography.bodySmall, color = c.text)
        StatusChip(quality, if (quality == "accepted" || quality == "pass") c.emerald else c.amber)
    }
}

/** Progress + stage for one running job. Determinate when [fraction] is known. */
@Composable
fun JobCard(
    title: String,
    stage: String,
    detail: String,
    state: String,
    fraction: Float?,
    modifier: Modifier = Modifier,
) {
    val c = Infinity.colors
    val color = when (state) {
        "done", "completed", "complete" -> c.emerald
        "failed", "error", "data_partial" -> c.red
        else -> c.cyan
    }
    CommandCard(modifier.testTag("job-card").semantics(mergeDescendants = true) {
        contentDescription = "$title: $state, stage $stage. $detail"
    }) {
        Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
            Text(title, style = MaterialTheme.typography.titleMedium, color = c.text, modifier = Modifier.weight(1f))
            StatusChip(state, color, pulsing = state !in setOf("done", "completed", "complete", "failed", "error", "data_partial"))
        }
        Text("Stage: $stage", style = MaterialTheme.typography.bodySmall, color = c.text)
        if (fraction != null) {
            val f = fraction.coerceIn(0f, 1f)
            Canvas(Modifier.fillMaxWidth().height(6.dp).semantics { contentDescription = "Progress ${(f * 100).toInt()} percent" }) {
                drawRect(c.line, size = size)
                drawRect(color, size = Size(size.width * f, size.height))
            }
        }
        if (detail.isNotBlank()) Text(detail, style = MaterialTheme.typography.bodySmall, color = c.textMuted, maxLines = 3, overflow = TextOverflow.Ellipsis)
    }
}

// ------------------------------------------------------------------- charts
private fun fmtAxis(v: Double): String = when {
    v == 0.0 -> "0"
    abs(v) >= 1000 -> String.format(java.util.Locale.ROOT, "%.0f", v)
    abs(v) >= 0.01 -> String.format(java.util.Locale.ROOT, "%.3f", v)
    else -> String.format(java.util.Locale.ROOT, "%.2e", v)
}

/**
 * Interactive, animated equity curve. The reveal uses the caller's reduced-motion-aware
 * progress; tapping the plot selects the nearest stored sample without inventing values.
 */
@Composable
fun EquityChart(
    points: List<Pair<Int, Double>>,
    modifier: Modifier = Modifier,
    progress: Float = 1f,
) {
    val c = Infinity.colors
    var selectedIndex by remember(points) { mutableIntStateOf(points.lastIndex.coerceAtLeast(0)) }
    var zoom by remember(points) { mutableFloatStateOf(1f) }
    val lo = points.minOfOrNull { it.second } ?: 0.0
    val hi = points.maxOfOrNull { it.second } ?: 1.0
    val latest = points.lastOrNull()?.second
    val selected = points.getOrNull(selectedIndex.coerceIn(0, points.lastIndex.coerceAtLeast(0)))
    val description = if (points.isEmpty()) "Equity curve: no points"
    else "Equity curve: ${points.size} stored points, low ${fmtAxis(lo)}, high ${fmtAxis(hi)}, latest ${fmtAxis(points.last().second)}"
    Column(modifier) {
        Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
            Text("EQUITY CURVE", style = MaterialTheme.typography.titleSmall, color = c.cyan, modifier = Modifier.weight(1f))
            TextButton(onClick = { zoom = (zoom / 1.25f).coerceAtLeast(1f) }, enabled = zoom > 1f) { Text("−") }
            Text("${(zoom * 10f).roundToInt() / 10f}×", style = MaterialTheme.typography.labelSmall, color = c.textMuted)
            TextButton(onClick = { zoom = (zoom * 1.25f).coerceAtMost(4f) }, enabled = zoom < 4f) { Text("+") }
            TextButton(onClick = { zoom = 1f; selectedIndex = points.lastIndex.coerceAtLeast(0) }, enabled = zoom > 1f) { Text("Reset") }
        }
        Canvas(
            Modifier.fillMaxWidth()
                .height(218.dp)
                .clipToBounds()
                .pointerInput(points, zoom) {
                    detectTapGestures { tap ->
                        if (points.isNotEmpty() && size.width > 0) {
                            val centered = (tap.x - size.width / 2f) / zoom + size.width / 2f
                            selectedIndex = ((centered / size.width) * (points.size - 1))
                                .roundToInt().coerceIn(0, points.lastIndex)
                        }
                    }
                }
                .semantics { contentDescription = description },
        ) {
            if (points.size < 2) return@Canvas
            val span = (hi - lo).takeIf { it > 0.0 } ?: 1.0
            val insetTop = 14f
            val insetBottom = 14f
            val plotHeight = (size.height - insetTop - insetBottom).coerceAtLeast(1f)
            fun x(index: Int): Float {
                val base = size.width * index / (points.size - 1)
                return (base - size.width / 2f) * zoom + size.width / 2f
            }
            fun y(value: Double) = insetTop + plotHeight * (1.0 - (value - lo) / span).toFloat()

            // Quiet grid and axis rails keep the data readable without competing with it.
            repeat(5) { index ->
                val gy = insetTop + plotHeight * index / 4f
                drawLine(c.line.copy(alpha = 0.9f), Offset(0f, gy), Offset(size.width, gy), 1.dp.toPx())
            }
            repeat(5) { index ->
                val gx = size.width * index / 4f
                drawLine(c.line.copy(alpha = 0.55f), Offset(gx, insetTop), Offset(gx, size.height - insetBottom), 1.dp.toPx())
            }

            val shown = (points.size * progress.coerceIn(0f, 1f)).toInt().coerceIn(2, points.size)
            val visible = points.take(shown)
            clipRect(left = 0f, top = insetTop, right = size.width, bottom = size.height - insetBottom) {
                val linePath = Path()
                val fillPath = Path()
                visible.forEachIndexed { index, point ->
                    val px = x(index)
                    val py = y(point.second)
                    if (index == 0) {
                        linePath.moveTo(px, py)
                        fillPath.moveTo(px, size.height - insetBottom)
                        fillPath.lineTo(px, py)
                    } else {
                        linePath.lineTo(px, py)
                        fillPath.lineTo(px, py)
                    }
                }
                fillPath.lineTo(x(visible.lastIndex), size.height - insetBottom)
                fillPath.close()
                drawPath(
                    fillPath,
                    Brush.verticalGradient(
                        colors = listOf(c.cyan.copy(alpha = 0.25f), c.cyan.copy(alpha = 0.015f)),
                        startY = insetTop,
                        endY = size.height - insetBottom,
                    ),
                )
                drawPath(linePath, c.cyan, style = Stroke(width = 2.6.dp.toPx()))

                val cursorIndex = selectedIndex.coerceIn(0, points.lastIndex)
                if (cursorIndex < shown) {
                    val cursor = Offset(x(cursorIndex), y(points[cursorIndex].second))
                    drawLine(
                        c.amber.copy(alpha = 0.85f),
                        Offset(cursor.x, insetTop),
                        Offset(cursor.x, size.height - insetBottom),
                        1.dp.toPx(),
                        pathEffect = PathEffect.dashPathEffect(floatArrayOf(6f, 5f)),
                    )
                    drawCircle(c.cyan.copy(alpha = 0.18f), 11.dp.toPx(), cursor)
                    drawCircle(c.cyan, 4.dp.toPx(), cursor)
                }
            }
        }
        Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
            Text("LOW ${fmtAxis(lo)}", style = MaterialTheme.typography.labelSmall, color = c.textMuted)
            Text("HIGH ${fmtAxis(hi)}", style = MaterialTheme.typography.labelSmall, color = c.textMuted)
        }
        if (selected != null) {
            Row(
                Modifier.fillMaxWidth()
                    .background(c.panel, RoundedCornerShape(8.dp))
                    .padding(horizontal = 12.dp, vertical = 9.dp)
                    .semantics { contentDescription = "Selected sample ${selected.first}, equity ${fmtAxis(selected.second)}" },
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Column(Modifier.weight(1f)) {
                    Text("SELECTED SAMPLE", style = MaterialTheme.typography.labelSmall, color = c.textMuted)
                    Text("#${selected.first}", style = MaterialTheme.typography.titleSmall, color = c.text)
                }
                Column(horizontalAlignment = Alignment.End) {
                    Text("EQUITY", style = MaterialTheme.typography.labelSmall, color = c.textMuted)
                    Text(fmtAxis(selected.second), style = MaterialTheme.typography.titleMedium, color = c.cyan)
                }
            }
        }
        Text(
            "Tap the chart to inspect a stored point · latest ${latest?.let(::fmtAxis) ?: "n/a"} · simulated",
            style = MaterialTheme.typography.labelSmall,
            color = c.textMuted,
        )
    }
}

/** Underwater drawdown curve from the equity points (percent below the running peak). */
@Composable
fun DrawdownChart(
    equity: List<Pair<Int, Double>>,
    modifier: Modifier = Modifier,
) {
    val c = Infinity.colors
    val dd = mutableListOf<Double>()
    var peak = Double.NEGATIVE_INFINITY
    for ((_, v) in equity) {
        peak = max(peak, v)
        dd += if (peak > 0) (v / peak - 1.0) * 100.0 else 0.0
    }
    val worst = dd.minOrNull() ?: 0.0
    val description = if (dd.isEmpty()) "Drawdown: no points" else "Drawdown curve: worst ${fmtAxis(worst)} percent"
    Column(modifier) {
        Canvas(Modifier.fillMaxWidth().height(100.dp).semantics { contentDescription = description }) {
            if (dd.size < 2) return@Canvas
            val span = (min(worst, -0.01)).let { if (it == 0.0) -1.0 else it }
            dd.zipWithNext().forEachIndexed { i, (a, b) ->
                val x1 = size.width * i / (dd.size - 1)
                val x2 = size.width * (i + 1) / (dd.size - 1)
                drawLine(
                    c.red,
                    Offset(x1, (size.height * (a / span)).toFloat()),
                    Offset(x2, (size.height * (b / span)).toFloat()),
                    2.dp.toPx(),
                )
            }
            drawLine(c.line, Offset(0f, 0f), Offset(size.width, 0f), 1.dp.toPx(), pathEffect = PathEffect.dashPathEffect(floatArrayOf(6f, 6f)))
        }
        Text("Drawdown · worst ${fmtAxis(worst)}% · simulated", style = MaterialTheme.typography.labelSmall, color = c.textMuted)
    }
}

data class PriceBar(val index: Int, val open: Double, val high: Double, val low: Double, val close: Double)
data class PriceMark(val index: Int, val price: Double, val entry: Boolean, val long: Boolean)

/** Price window with sample entries and exits. */
@Composable
fun PriceEntriesChart(
    bars: List<PriceBar>,
    marks: List<PriceMark>,
    description: String,
    modifier: Modifier = Modifier,
) {
    val c = Infinity.colors
    Column(modifier) {
        Canvas(Modifier.fillMaxWidth().height(180.dp).semantics { contentDescription = description }) {
            if (bars.isEmpty()) return@Canvas
            for (i in 1..3) {
                val gy = this.size.height * i / 4f
                drawLine(c.line.copy(alpha = 0.4f), Offset(0f, gy), Offset(this.size.width, gy), 1f)
            }
            val lo = bars.minOf { it.low }
            val hi = bars.maxOf { it.high }
            val span = ((hi - lo).takeIf { it > 0 }) ?: 1.0
            val first = bars.first().index
            val last = bars.last().index.coerceAtLeast(first + 1)
            val step = size.width / (last - first + 1)
            fun x(i: Int) = (i - first + 0.5f) * step
            fun y(p: Double) = (size.height * (1 - (p - lo) / span)).toFloat()
            bars.forEach { b ->
                val color = if (b.close >= b.open) c.emerald else c.red
                drawLine(color, Offset(x(b.index), y(b.high)), Offset(x(b.index), y(b.low)), 1.5f)
                val top = y(maxOf(b.open, b.close))
                val bottom = y(minOf(b.open, b.close))
                drawRect(color, Offset(x(b.index) - step * 0.35f, top), Size(step * 0.7f, maxOf(1f, bottom - top)))
            }
            marks.forEach { m ->
                drawCircle(if (m.entry) c.cyan else c.amber, 5f, Offset(x(m.index), y(m.price)))
            }
        }
        Text(description, style = MaterialTheme.typography.labelSmall, color = c.textMuted)
    }
}

/** Return histogram with fixed bins supplied by the report (not recomputed here). */
@Composable
fun Histogram(
    bins: List<Pair<String, Double>>,
    description: String,
    modifier: Modifier = Modifier,
) {
    val c = Infinity.colors
    Column(modifier) {
        val maxV = bins.maxOfOrNull { it.second } ?: 0.0
        Canvas(Modifier.fillMaxWidth().height(110.dp).semantics { contentDescription = description }) {
            if (bins.isEmpty() || maxV <= 0.0) return@Canvas
            val gap = 4f
            val w = (size.width - gap * (bins.size + 1)) / bins.size
            bins.forEachIndexed { i, (_, v) ->
                val h = (size.height * (v / maxV)).toFloat()
                drawRect(if (i * 2 < bins.size) c.red else c.emerald, Offset(gap + i * (w + gap), size.height - h), Size(w, h))
            }
        }
        Text(description, style = MaterialTheme.typography.labelSmall, color = c.textMuted)
    }
}

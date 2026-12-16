package ai.thanos.core.design.infinity

import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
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
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.PathEffect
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
        Text(value, style = MaterialTheme.typography.headlineSmall.copy(fontFamily = FontFamily.Monospace), color = color ?: c.text)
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
        Text(value, style = MaterialTheme.typography.titleMedium.copy(fontFamily = FontFamily.Monospace), color = color)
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

/** One-shot draw of an equity line (0..1 progress), disabled under reduced motion. */
@Composable
fun EquityChart(
    points: List<Pair<Int, Double>>,
    modifier: Modifier = Modifier,
    progress: Float = 1f,
) {
    val c = Infinity.colors
    val lo = points.minOfOrNull { it.second } ?: 0.0
    val hi = points.maxOfOrNull { it.second } ?: 1.0
    val description = if (points.isEmpty()) "Equity curve: no points"
    else "Equity curve: ${points.size} points, from ${fmtAxis(points.first().second)} to ${fmtAxis(points.last().second)}"
    Column(modifier) {
        Canvas(
            Modifier.fillMaxWidth().height(140.dp).semantics { contentDescription = description },
        ) {
            if (points.size < 2) return@Canvas
            val span = ((hi - lo).takeIf { it > 0 }) ?: 1.0
            val first = points.first().first
            val width = (points.last().first - first).coerceAtLeast(1)
            val shown = (points.size * progress.coerceIn(0f, 1f)).toInt().coerceAtLeast(2)
            points.take(shown).zipWithNext().forEach { (a, b) ->
                drawLine(
                    c.cyan,
                    Offset(size.width * (a.first - first) / width, (size.height * (1 - (a.second - lo) / span)).toFloat()),
                    Offset(size.width * (b.first - first) / width, (size.height * (1 - (b.second - lo) / span)).toFloat()),
                    2.dp.toPx(),
                )
            }
        }
        Text("Equity · ${fmtAxis(lo)} to ${fmtAxis(hi)} · simulated", style = MaterialTheme.typography.labelSmall, color = c.textMuted)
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

package ai.thanos.core.design.infinity

import androidx.compose.foundation.Canvas
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.PathEffect
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.unit.dp
import kotlin.math.abs
import kotlin.math.max
import kotlin.math.min

// Canvas charts with no chart library. Each takes only numbers the caller
// received from the backend, draws an explicit axis or reference, and exposes
// its values to screen readers. Nothing is interpolated or smoothed.

private fun fmt(v: Double): String = when {
    v == 0.0 -> "0"
    abs(v) >= 1000 -> String.format(java.util.Locale.ROOT, "%.0f", v)
    abs(v) >= 0.01 -> String.format(java.util.Locale.ROOT, "%.3f", v)
    else -> String.format(java.util.Locale.ROOT, "%.2e", v)
}

/** Keeps at most [max] bars by averaging neighbours; the label says how many were merged. */
fun downsample(bars: List<Pair<String, Double>>, max: Int): List<Pair<String, Double>> {
    if (bars.size <= max || max <= 0) return bars
    val size = (bars.size + max - 1) / max
    return bars.chunked(size).map { chunk ->
        val label = if (chunk.size == 1) chunk[0].first else "${chunk.first().first}…${chunk.last().first}"
        label to chunk.sumOf { it.second } / chunk.size
    }
}

@Composable
private fun Caption(text: String) {
    Text(text, style = MaterialTheme.typography.labelSmall, color = Infinity.colors.textMuted)
}

/**
 * An estimate with its interval on one horizontal axis, and the null level
 * it has to exceed drawn as a dashed amber line.
 */
@Composable
fun IntervalChart(label: String, estimate: Double, lo: Double, hi: Double, nullLevel: Double?, unit: String) {
    val c = Infinity.colors
    val style = Infinity.tokens.chart
    val minV = min(min(lo, nullLevel ?: lo), 0.0)
    val maxV = max(hi, nullLevel ?: hi)
    val span = (maxV - minV).takeIf { it > 0 } ?: 1.0
    val description = "$label: estimate ${fmt(estimate)} $unit, interval ${fmt(lo)} to ${fmt(hi)}" +
        (nullLevel?.let { ", null level ${fmt(it)}" } ?: "")
    Column {
        Caption(label)
        Canvas(Modifier.fillMaxWidth().height(56.dp).semantics { contentDescription = description }) {
            fun x(v: Double) = ((v - minV) / span * (size.width - 16f) + 8f).toFloat()
            val y = size.height / 2
            drawLine(c.line, Offset(0f, y + 18f), Offset(size.width, y + 18f), style.grid.toPx())
            drawLine(c.textMuted, Offset(x(0.0), y + 12f), Offset(x(0.0), y + 24f), style.grid.toPx())
            nullLevel?.let {
                drawLine(c.amber, Offset(x(it), 4f), Offset(x(it), size.height - 4f), style.stroke.toPx(),
                    pathEffect = PathEffect.dashPathEffect(floatArrayOf(8f, 6f)))
            }
            drawLine(c.cyan, Offset(x(lo), y), Offset(x(hi), y), style.stroke.toPx() * 2)
            drawLine(c.cyan, Offset(x(lo), y - 8f), Offset(x(lo), y + 8f), style.stroke.toPx())
            drawLine(c.cyan, Offset(x(hi), y - 8f), Offset(x(hi), y + 8f), style.stroke.toPx())
            drawCircle(c.text, 6f, Offset(x(estimate), y))
        }
        Row { Caption("0 … ${fmt(maxV)} $unit · dot = estimate · bar = interval" + if (nullLevel != null) " · dashed = null" else "") }
    }
}

/**
 * Vertical bars around a zero baseline (signed values allowed), with an
 * optional dashed reference line.
 */
@Composable
fun BarChart(label: String, bars: List<Pair<String, Double>>, reference: Double?, unit: String, color: Color = Infinity.colors.blue) {
    val c = Infinity.colors
    val style = Infinity.tokens.chart
    if (bars.isEmpty()) {
        Caption("$label: no values")
        return
    }
    val shown = downsample(bars, style.maxBars)
    val maxV = max(shown.maxOf { it.second }, max(reference ?: 0.0, 0.0))
    val minV = min(shown.minOf { it.second }, min(reference ?: 0.0, 0.0))
    val span = (maxV - minV).takeIf { it > 0 } ?: 1.0
    val description = "$label: " + shown.joinToString("; ") { "${it.first} ${fmt(it.second)}" } +
        (reference?.let { "; reference ${fmt(it)}" } ?: "") + " $unit"
    Column {
        Caption(label + if (shown.size < bars.size) " (${bars.size} values averaged into ${shown.size} bars)" else "")
        Canvas(Modifier.fillMaxWidth().height(style.height).semantics { contentDescription = description }) {
            fun y(v: Double) = (size.height - 4f - ((v - minV) / span * (size.height - 8f))).toFloat()
            val zero = y(0.0)
            drawLine(c.textMuted, Offset(0f, zero), Offset(size.width, zero), style.grid.toPx())
            val gap = style.barGap.toPx()
            val w = (size.width - gap * (shown.size + 1)) / shown.size
            shown.forEachIndexed { i, (_, v) ->
                val left = gap + i * (w + gap)
                val top = min(y(v), zero)
                val h = abs(y(v) - zero).coerceAtLeast(1f)
                drawRect(if (v >= 0) color else c.violet, Offset(left, top), Size(w, h))
            }
            reference?.let {
                drawLine(c.amber, Offset(0f, y(it)), Offset(size.width, y(it)), style.stroke.toPx(),
                    pathEffect = PathEffect.dashPathEffect(floatArrayOf(8f, 6f)))
            }
        }
        Caption("${shown.first().first} … ${shown.last().first} · range ${fmt(minV)} to ${fmt(maxV)} $unit" +
            if (reference != null) " · dashed = ${fmt(reference)}" else "")
    }
}

/** A share between 0 and 1 with an optional threshold mark. */
@Composable
fun ShareMeter(label: String, value: Double, threshold: Double?) {
    val c = Infinity.colors
    val v = value.coerceIn(0.0, 1.0)
    val ok = threshold == null || v >= threshold
    Column {
        Caption("$label: ${fmt(v)}" + (threshold?.let { " (threshold ${fmt(it)})" } ?: ""))
        Canvas(Modifier.fillMaxWidth().height(14.dp).semantics { contentDescription = "$label ${fmt(v)}" + (threshold?.let { ", threshold ${fmt(it)}" } ?: "") }) {
            drawRect(c.line, size = size)
            drawRect(if (ok) c.cyan else c.amber, size = Size((size.width * v).toFloat(), size.height))
            threshold?.let {
                val x = (size.width * it).toFloat()
                drawLine(c.text, Offset(x, 0f), Offset(x, size.height), 2f)
            }
        }
    }
}

/** Used versus total of a budget, such as holdout configurations. */
@Composable
fun BudgetMeter(label: String, used: Int, total: Int) {
    val c = Infinity.colors
    val left = (total - used).coerceAtLeast(0)
    Column {
        Caption("$label: $used of $total used, $left left")
        Canvas(Modifier.fillMaxWidth().height(14.dp).semantics { contentDescription = "$label: $used of $total used, $left left" }) {
            if (total <= 0) return@Canvas
            val gap = 3f
            val w = (size.width - gap * (total - 1)) / total
            repeat(total) { i ->
                val color = if (i < used) (if (left == 0) c.amber else c.violet) else c.line
                drawRect(color, Offset(i * (w + gap), 0f), Size(w, size.height))
            }
        }
    }
}

/** Horizontal count bars, one row per label. */
@Composable
fun CountBars(rows: List<Triple<String, Int, Color>>, emptyText: String) {
    if (rows.isEmpty()) {
        Caption(emptyText)
        return
    }
    val c = Infinity.colors
    val maxV = rows.maxOf { it.second }.coerceAtLeast(1)
    Column {
        rows.forEach { (label, count, color) ->
            Row(Modifier.fillMaxWidth().semantics(mergeDescendants = true) { contentDescription = "$label $count" }) {
                Text(label, style = MaterialTheme.typography.labelSmall, color = c.textMuted, modifier = Modifier.weight(0.45f))
                Canvas(Modifier.weight(0.4f).height(12.dp)) {
                    drawRect(c.line, size = size)
                    drawRect(color, size = Size(size.width * count / maxV, size.height))
                }
                Text(" $count", style = DataStyle, color = c.text, modifier = Modifier.weight(0.15f))
            }
        }
    }
}

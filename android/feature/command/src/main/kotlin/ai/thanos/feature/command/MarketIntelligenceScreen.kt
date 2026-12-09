package ai.thanos.feature.command

import androidx.compose.foundation.Canvas
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.FilterChip
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.ScrollableTabRow
import androidx.compose.material3.Slider
import androidx.compose.material3.Tab
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.unit.dp

data class IntelCandle(val index: Int, val time: Long, val open: Double, val high: Double, val low: Double, val close: Double)

data class IntelAnnotation(
    val id: String,
    val kind: String,
    val label: String,
    val index: Int,
    val visibleFrom: Long,
    val price: Double,
    val direction: Int,
)

data class IntelJob(val id: String, val kind: String, val status: String, val stage: String, val progress: Double, val error: String)

data class IntelReportRef(val id: String, val subject: String)

data class MarketIntelligenceUiState(
    val loading: Boolean = true,
    val offline: Boolean = false,
    val error: String? = null,
    val configured: Boolean = false,
    val liveTrading: Boolean = false,
    val tab: Int = 0,
    val datasets: List<QuantDataset> = emptyList(),
    val selected: QuantDataset? = null,
    val depth: String = "standard",
    val dispatching: Boolean = false,
    val paused: Boolean = false,
    val sections: Map<String, List<String>> = emptyMap(),
    val jobs: List<IntelJob> = emptyList(),
    val reports: List<IntelReportRef> = emptyList(),
    val report: List<Pair<String, String>> = emptyList(),
    val rankings: List<Pair<String, List<String>>> = emptyList(),
    val series: String = "",
    val stepSeconds: Long = 3600,
    val candles: List<IntelCandle> = emptyList(),
    val annotations: List<IntelAnnotation> = emptyList(),
    val replayTo: Int = 0,
    val kinds: Set<String> = AnnotationKindNames.toSet(),
    val eventsHash: String = "",
    val lastAction: String = "",
)

val AnnotationKindNames = listOf("known_at_time", "confirmed_later", "retrospective", "hypothetical_signal", "executed_trade")

val IntelTabs = listOf(
    "A Overview", "B Jobs", "C Universe", "D Profiles", "E Patterns", "F Hypotheses",
    "G Cross-market", "H Rankings", "I Knowledge", "Chart",
)

/**
 * Marks the chart may draw at replay position [replayTo]. During a replay only
 * marks known by the close of that candle are drawn and retrospective labels
 * are hidden; at the last candle the full research view includes them.
 */
fun annotationsShown(state: MarketIntelligenceUiState): List<IntelAnnotation> {
    val candle = state.candles.firstOrNull { it.index == state.replayTo } ?: return emptyList()
    val now = candle.time + state.stepSeconds
    val atEnd = state.replayTo >= (state.candles.lastOrNull()?.index ?: 0)
    return state.annotations.filter {
        it.kind in state.kinds && it.index <= state.replayTo &&
            (if (it.kind == "retrospective") atEnd else it.visibleFrom <= now)
    }
}

private val KindColour = mapOf(
    "known_at_time" to Color(0xFF1F77B4),
    "confirmed_later" to Color(0xFF9467BD),
    "retrospective" to Color(0xFF7F7F7F),
    "hypothetical_signal" to Color(0xFFFF7F0E),
    "executed_trade" to Color(0xFF2CA02C),
)
private val Up = Color(0xFF1B7F3B)
private val Down = Color(0xFFB3261E)

@Composable
fun MarketIntelligenceScreen(
    state: MarketIntelligenceUiState,
    onTab: (Int) -> Unit,
    onSelect: (QuantDataset) -> Unit,
    onDepth: (String) -> Unit,
    onResearch: () -> Unit,
    onScan: () -> Unit,
    onAutonomous: (String) -> Unit,
    onJob: (String, String) -> Unit,
    onChart: () -> Unit,
    onReplay: (Int) -> Unit,
    onKind: (String) -> Unit,
    onFinding: (Int) -> Unit,
    onReport: (String) -> Unit,
    onRefresh: () -> Unit,
) {
    Column(
        modifier = Modifier.fillMaxSize().padding(16.dp).verticalScroll(rememberScrollState()),
        verticalArrangement = Arrangement.spacedBy(8.dp),
    ) {
        Text("Market Intelligence", style = MaterialTheme.typography.headlineSmall)
        Text(
            "Research over stored history. Findings are not trading signals; live trading is off.",
            style = MaterialTheme.typography.bodySmall,
        )
        when {
            state.loading -> Text("Loading")
            state.offline -> Text("Backend unreachable. Nothing is shown rather than a guess.")
            state.error != null -> Text(state.error)
            !state.configured -> Text("Research storage is not configured on the backend.")
        }
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            OutlinedButton(onClick = onRefresh) { Text("Refresh") }
            Text(
                "workers ${if (state.dispatching) "on" else "off"}${if (state.paused) ", paused" else ""}",
                fontFamily = FontFamily.Monospace,
            )
        }
        ScrollableTabRow(selectedTabIndex = state.tab) {
            IntelTabs.forEachIndexed { i, title ->
                Tab(selected = state.tab == i, onClick = { onTab(i) }, text = { Text(title) })
            }
        }
        if (state.lastAction.isNotEmpty()) Text(state.lastAction)
        when (IntelTabs[state.tab].first()) {
            'A' -> {
                Lines(state.sections["A"])
                Text("Manual instrument research", style = MaterialTheme.typography.titleMedium)
                state.datasets.forEach { ds ->
                    TextButton(onClick = { onSelect(ds) }) { Text((if (ds == state.selected) "> " else "") + ds.label) }
                }
                Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                    listOf("quick", "standard", "deep").forEach { d ->
                        FilterChip(selected = state.depth == d, onClick = { onDepth(d) }, label = { Text(d) })
                    }
                }
                Button(onClick = onResearch, enabled = state.selected != null) { Text("Run research") }
                Text("Autonomous market discovery", style = MaterialTheme.typography.titleMedium)
                Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                    OutlinedButton(onClick = onScan) { Text("Scan") }
                    listOf("start", "pause", "resume", "stop").forEach { a ->
                        OutlinedButton(onClick = { onAutonomous(a) }) { Text(a) }
                    }
                }
            }
            'B' -> {
                Lines(state.sections["B"])
                state.jobs.forEach { j ->
                    Text(
                        "${j.id.take(8)} ${j.kind} ${j.status} ${j.stage} ${"%.0f".format(j.progress * 100)}%" +
                            if (j.error.isNotEmpty()) " | ${j.error.take(80)}" else "",
                        fontFamily = FontFamily.Monospace,
                        style = MaterialTheme.typography.bodySmall,
                    )
                    Row(horizontalArrangement = Arrangement.spacedBy(4.dp)) {
                        if (j.status in setOf("queued", "running")) TextButton(onClick = { onJob(j.id, "pause") }) { Text("pause") }
                        if (j.status in setOf("paused", "failed")) TextButton(onClick = { onJob(j.id, "resume") }) { Text("resume") }
                        if (j.status in setOf("queued", "running", "paused")) TextButton(onClick = { onJob(j.id, "cancel") }) { Text("cancel") }
                    }
                }
            }
            'H' -> state.rankings.forEach { (name, lines) ->
                Text(name, style = MaterialTheme.typography.titleSmall)
                Lines(lines)
            }
            'I' -> {
                Lines(state.sections["I"])
                state.reports.forEach { r -> TextButton(onClick = { onReport(r.id) }) { Text(r.subject) } }
                state.report.forEach { (title, body) ->
                    Text(title, style = MaterialTheme.typography.titleSmall)
                    Text(body, fontFamily = FontFamily.Monospace, style = MaterialTheme.typography.bodySmall)
                }
            }
            'C' -> Lines(state.sections["C"])
            'D' -> Lines(state.sections["D"])
            'E' -> Lines(state.sections["E"])
            'F' -> Lines(state.sections["F"])
            'G' -> Lines(state.sections["G"])
            else -> ChartTab(state, onChart, onReplay, onKind, onFinding)
        }
    }
}

@Composable
private fun Lines(lines: List<String>?) {
    if (lines.isNullOrEmpty()) {
        Text("No stored records yet.")
        return
    }
    lines.forEach { Text(it, fontFamily = FontFamily.Monospace, style = MaterialTheme.typography.bodySmall) }
}

@Composable
private fun ChartTab(
    state: MarketIntelligenceUiState,
    onChart: () -> Unit,
    onReplay: (Int) -> Unit,
    onKind: (String) -> Unit,
    onFinding: (Int) -> Unit,
) {
    Button(onClick = onChart, enabled = state.selected != null) { Text("Load chart with annotations") }
    if (state.series == "synthetic") Text("Synthetic series: tests the pipeline, not a market.", color = Down)
    Row(horizontalArrangement = Arrangement.spacedBy(4.dp)) {
        AnnotationKindNames.forEach { k ->
            FilterChip(
                selected = k in state.kinds,
                onClick = { onKind(k) },
                label = { Text(k.replace('_', ' '), color = KindColour[k] ?: Color.Unspecified) },
            )
        }
    }
    if (state.candles.isEmpty()) return
    val shown = annotationsShown(state)
    Canvas(
        modifier = Modifier.fillMaxWidth().height(280.dp).semantics {
            contentDescription = "Chart with ${shown.size} annotations up to candle ${state.replayTo}"
        },
    ) {
        val visible = state.candles.filter { it.index <= state.replayTo }
        if (visible.isEmpty()) return@Canvas
        val lo = visible.minOf { it.low }
        val hi = visible.maxOf { it.high }
        val span = if (hi > lo) hi - lo else 1.0
        val first = state.candles.first().index
        val step = size.width / state.candles.size
        fun x(i: Int) = (i - first + 0.5f) * step
        fun y(p: Double) = (size.height * (1 - (p - lo) / span)).toFloat()
        visible.forEach { c ->
            val colour = if (c.close >= c.open) Up else Down
            drawLine(colour, Offset(x(c.index), y(c.high)), Offset(x(c.index), y(c.low)), 1f)
            val top = y(maxOf(c.open, c.close))
            drawRect(colour, Offset(x(c.index) - step * 0.35f, top), Size(step * 0.7f, maxOf(1f, y(minOf(c.open, c.close)) - top)))
        }
        shown.forEach { a ->
            val colour = KindColour[a.kind] ?: Color.Black
            val centre = Offset(x(a.index), y(a.price))
            if (a.kind == "retrospective" || a.kind == "hypothetical_signal") {
                drawCircle(colour, 6f, centre, style = Stroke(2f))
            } else {
                drawCircle(colour, 5f, centre)
            }
        }
    }
    val first = state.candles.first().index.toFloat()
    val last = state.candles.last().index.toFloat()
    Text("Replay to candle ${state.replayTo} | events_hash ${state.eventsHash.take(12)}")
    Slider(value = state.replayTo.toFloat().coerceIn(first, last), onValueChange = { onReplay(it.toInt()) }, valueRange = first..last)
    Text("Findings (tap to move the replay there)", style = MaterialTheme.typography.titleSmall)
    shown.takeLast(20).forEach { a ->
        TextButton(onClick = { onFinding(a.index) }) { Text("${a.index} ${a.label} [${a.kind}]") }
    }
}

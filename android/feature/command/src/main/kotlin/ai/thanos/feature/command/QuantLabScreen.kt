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
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Slider
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.PathEffect
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.unit.dp

data class QuantCandle(val index: Int, val open: Double, val high: Double, val low: Double, val close: Double)

data class QuantTrade(
    val id: String,
    val long: Boolean,
    val entryIndex: Int,
    val entryPrice: Double,
    val exitIndex: Int,
    val exitPrice: Double,
    val exitReason: String,
    val stop: Double,
    val target: Double,
    val size: Double,
    val r: Double,
)

data class QuantDataset(val label: String, val datasetId: String, val version: String)

data class QuantLabUiState(
    val loading: Boolean = true,
    val offline: Boolean = false,
    val error: String? = null,
    val status: String = "",
    val datasets: List<QuantDataset> = emptyList(),
    val selected: QuantDataset? = null,
    val spec: String = DEFAULT_SPEC,
    val running: Boolean = false,
    val series: String = "",
    val candles: List<QuantCandle> = emptyList(),
    val trades: List<QuantTrade> = emptyList(),
    val equity: List<Pair<Int, Double>> = emptyList(),
    val metrics: List<String> = emptyList(),
    val matchesRecords: Boolean? = null,
    val replayTo: Int = 0,
    val strategyVersion: String? = null,
    val cycle: List<String> = emptyList(),
    val lastAction: String = "",
)

const val DEFAULT_SPEC =
    """{"long_when":[{"feature":"rsi14","op":"<","value":30}],""" +
        """"short_when":[{"feature":"rsi14","op":">","value":70}],""" +
        """"exit":{"stop_atr":1.5,"target_atr":2.0,"max_bars":10}}"""

/** Trades whose entry candle is at or before the replay position. Exits after it are still open. */
fun tradesUpTo(trades: List<QuantTrade>, upto: Int): List<Pair<QuantTrade, Boolean>> =
    trades.filter { it.entryIndex <= upto }.map { it to (it.exitIndex <= upto) }

private val Up = Color(0xFF1B7F3B)
private val Down = Color(0xFFB3261E)
private val Line = Color(0xFF1A5FB4)

@Composable
fun QuantLabScreen(
    state: QuantLabUiState,
    onSelect: (QuantDataset) -> Unit,
    onCreateDemo: () -> Unit,
    onSpec: (String) -> Unit,
    onBacktest: () -> Unit,
    onReplay: (Int) -> Unit,
    onStartCycle: () -> Unit,
    onRefresh: () -> Unit,
    onOpenIntelligence: () -> Unit = {},
) {
    Column(
        modifier = Modifier.fillMaxSize().padding(16.dp).verticalScroll(rememberScrollState()),
        verticalArrangement = Arrangement.spacedBy(8.dp),
    ) {
        Text("Quant Lab", style = MaterialTheme.typography.headlineSmall)
        Text("Offline historical research. No live prices, no orders.", style = MaterialTheme.typography.bodySmall)
        when {
            state.loading -> Text("Loading")
            state.offline -> Text("Backend unreachable. Nothing is shown rather than a guess.")
            state.error != null -> Text(state.error)
        }
        if (state.status.isNotEmpty()) Text(state.status, fontFamily = FontFamily.Monospace)
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            OutlinedButton(onClick = onRefresh) { Text("Refresh") }
            OutlinedButton(onClick = onCreateDemo) { Text("Synthetic demo data") }
            OutlinedButton(onClick = onOpenIntelligence) { Text("Market Intelligence") }
        }
        state.datasets.forEach { ds ->
            TextButton(onClick = { onSelect(ds) }) {
                Text((if (ds == state.selected) "> " else "") + ds.label)
            }
        }
        OutlinedTextField(
            value = state.spec,
            onValueChange = onSpec,
            label = { Text("Strategy spec (JSON)") },
            modifier = Modifier.fillMaxWidth(),
            textStyle = MaterialTheme.typography.bodySmall.copy(fontFamily = FontFamily.Monospace),
        )
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            Button(onClick = onBacktest, enabled = state.selected != null && !state.running) { Text("Backtest") }
            OutlinedButton(onClick = onStartCycle, enabled = state.selected != null) { Text("Discovery cycle") }
        }
        if (state.lastAction.isNotEmpty()) Text(state.lastAction)
        if (state.series == "synthetic") {
            Text("Synthetic series: shows the pipeline, not a market edge.", color = Down)
        }
        if (state.candles.isNotEmpty()) {
            state.matchesRecords?.let {
                Text(if (it) "Chart markers match the backtest records" else "Chart does NOT match records", color = if (it) Up else Down)
            }
            CandleChart(state.candles, state.trades, state.replayTo)
            val first = state.candles.first().index.toFloat()
            val last = state.candles.last().index.toFloat()
            Text("Replay to candle ${state.replayTo}")
            Slider(
                value = state.replayTo.toFloat().coerceIn(first, last),
                onValueChange = { onReplay(it.toInt()) },
                valueRange = first..last,
            )
            EquityChart(state.equity.filter { it.first <= state.replayTo })
            tradesUpTo(state.trades, state.replayTo).takeLast(8).forEach { (t, closed) ->
                Text(
                    "${t.id} ${if (t.long) "long" else "short"} @${"%.5f".format(t.entryPrice)} " +
                        "size ${"%.2f".format(t.size)} SL ${"%.5f".format(t.stop)} TP ${"%.5f".format(t.target)} " +
                        if (closed) "exit ${t.exitReason} ${"%.2f".format(t.r)}R" else "open",
                    fontFamily = FontFamily.Monospace,
                    style = MaterialTheme.typography.bodySmall,
                )
            }
            state.metrics.forEach { Text(it, fontFamily = FontFamily.Monospace, style = MaterialTheme.typography.bodySmall) }
        }
        if (state.cycle.isNotEmpty()) {
            Text("Discovery cycle", style = MaterialTheme.typography.titleMedium)
            state.cycle.forEach { Text(it, fontFamily = FontFamily.Monospace, style = MaterialTheme.typography.bodySmall) }
        }
    }
}

@Composable
private fun CandleChart(candles: List<QuantCandle>, trades: List<QuantTrade>, upto: Int) {
    val visible = candles.filter { it.index <= upto }
    Canvas(
        modifier = Modifier.fillMaxWidth().height(260.dp).semantics {
            contentDescription = "Candle chart with ${tradesUpTo(trades, upto).size} trades up to candle $upto"
        },
    ) {
        if (visible.isEmpty()) return@Canvas
        val lo = visible.minOf { it.low }
        val hi = visible.maxOf { it.high }
        val span = if (hi > lo) hi - lo else 1.0
        val first = candles.first().index
        val step = size.width / candles.size
        fun x(i: Int) = (i - first + 0.5f) * step
        fun y(p: Double) = (size.height * (1 - (p - lo) / span)).toFloat()
        visible.forEach { c ->
            val color = if (c.close >= c.open) Up else Down
            drawLine(color, Offset(x(c.index), y(c.high)), Offset(x(c.index), y(c.low)), 1f)
            val top = y(maxOf(c.open, c.close))
            val bottom = y(minOf(c.open, c.close))
            drawRect(color, Offset(x(c.index) - step * 0.35f, top), Size(step * 0.7f, maxOf(1f, bottom - top)))
        }
        val dash = PathEffect.dashPathEffect(floatArrayOf(8f, 6f))
        tradesUpTo(trades, upto).forEach { (t, closed) ->
            val end = if (closed) t.exitIndex else upto
            drawLine(Down, Offset(x(t.entryIndex), y(t.stop)), Offset(x(end), y(t.stop)), 2f, pathEffect = dash)
            drawLine(Up, Offset(x(t.entryIndex), y(t.target)), Offset(x(end), y(t.target)), 2f, pathEffect = dash)
            drawCircle(if (t.long) Up else Down, 6f, Offset(x(t.entryIndex), y(t.entryPrice)))
            if (closed) drawRect(Color.DarkGray, Offset(x(t.exitIndex) - 5f, y(t.exitPrice) - 5f), Size(10f, 10f))
        }
    }
}

@Composable
private fun EquityChart(points: List<Pair<Int, Double>>) {
    Canvas(modifier = Modifier.fillMaxWidth().height(100.dp).semantics { contentDescription = "Equity curve" }) {
        if (points.size < 2) return@Canvas
        val lo = points.minOf { it.second }
        val hi = points.maxOf { it.second }
        val span = if (hi > lo) hi - lo else 1.0
        val first = points.first().first
        val width = (points.last().first - first).coerceAtLeast(1)
        points.zipWithNext().forEach { (a, b) ->
            drawLine(
                Line,
                Offset(size.width * (a.first - first) / width, (size.height * (1 - (a.second - lo) / span)).toFloat()),
                Offset(size.width * (b.first - first) / width, (size.height * (1 - (b.second - lo) / span)).toFloat()),
                2f,
            )
        }
    }
}

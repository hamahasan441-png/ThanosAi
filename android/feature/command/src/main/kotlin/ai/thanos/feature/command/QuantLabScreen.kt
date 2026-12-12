package ai.thanos.feature.command

import androidx.compose.foundation.Canvas
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.AssistChip
import androidx.compose.material3.Button
import androidx.compose.material3.Checkbox
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.ScrollableTabRow
import androidx.compose.material3.Slider
import androidx.compose.material3.Tab
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.PathEffect
import androidx.compose.ui.semantics.LiveRegionMode
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.liveRegion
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
    val workspace: QuantWorkspaceState = QuantWorkspaceState(),
)

data class QuantAcquisitionItem(
    val id: String,
    val label: String,
    val cancellable: Boolean,
    val resumable: Boolean,
)

data class QuantExperimentItem(val id: String, val label: String)

/** A live feed (M19); [actions] are the controls its state accepts. */
data class QuantFeedItem(val id: String, val label: String, val actions: List<String>)

data class FeedForm(
    val provider: String = "binance",
    val instrument: String = "BTCUSDT",
    val timeframe: String = "M1",
    val backfillDays: String = "1",
    val pollMinutes: String = "15",
    // M20: continue a stored version (id@version) and, with an end date, record history once.
    val extendsLabel: String = "",
    val until: String = "",
)

/** M20: which source serves an instrument and timeframe with the properties asked for. */
data class ResolveForm(
    val instrument: String = "BTCUSDT",
    val timeframe: String = "H1",
    val needs: Set<String> = emptySet(),
)

data class AcquisitionForm(
    val provider: String = "binance",
    val instrument: String = "BTCUSDT",
    val timeframe: String = "H1",
    val start: String = "2024-01-01",
    val end: String = "2024-03-01",
)

/**
 * M27: the research focus, chosen in the app. A target is one pair and one timeframe;
 * only the timeframes some source serves for the chosen pair are offered.
 */
data class FocusState(
    val pairs: List<String> = emptyList(),
    val timeframes: Map<String, List<String>> = emptyMap(),
    val maxTargets: Int = 3,
    val pair: String = "",
    val timeframe: String = "",
    // "EURUSD H1" labels, in the order the server holds them.
    val targets: List<String> = emptyList(),
    val sources: Map<String, List<String>> = emptyMap(),
    val acquireLines: List<String> = emptyList(),
    val crossCheck: List<String> = emptyList(),
    val crossCheckFor: String = "",
    val loaded: Boolean = false,
)

/** Sections B-E of the workspace. Strings only: JSON stays in :core:network. */
data class QuantWorkspaceState(
    val sections: List<String> = listOf("Backtest"),
    val section: String = "Backtest",
    // loading | offline | error | empty | partial | ready
    val view: String = "loading",
    val status: List<String> = emptyList(),
    val providers: List<String> = emptyList(),
    val instruments: List<String> = emptyList(),
    val datasets: List<QuantDataset> = emptyList(),
    val datasetDetail: List<String> = emptyList(),
    val acquisitions: List<QuantAcquisitionItem> = emptyList(),
    val form: AcquisitionForm = AcquisitionForm(),
    val followable: List<String> = emptyList(),
    val feeds: List<QuantFeedItem> = emptyList(),
    val feedForm: FeedForm = FeedForm(),
    val feedDetail: List<String> = emptyList(),
    val catalogue: List<List<String>> = emptyList(),
    val catalogueSources: Int = 0,
    val resolveNeeds: List<String> = emptyList(),
    val resolveForm: ResolveForm = ResolveForm(),
    val resolve: List<String> = emptyList(),
    val experimentKinds: List<String> = emptyList(),
    val experimentKind: String = "single",
    val spread: String = "",
    val chosen: Set<String> = emptySet(),
    val experiments: List<QuantExperimentItem> = emptyList(),
    val compare: Set<String> = emptySet(),
    val run: List<String> = emptyList(),
    val report: List<String> = emptyList(),
    val comparison: List<String> = emptyList(),
    val message: String = "",
    val amqi: AmqiState = AmqiState(),
    // M23: liquidity and the regime timeline of one dataset's research rows.
    val liquidity: List<String> = emptyList(),
    val vpin: List<Float> = emptyList(),
    val regimes: List<String> = emptyList(),
    val regimeBands: List<RegimeBand> = emptyList(),
    // The dataset label the regime and physics results belong to; the Live view shows
    // them only for its own snapshot, never another dataset's result.
    val regimesFor: String = "",
    // M24: tick replay of the Backtest rule on stored quotes (paper only) and measured costs.
    val replay: List<String> = emptyList(),
    val replayLatency: String = "250",
    val player: ReplayPlayerState = ReplayPlayerState(),
    // M26: the physics profile of one dataset's research rows, as gauges and lines.
    val physics: List<String> = emptyList(),
    val physicsGauges: List<PhysicsGauge> = emptyList(),
    val physicsFor: String = "",
    // M26: the open feed's newest snapshot, its price line and the dataset it names.
    val liveDataset: QuantDataset? = null,
    val livePrice: PriceLineView? = null,
    val livePriceText: String = "",
    val focus: FocusState = FocusState(),
)

/**
 * One physics measurement against its surrogates. [z] is null when the estimator
 * is undefined on the series; no position is drawn for it then.
 */
data class PhysicsGauge(
    val name: String,
    val z: Double?,
    val reliable: Boolean,
    val text: String,
    val meaning: String,
)

/** Closes as fractions of the window (x) and of the price range (y, 0 at the high). */
data class PriceLineView(val points: List<ReplayPoint>, val description: String)

/** Where a z-score sits on a gauge spanning -[GaugeRange]..+[GaugeRange]; outside values sit at the end. */
fun gaugeFraction(z: Double): Float = ((z.coerceIn(-GaugeRange, GaugeRange) + GaugeRange) / (2 * GaugeRange)).toFloat()

const val GaugeRange = 4.0

/** A point of the replay chart, as fractions of the page's time (x) and price (y, 0 at the top). */
data class ReplayPoint(val x: Float, val y: Float)

data class ReplayMarkView(val x: Float, val y: Float, val entry: Boolean, val long: Boolean)

/** The replay player: one page of quote frames played up to [cursor]. */
data class ReplayPlayerState(
    val ready: Boolean = false,
    val frames: Int = 0,
    val cursor: Int = 0,
    val playing: Boolean = false,
    val speed: Int = 1,
    val bid: List<ReplayPoint> = emptyList(),
    val ask: List<ReplayPoint> = emptyList(),
    val marks: List<ReplayMarkView> = emptyList(),
    val now: String = "",
    val page: String = "",
    val events: List<String> = emptyList(),
    val canPrev: Boolean = false,
    val canNext: Boolean = false,
)

/** One state span of a regime lane, as fractions [from, to) of the window. */
data class RegimeSpan(val from: Float, val to: Float, val state: String)

/** One lane of the regime band. [marks] are change points as fractions of the window. */
data class RegimeBand(val name: String, val causal: Boolean, val spans: List<RegimeSpan>, val marks: List<Float>)

/** What a screen reader hears for one lane: its states by share of the window and its changes. */
fun regimeBandDescription(band: RegimeBand): String {
    val share = band.spans.groupBy { it.state }
        .mapValues { (_, v) -> v.sumOf { (it.to - it.from).toDouble() } }
        .entries.sortedByDescending { it.value }
        .joinToString { "${it.key} ${"%.0f".format(100 * it.value)}%" }
    val how = if (band.causal) "past bars only" else "retrospective"
    return "${band.name}, $how: $share; ${band.marks.size} change points"
}

data class AmqiProgramItem(val id: String, val label: String, val results: List<String>, val actions: List<String>)

data class AmqiRecordItem(val id: String, val label: String, val weak: Boolean)

/** Section F: AMQI X. Research runs without a model provider; the screen says so. */
data class AmqiState(
    val status: List<String> = emptyList(),
    val configured: Boolean = false,
    val opportunities: List<String> = emptyList(),
    val recommendations: List<String> = emptyList(),
    val programs: List<AmqiProgramItem> = emptyList(),
    val records: List<AmqiRecordItem> = emptyList(),
    val recordDetail: List<String> = emptyList(),
    val calibration: List<String> = emptyList(),
)

class QuantWorkspaceActions(
    val onSection: (String) -> Unit = {},
    val onInspect: (QuantDataset) -> Unit = {},
    val onForm: (AcquisitionForm) -> Unit = {},
    val onAcquire: () -> Unit = {},
    val onAcquisition: (String, String) -> Unit = { _, _ -> },
    val onFeedForm: (FeedForm) -> Unit = {},
    val onFollow: () -> Unit = {},
    val onFeed: (String, String) -> Unit = { _, _ -> },
    val onFeedDetail: (String) -> Unit = {},
    val onResolveForm: (ResolveForm) -> Unit = {},
    val onResolve: () -> Unit = {},
    val onChoose: (String) -> Unit = {},
    val onKind: (String) -> Unit = {},
    val onSpread: (String) -> Unit = {},
    val onCreateExperiment: () -> Unit = {},
    val onRunExperiment: (String) -> Unit = {},
    val onReport: (String) -> Unit = {},
    val onToggleCompare: (String) -> Unit = {},
    val onCompare: () -> Unit = {},
    val onAmqiProgram: () -> Unit = {},
    val onAmqiCalibrate: () -> Unit = {},
    val onAmqiControl: (String, String) -> Unit = { _, _ -> },
    val onAmqiRecord: (String) -> Unit = {},
    val onLiquidity: (QuantDataset) -> Unit = {},
    val onRegimes: (QuantDataset) -> Unit = {},
    val onReplay: (QuantDataset) -> Unit = {},
    val onReplayLatency: (String) -> Unit = {},
    val onPlay: () -> Unit = {},
    val onSpeed: () -> Unit = {},
    val onScrub: (Float) -> Unit = {},
    val onPage: (Int) -> Unit = {},
    val onPhysics: (QuantDataset) -> Unit = {},
    val onFocusPair: (String) -> Unit = {},
    val onFocusTimeframe: (String) -> Unit = {},
    val onAddTarget: () -> Unit = {},
    val onRemoveTarget: (String) -> Unit = {},
    val onAcquireTarget: (String) -> Unit = {},
    val onCrossCheck: (String) -> Unit = {},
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
private val AskLine = Color(0xFFC64600)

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
    onOpenTrading: () -> Unit = {},
    actions: QuantWorkspaceActions = QuantWorkspaceActions(),
) {
    Column(
        modifier = Modifier.fillMaxSize().padding(16.dp).verticalScroll(rememberScrollState()),
        verticalArrangement = Arrangement.spacedBy(8.dp),
    ) {
        Text("Quant Lab", style = MaterialTheme.typography.headlineSmall)
        Text("Offline historical research. No live prices, no orders.", style = MaterialTheme.typography.bodySmall)
        val ws = state.workspace
        ScrollableTabRow(selectedTabIndex = ws.sections.indexOf(ws.section).coerceAtLeast(0), edgePadding = 0.dp) {
            ws.sections.forEach { name ->
                Tab(selected = name == ws.section, onClick = { actions.onSection(name) }, text = { Text(name) })
            }
        }
        if (ws.section != "Backtest") {
            QuantWorkspace(ws, actions, onRefresh)
            return@Column
        }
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
        OutlinedButton(onClick = onOpenTrading) { Text("Trading Center (paper only)") }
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


private val Mono = FontFamily.Monospace

private fun regimeColor(state: String): Color = when (state) {
    "strong_bull" -> Color(0xFF1B7F3B)
    "weak_bull", "up" -> Color(0xFF7CC08E)
    "strong_bear" -> Color(0xFFB3261E)
    "weak_bear", "down" -> Color(0xFFE59A94)
    "low", "calm", "compression" -> Color(0xFF1A5FB4)
    "high", "turbulent", "expanding", "expansion" -> Color(0xFFE66100)
    "range", "normal", "mid" -> Color(0xFF9A9996)
    else -> Color(0xFF613583)
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun RegimeBands(bands: List<RegimeBand>) {
    bands.forEach { band ->
        Text(band.name + if (band.causal) "" else " (retrospective)", style = MaterialTheme.typography.bodySmall)
        Canvas(
            modifier = Modifier.fillMaxWidth().height(16.dp).semantics {
                contentDescription = regimeBandDescription(band)
            },
        ) {
            band.spans.forEach { s ->
                drawRect(
                    regimeColor(s.state),
                    Offset(size.width * s.from, 0f),
                    Size(maxOf(1f, size.width * (s.to - s.from)), size.height),
                )
            }
            band.marks.forEach { m ->
                drawLine(Color.Black, Offset(size.width * m, 0f), Offset(size.width * m, size.height), 2f)
            }
        }
        FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            band.spans.map { it.state }.distinct().forEach { st ->
                Text("\u25A0 $st", color = regimeColor(st), style = MaterialTheme.typography.bodySmall)
            }
        }
    }
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun ReplayPlayer(p: ReplayPlayerState, actions: QuantWorkspaceActions) {
    if (!p.ready) return
    Text(p.page, style = MaterialTheme.typography.bodySmall)
    Canvas(
        modifier = Modifier.fillMaxWidth().height(160.dp).semantics {
            contentDescription = "Quotes up to ${p.now}; ${p.marks.size} trade events shown"
        },
    ) {
        fun at(q: ReplayPoint) = Offset(size.width * q.x, size.height * q.y)
        p.ask.zipWithNext().forEach { (a, b) -> drawLine(AskLine, at(a), at(b), 1.5f) }
        p.bid.zipWithNext().forEach { (a, b) -> drawLine(Line, at(a), at(b), 1.5f) }
        p.marks.forEach { m ->
            val c = Offset(size.width * m.x, size.height * m.y)
            drawCircle(if (!m.entry) Color.Black else if (m.long) Up else Down, radius = 7f, center = c)
        }
    }
    FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        Text("\u25A0 bid", color = Line, style = MaterialTheme.typography.bodySmall)
        Text("\u25A0 ask", color = AskLine, style = MaterialTheme.typography.bodySmall)
        Text("\u25CF entry (green long, red short), black exit", style = MaterialTheme.typography.bodySmall)
    }
    Text(p.now, style = MaterialTheme.typography.bodySmall,
        modifier = Modifier.semantics { liveRegion = LiveRegionMode.Polite })
    FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        Button(onClick = actions.onPlay) { Text(if (p.playing) "Pause" else "Play") }
        OutlinedButton(onClick = actions.onSpeed) { Text("Speed ${p.speed}x") }
        OutlinedButton(onClick = { actions.onPage(-1) }, enabled = p.canPrev) { Text("Previous hour") }
        OutlinedButton(onClick = { actions.onPage(1) }, enabled = p.canNext) { Text("Next hour") }
    }
    Slider(
        value = if (p.frames > 1) p.cursor / (p.frames - 1f) else 0f,
        onValueChange = actions.onScrub,
        modifier = Modifier.semantics { contentDescription = "Replay position, frame ${p.cursor + 1} of ${p.frames}" },
    )
    Lines(p.events)
}

/**
 * Each measurement's z-score against its surrogates on a -4..+4 scale; the shaded
 * middle (|z| < 2) is "within the surrogates". An undefined z draws no marker, and an
 * unreliable one is grey. The exact numbers are in the text under each gauge.
 */
@Composable
private fun PhysicsGauges(gauges: List<PhysicsGauge>) {
    if (gauges.isEmpty()) return
    Text("Distance from the surrogate median, in surrogate standard deviations (scale -4 to +4)",
        style = MaterialTheme.typography.bodySmall)
    gauges.forEach { g ->
        Text(g.name + if (g.reliable) "" else " (not reliable here)", style = MaterialTheme.typography.bodySmall)
        Canvas(
            modifier = Modifier.fillMaxWidth().height(18.dp).semantics { contentDescription = g.text },
        ) {
            val mid = size.width / 2
            val band = size.width * (2.0 / (2 * GaugeRange)).toFloat()
            drawRect(Color(0xFFDEDDDA), Offset(0f, size.height / 3), Size(size.width, size.height / 3))
            drawRect(Color(0xFFC0BFBC), Offset(mid - band, size.height / 3), Size(2 * band, size.height / 3))
            drawLine(Color.Black, Offset(mid, 0f), Offset(mid, size.height), 1f)
            g.z?.let { z ->
                val x = size.width * gaugeFraction(z)
                drawCircle(if (!g.reliable) Color(0xFF9A9996) else if (z >= 0) Up else Down, 8f, Offset(x, size.height / 2))
            }
        }
        Text(g.text, fontFamily = Mono, style = MaterialTheme.typography.bodySmall)
    }
}

/**
 * M26: the open feed's newest snapshot. The price line is every stored closed bar of the
 * window; the regime band and the physics gauges are computed on request from research
 * rows only, so an active holdout is not read by them.
 */
@Composable
private fun LiveMarketView(ws: QuantWorkspaceState, actions: QuantWorkspaceActions) {
    val ds = ws.liveDataset ?: return
    Heading("Latest snapshot ${ds.label}")
    ws.livePrice?.let { PriceLineChart(it) }
    if (ws.livePriceText.isNotEmpty()) {
        Text(ws.livePriceText, fontFamily = Mono, style = MaterialTheme.typography.bodySmall)
    }
    Text(
        "The line shows stored closed bars, including any inside an active Infinity holdout. " +
            "The regime band and physics gauges read research rows only and take a minute on a phone.",
        style = MaterialTheme.typography.bodySmall,
    )
    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        OutlinedButton(onClick = { actions.onRegimes(ds) }) { Text("Regime band") }
        OutlinedButton(onClick = { actions.onPhysics(ds) }) { Text("Physics gauges") }
    }
    if (ws.regimesFor == ds.label) {
        RegimeBands(ws.regimeBands)
        Lines(ws.regimes)
    }
    if (ws.physicsFor == ds.label) {
        PhysicsGauges(ws.physicsGauges)
        Lines(ws.physics)
    }
}

/** The newest closes of a feed snapshot, drawn as one line; the text carries the numbers. */
@Composable
private fun PriceLineChart(line: PriceLineView) {
    Canvas(
        modifier = Modifier.fillMaxWidth().height(140.dp).semantics { contentDescription = line.description },
    ) {
        fun at(q: ReplayPoint) = Offset(size.width * q.x, size.height * q.y)
        line.points.zipWithNext().forEach { (a, b) -> drawLine(Line, at(a), at(b), 2f) }
    }
}

/** A series already on a 0..1 scale (VPIN), drawn without rescaling. */
@Composable
private fun UnitSeriesChart(values: List<Float>, label: String) {
    Canvas(modifier = Modifier.fillMaxWidth().height(90.dp).semantics { contentDescription = label }) {
        if (values.size < 2) return@Canvas
        val step = size.width / (values.size - 1)
        fun y(v: Float) = size.height * (1f - v.coerceIn(0f, 1f))
        values.zipWithNext().forEachIndexed { i, (a, b) ->
            drawLine(Line, Offset(i * step, y(a)), Offset((i + 1) * step, y(b)), 2f)
        }
    }
}

@Composable
private fun DatasetChoices(ws: QuantWorkspaceState, onPick: (QuantDataset) -> Unit) {
    ViewNotice(if (ws.view == "ready" && ws.datasets.isEmpty()) "empty" else ws.view, "datasets")
    ws.datasets.forEach { ds -> TextButton(onClick = { onPick(ds) }) { Text(ds.label) } }
}

@Composable
private fun Lines(lines: List<String>) {
    lines.forEach { Text(it, fontFamily = Mono, style = MaterialTheme.typography.bodySmall) }
}

@Composable
private fun Heading(text: String) {
    Text(text, style = MaterialTheme.typography.titleMedium, modifier = Modifier.semantics { heading() })
}

/** Loading, offline, error, empty and partial are told apart; nothing is guessed. */
@Composable
private fun ViewNotice(view: String, what: String) {
    val text = when (view) {
        "loading" -> "Loading $what"
        "offline" -> "Backend unreachable. Nothing is shown rather than a guess."
        "error" -> "The backend refused the request; see the message below."
        "empty" -> "No $what yet."
        "partial" -> "Some $what could not be loaded; what is shown is incomplete."
        else -> return
    }
    Text(text, color = if (view == "error" || view == "offline") Down else Color.Unspecified)
}

@Composable
private fun Choice(label: String, value: String, options: List<String>, onPick: (String) -> Unit) {
    var open by remember { mutableStateOf(false) }
    Box {
        OutlinedButton(onClick = { open = true }, enabled = options.isNotEmpty(),
            modifier = Modifier.semantics { contentDescription = "$label: ${value.ifEmpty { "none" }}" }) {
            Text("$label: ${value.ifEmpty { "choose" }}")
        }
        DropdownMenu(expanded = open, onDismissRequest = { open = false }) {
            options.forEach { o ->
                DropdownMenuItem(text = { Text(o) }, onClick = { open = false; onPick(o) })
            }
        }
    }
}

/** M27: research targets. Nothing autonomous runs outside them. */
@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun TargetPicker(f: FocusState, actions: QuantWorkspaceActions) {
    Heading("Research target")
    if (!f.loaded) {
        Text("Targets could not be loaded yet.", style = MaterialTheme.typography.bodySmall)
        return
    }
    FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        Choice("Pair", f.pair, f.pairs, actions.onFocusPair)
        Choice("Timeframe", f.timeframe, f.timeframes[f.pair].orEmpty(), actions.onFocusTimeframe)
        Button(onClick = actions.onAddTarget,
            enabled = f.pair.isNotEmpty() && f.timeframe.isNotEmpty() && f.targets.size < f.maxTargets) {
            Text("Set target")
        }
    }
    if (f.targets.isEmpty()) {
        Text("No target: autonomous scans are refused until you set one. At most ${f.maxTargets}.",
            style = MaterialTheme.typography.bodySmall)
    }
    FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        f.targets.forEach { label ->
            AssistChip(onClick = { actions.onRemoveTarget(label) }, label = { Text("$label  ✕") },
                modifier = Modifier.semantics { contentDescription = "Remove target $label" })
        }
    }
}

/** M27: per target, the sources that serve it, its acquisition and its cross-source check. */
@Composable
private fun TargetSources(f: FocusState, actions: QuantWorkspaceActions) {
    if (f.targets.isEmpty()) return
    Heading("Target sources")
    f.targets.forEach { label ->
        Text(label, style = MaterialTheme.typography.titleSmall)
        Lines(f.sources[label].orEmpty())
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            OutlinedButton(onClick = { actions.onAcquireTarget(label) }) { Text("Acquire target") }
            OutlinedButton(onClick = { actions.onCrossCheck(label) }) { Text("Cross-check") }
        }
    }
    Lines(f.acquireLines)
    if (f.crossCheck.isNotEmpty()) {
        Text("Cross-check ${f.crossCheckFor}", style = MaterialTheme.typography.titleSmall)
        Lines(f.crossCheck)
    }
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun QuantWorkspace(ws: QuantWorkspaceState, actions: QuantWorkspaceActions, onRefresh: () -> Unit) {
    OutlinedButton(onClick = onRefresh) { Text("Refresh") }
    if (ws.message.isNotEmpty()) {
        Text(ws.message, modifier = Modifier.semantics { liveRegion = LiveRegionMode.Polite })
    }
    TargetPicker(ws.focus, actions)
    when (ws.section) {
        "Data" -> {
            TargetSources(ws.focus, actions)
            Heading("A. Data overview")
            ViewNotice(ws.view, "providers")
            Lines(ws.status)
            Heading("Providers")
            Lines(ws.providers)
            Text("A provider is live-tested only after a completed acquisition over the real network.",
                style = MaterialTheme.typography.bodySmall)
            Heading("Instruments")
            Lines(ws.instruments)
            Heading("Catalogue")
            Text(
                "Every stored version and feed per instrument and timeframe, with the sources that serve it. " +
                    "A source's capabilities are what it publishes; a version's own flags say what it carries.",
                style = MaterialTheme.typography.bodySmall,
            )
            if (ws.catalogue.isEmpty()) {
                Text("Nothing stored or followed yet; ${ws.catalogueSources} instrument and timeframe pairs have a source.",
                    style = MaterialTheme.typography.bodySmall)
            }
            ws.catalogue.forEach { Lines(it) }
            Heading("Find a source")
            val r = ws.resolveForm
            FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                OutlinedTextField(r.instrument, { actions.onResolveForm(r.copy(instrument = it.trim())) },
                    label = { Text("Instrument") }, singleLine = true)
                OutlinedTextField(r.timeframe, { actions.onResolveForm(r.copy(timeframe = it.trim())) },
                    label = { Text("Timeframe") }, singleLine = true)
            }
            FlowRow(horizontalArrangement = Arrangement.spacedBy(4.dp)) {
                ws.resolveNeeds.forEach { n ->
                    Row {
                        Checkbox(checked = n in r.needs, onCheckedChange = {
                            actions.onResolveForm(r.copy(needs = if (n in r.needs) r.needs - n else r.needs + n))
                        })
                        Text(n, modifier = Modifier.padding(top = 12.dp))
                    }
                }
            }
            Button(onClick = actions.onResolve) { Text("Resolve") }
            Lines(ws.resolve)
        }
        "Datasets" -> {
            Heading("B. Dataset explorer")
            ViewNotice(if (ws.view == "ready" && ws.datasets.isEmpty()) "empty" else ws.view, "datasets")
            ws.datasets.forEach { ds ->
                TextButton(onClick = { actions.onInspect(ds) }) { Text(ds.label) }
            }
            Lines(ws.datasetDetail)
        }
        "Liquidity" -> {
            Heading("Liquidity and order flow")
            Text(
                "Signed flow, Kyle's lambda, Amihud, Roll and Corwin-Schultz against the measured spread, " +
                    "and VPIN, on a dataset's research rows: bars inside an active Infinity holdout are not read. " +
                    "Each measure says what it used or why it was not computed. Choose a dataset:",
                style = MaterialTheme.typography.bodySmall,
            )
            DatasetChoices(ws, actions.onLiquidity)
            Lines(ws.liquidity)
            if (ws.vpin.size >= 2) {
                Text("VPIN over the window (scale 0 to 1)", style = MaterialTheme.typography.bodySmall)
                UnitSeriesChart(ws.vpin, "VPIN series, ${ws.vpin.size} points, last ${"%.2f".format(ws.vpin.last())}")
            }
        }
        "Regimes" -> {
            Heading("Regime timeline")
            Text(
                "Trend, volatility, HMM and BOCPD lanes use past bars only; PELT lanes read the whole window. " +
                    "Black marks are change points. States describe these bars; none is a forecast. " +
                    "The latest research rows are read, up to 20,000 bars. Choose a dataset:",
                style = MaterialTheme.typography.bodySmall,
            )
            DatasetChoices(ws, actions.onRegimes)
            RegimeBands(ws.regimeBands)
            Lines(ws.regimes)
        }
        "Physics" -> {
            Heading("Market physics")
            Text(
                "Memory (DFA), multifractality, entropy, nonlinear dependence, time reversal, chaos and " +
                    "correlation dimension of a dataset's log returns, each read against its own surrogates " +
                    "(shuffled or IAAFT). Research rows only: bars inside an active Infinity holdout are not read. " +
                    "Descriptive measurements, not tested claims. Choose a dataset:",
                style = MaterialTheme.typography.bodySmall,
            )
            DatasetChoices(ws, actions.onPhysics)
            PhysicsGauges(ws.physicsGauges)
            Lines(ws.physics)
        }
        "Replay" -> {
            Heading("Tick replay")
            Text(
                "Replays the Backtest rule on the stored bid and ask quotes of a Dukascopy tick dataset's " +
                    "research rows: the entry is the first quote after the latency, stops and targets are read " +
                    "from the quotes. Paper only: nothing is sent to a broker. A replay describes execution; " +
                    "it is not evidence that the rule works. Measured costs come with it. Choose a tick dataset:",
                style = MaterialTheme.typography.bodySmall,
            )
            OutlinedTextField(ws.replayLatency, actions.onReplayLatency,
                label = { Text("Latency (ms)") }, singleLine = true)
            DatasetChoices(ws, actions.onReplay)
            ReplayPlayer(ws.player, actions)
            Lines(ws.replay)
        }
        "Acquire" -> {
            Heading("C. Acquisition center")
            Text("Historical data only. Runs in the workflow worker; partial data is never registered.",
                style = MaterialTheme.typography.bodySmall)
            val f = ws.form
            FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                OutlinedTextField(f.provider, { actions.onForm(f.copy(provider = it.trim())) },
                    label = { Text("Provider") }, singleLine = true)
                OutlinedTextField(f.instrument, { actions.onForm(f.copy(instrument = it.trim())) },
                    label = { Text("Instrument") }, singleLine = true)
                OutlinedTextField(f.timeframe, { actions.onForm(f.copy(timeframe = it.trim())) },
                    label = { Text("Timeframe") }, singleLine = true)
                OutlinedTextField(f.start, { actions.onForm(f.copy(start = it.trim())) },
                    label = { Text("Start (UTC)") }, singleLine = true)
                OutlinedTextField(f.end, { actions.onForm(f.copy(end = it.trim())) },
                    label = { Text("End (UTC)") }, singleLine = true)
            }
            Button(onClick = actions.onAcquire) { Text("Start acquisition") }
            ViewNotice(if (ws.view == "ready" && ws.acquisitions.isEmpty()) "empty" else ws.view, "acquisitions")
            ws.acquisitions.forEach { a ->
                Text(a.label, fontFamily = Mono, style = MaterialTheme.typography.bodySmall)
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    if (a.cancellable) TextButton(onClick = { actions.onAcquisition(a.id, "cancel") }) { Text("Cancel") }
                    if (a.resumable) TextButton(onClick = { actions.onAcquisition(a.id, "resume") }) { Text("Resume") }
                }
            }
        }
        "Live" -> {
            Heading("C2. Live data feeds")
            Text(
                "Keeps a dataset current from closed bars only, through the acquisition ledger. " +
                    "Polls run in the workflow worker on a schedule. Gaps are listed, never filled. " +
                    "Feeds record market data; they place no orders.",
                style = MaterialTheme.typography.bodySmall,
            )
            if (ws.followable.isNotEmpty()) {
                Text("Followable providers: ${ws.followable.joinToString()}", style = MaterialTheme.typography.bodySmall)
            }
            val f = ws.feedForm
            FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                OutlinedTextField(f.provider, { actions.onFeedForm(f.copy(provider = it.trim())) },
                    label = { Text("Provider") }, singleLine = true)
                OutlinedTextField(f.instrument, { actions.onFeedForm(f.copy(instrument = it.trim())) },
                    label = { Text("Instrument") }, singleLine = true)
                OutlinedTextField(f.timeframe, { actions.onFeedForm(f.copy(timeframe = it.trim())) },
                    label = { Text("Timeframe") }, singleLine = true)
                OutlinedTextField(f.backfillDays, { actions.onFeedForm(f.copy(backfillDays = it.trim())) },
                    label = { Text("Backfill (days)") }, singleLine = true)
                OutlinedTextField(f.pollMinutes, { actions.onFeedForm(f.copy(pollMinutes = it.trim())) },
                    label = { Text("Poll every (minutes)") }, singleLine = true)
                OutlinedTextField(f.extendsLabel, { actions.onFeedForm(f.copy(extendsLabel = it.trim())) },
                    label = { Text("Extends (dataset@version, optional)") }, singleLine = true)
                OutlinedTextField(f.until, { actions.onFeedForm(f.copy(until = it)) },
                    label = { Text("Until (UTC, optional)") }, singleLine = true)
            }
            Text(
                "Extends continues a stored version exactly: its rows are kept and only later bars are added. " +
                    "With Until, the feed records history to that date once and stops; it is not scheduled.",
                style = MaterialTheme.typography.bodySmall,
            )
            Button(onClick = actions.onFollow) { Text("Follow") }
            ViewNotice(if (ws.view == "ready" && ws.feeds.isEmpty()) "empty" else ws.view, "feeds")
            ws.feeds.forEach { feed ->
                TextButton(onClick = { actions.onFeedDetail(feed.id) }) { Text(feed.label, fontFamily = Mono) }
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    feed.actions.forEach { action ->
                        TextButton(onClick = { actions.onFeed(feed.id, action) }) {
                            Text(action.replaceFirstChar(Char::uppercase))
                        }
                    }
                }
            }
            Lines(ws.feedDetail)
            LiveMarketView(ws, actions)
        }
        "Experiments" -> {
            Heading("D. Experiment center")
            Text("Datasets (only gate-eligible versions run):", style = MaterialTheme.typography.bodySmall)
            ws.datasets.forEach { ds ->
                val key = "${ds.datasetId}@${ds.version}"
                Row {
                    Checkbox(checked = key in ws.chosen, onCheckedChange = { actions.onChoose(key) })
                    Text(ds.label, modifier = Modifier.padding(top = 12.dp))
                }
            }
            FlowRow(horizontalArrangement = Arrangement.spacedBy(4.dp)) {
                ws.experimentKinds.forEach { k ->
                    TextButton(onClick = { actions.onKind(k) }) { Text(if (k == ws.experimentKind) "[$k]" else k) }
                }
            }
            OutlinedTextField(ws.spread, actions.onSpread, singleLine = true,
                label = { Text("Fixed spread (price units); blank = observed spreads") })
            Text("The strategy is the spec on the Backtest tab.", style = MaterialTheme.typography.bodySmall)
            Button(onClick = actions.onCreateExperiment, enabled = ws.chosen.isNotEmpty()) { Text("Create experiment") }
            Lines(ws.run)
            ws.experiments.forEach { e ->
                Text(e.label, fontFamily = Mono, style = MaterialTheme.typography.bodySmall)
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    TextButton(onClick = { actions.onRunExperiment(e.id) }) { Text("Run") }
                    TextButton(onClick = { actions.onReport(e.id) }) { Text("Report") }
                    TextButton(onClick = { actions.onToggleCompare(e.id) }) {
                        Text(if (e.id in ws.compare) "Compare: on" else "Compare")
                    }
                }
            }
        }
        "Reports" -> {
            Heading("E. Reports")
            OutlinedButton(onClick = actions.onCompare, enabled = ws.compare.size >= 2) {
                Text("Compare ${ws.compare.size} experiments")
            }
            if (ws.report.isEmpty() && ws.comparison.isEmpty()) {
                Text("Open a report from the Experiments tab.")
            }
            Lines(ws.report)
            Lines(ws.comparison)
        }
        "AMQI X" -> AmqiSection(ws.amqi, ws.view, actions)
    }
}

@Composable
private fun AmqiSection(a: AmqiState, view: String, actions: QuantWorkspaceActions) {
    Heading("F. AMQI X research director")
    Text(
        "Offline market science. Findings are graded evidence, never trade signals; nothing here places orders.",
        style = MaterialTheme.typography.bodySmall,
    )
    ViewNotice(if (view == "ready" && a.status.isEmpty()) "empty" else view, "AMQI status")
    Lines(a.status)
    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        Button(onClick = actions.onAmqiProgram, enabled = a.configured && a.opportunities.isNotEmpty()) {
            Text("Run top studies")
        }
        OutlinedButton(onClick = actions.onAmqiCalibrate, enabled = a.configured) { Text("Null calibration") }
    }
    Lines(a.calibration)
    Heading("Research opportunities (ranked without profit)")
    if (a.opportunities.isEmpty()) Text("No opportunities: register datasets first.")
    Lines(a.opportunities)
    Lines(a.recommendations)
    Heading("Programs")
    a.programs.forEach { p ->
        Text(p.label, fontFamily = Mono, style = MaterialTheme.typography.bodySmall)
        Lines(p.results)
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            p.actions.forEach { act ->
                TextButton(onClick = { actions.onAmqiControl(p.id, act) }) { Text(act.replaceFirstChar(Char::uppercase)) }
            }
        }
    }
    Heading("Knowledge library")
    a.records.forEach { r ->
        TextButton(onClick = { actions.onAmqiRecord(r.id) }) {
            Text(r.label, color = if (r.weak) Color.Gray else Color.Unspecified)
        }
    }
    Lines(a.recordDetail)
}

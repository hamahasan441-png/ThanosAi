package ai.thanos.core.network

import java.time.Instant
import java.time.ZoneOffset
import java.time.format.DateTimeFormatter
import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.JsonObject

// M24: POST/GET /quant/replays, GET /quant/replays/{id}/frames and POST /quant/costs.
// A replay fills a Phase 08 rule on the stored Dukascopy quotes of a tick
// dataset's research rows, in paper only; nothing here sends an order.

@Serializable
data class ReplayRequestDto(
    @SerialName("dataset_id") val datasetId: String,
    val version: String,
    val strategy: JsonObject,
    val start: Int? = null,
    val end: Int? = null,
    // Defaults equal the backend's, so they are not sent.
    @SerialName("latency_ms") val latencyMs: Int = 250,
    @SerialName("slippage_points") val slippagePoints: Double = 0.0,
)

/** A replay request from the rule text in the Strategy field (callers need no JSON types). */
fun replayRequest(datasetId: String, version: String, specText: String, latencyMs: Int = 250): ReplayRequestDto =
    ReplayRequestDto(datasetId, version, parseSpec(specText), latencyMs = latencyMs)

@Serializable
data class ReplaySummaryDto(
    val trades: Int = 0,
    val wins: Int = 0,
    @SerialName("win_rate") val winRate: Double? = null,
    @SerialName("mean_r") val meanR: Double? = null,
    @SerialName("total_pnl") val totalPnl: Double? = null,
    @SerialName("final_equity") val finalEquity: Double? = null,
    @SerialName("exit_reasons") val exitReasons: Map<String, Int> = emptyMap(),
    @SerialName("median_entry_spread_points") val medianEntrySpreadPoints: Double? = null,
    @SerialName("median_latency_drift_points") val medianLatencyDriftPoints: Double? = null,
    @SerialName("median_stop_overshoot_points") val medianStopOvershootPoints: Double? = null,
)

@Serializable
data class ReplayTradeDto(
    @SerialName("trade_id") val tradeId: String,
    val direction: Int,
    @SerialName("signal_index") val signalIndex: Int = 0,
    @SerialName("entry_ms") val entryMs: Long,
    @SerialName("entry_price") val entryPrice: Double,
    val stop: Double,
    val target: Double,
    @SerialName("exit_ms") val exitMs: Long,
    @SerialName("exit_price") val exitPrice: Double,
    @SerialName("exit_reason") val exitReason: String,
    @SerialName("entry_spread_points") val entrySpreadPoints: Double? = null,
    @SerialName("latency_drift_points") val latencyDriftPoints: Double? = null,
    @SerialName("stop_overshoot_points") val stopOvershootPoints: Double? = null,
    val pnl: Double = 0.0,
    @SerialName("r_multiple") val rMultiple: Double = 0.0,
)

@Serializable
data class ReplayComparisonDto(
    @SerialName("bar_trades") val barTrades: Int = 0,
    @SerialName("tick_trades") val tickTrades: Int = 0,
    @SerialName("matched_by_signal") val matchedBySignal: Int = 0,
    @SerialName("median_entry_difference_points") val medianEntryDifferencePoints: Double? = null,
    @SerialName("same_exit_reason") val sameExitReason: Int = 0,
    @SerialName("bar_mean_r") val barMeanR: Double? = null,
    val note: String? = null,
)

@Serializable
data class ReplayDataDto(
    val rows: Int = 0,
    @SerialName("first_bar") val firstBar: Long? = null,
    @SerialName("last_bar") val lastBar: Long? = null,
    val quotes: Int = 0,
    @SerialName("quotes_hash") val quotesHash: String? = null,
)

@Serializable
data class QuotesInfoDto(
    val hours: Int = 0,
    @SerialName("empty_hours") val emptyHours: Int = 0,
    @SerialName("missing_hours") val missingHours: List<String> = emptyList(),
    @SerialName("raw_objects") val rawObjects: Int = 0,
    val quotes: Int = 0,
    @SerialName("invalid_records") val invalidRecords: Int = 0,
)

@Serializable
data class RebuildDto(val rows: Int = 0, val matched: Boolean = false, val field: String? = null)

@Serializable
data class ReplayConfigDto(
    @SerialName("latency_ms") val latencyMs: Int = 0,
    @SerialName("slippage_points") val slippagePoints: Double = 0.0,
    @SerialName("commission_rate") val commissionRate: Double = 0.0,
    @SerialName("risk_per_trade") val riskPerTrade: Double = 0.0,
)

@Serializable
data class ReplayDto(
    @SerialName("replay_id") val replayId: String,
    val created: Boolean? = null,
    val dataset: String = "",
    val instrument: String = "",
    val timeframe: String = "",
    @SerialName("holdout_cut") val holdoutCut: Long? = null,
    @SerialName("research_rows") val researchRows: Int = 0,
    @SerialName("result_hash") val resultHash: String = "",
    val summary: ReplaySummaryDto = ReplaySummaryDto(),
    val orders: Map<String, Int> = emptyMap(),
    val skipped: Map<String, Int> = emptyMap(),
    val comparison: ReplayComparisonDto? = null,
    val data: ReplayDataDto = ReplayDataDto(),
    @SerialName("quotes_info") val quotesInfo: QuotesInfoDto? = null,
    val rebuild: RebuildDto? = null,
    val config: ReplayConfigDto = ReplayConfigDto(),
    val trades: List<ReplayTradeDto> = emptyList(),
    val limitations: List<String> = emptyList(),
)

@Serializable
data class ReplayListItemDto(
    @SerialName("replay_id") val replayId: String,
    val dataset: String? = null,
    val instrument: String? = null,
    val timeframe: String? = null,
    val summary: ReplaySummaryDto? = null,
    val data: ReplayDataDto? = null,
    val withheld: String? = null,
)

@Serializable
data class ReplayListDto(val replays: List<ReplayListItemDto> = emptyList())

@Serializable
data class FrameEventDto(
    val t: Long,
    val kind: String,
    @SerialName("trade_id") val tradeId: String,
    val direction: Int,
    val price: Double,
    val reason: String? = null,
    val stop: Double? = null,
    val target: Double? = null,
)

/** One page of the quote stream: frames are [t_ms, bid, ask, low_bid, high_ask, quotes]. */
@Serializable
data class ReplayFramesDto(
    @SerialName("replay_id") val replayId: String = "",
    @SerialName("from_ms") val fromMs: Long,
    @SerialName("to_ms") val toMs: Long,
    val quotes: Int = 0,
    val frames: List<List<Double>> = emptyList(),
    val events: List<FrameEventDto> = emptyList(),
    @SerialName("open_at_start") val openAtStart: String? = null,
    @SerialName("first_quote_ms") val firstQuoteMs: Long? = null,
    @SerialName("last_quote_ms") val lastQuoteMs: Long? = null,
    @SerialName("next_from_ms") val nextFromMs: Long? = null,
    @SerialName("prev_from_ms") val prevFromMs: Long? = null,
)

@Serializable
data class CostsRequestDto(
    @SerialName("dataset_id") val datasetId: String,
    val version: String,
    val start: Int? = null,
    val end: Int? = null,
)

@Serializable
data class StatsDto(
    val n: Int = 0,
    val mean: Double? = null,
    val median: Double? = null,
    val p90: Double? = null,
    val p99: Double? = null,
)

@Serializable
data class DriftDto(
    val samples: Int = 0,
    @SerialName("abs_points") val absPoints: StatsDto = StatsDto(),
    @SerialName("mean_points") val meanPoints: Double? = null,
)

@Serializable
data class CostsDto(
    val dataset: String = "",
    @SerialName("holdout_cut") val holdoutCut: Long? = null,
    @SerialName("research_rows") val researchRows: Int = 0,
    val range: List<Int> = emptyList(),
    val kind: String = "",
    val source: String = "",
    val quotes: Int? = null,
    val rows: Int? = null,
    @SerialName("spread_points") val spreadPoints: StatsDto? = null,
    @SerialName("spread_relative") val spreadRelative: StatsDto? = null,
    @SerialName("spread_points_by_utc_hour_median") val spreadByHour: List<Double?> = emptyList(),
    @SerialName("latency_drift") val latencyDrift: Map<String, DriftDto>? = null,
    @SerialName("latency_ms") val latencyMs: List<Int> = emptyList(),
    val notes: List<String> = emptyList(),
)

// ---------------------------------------------------------- plain helpers
private val utcSecond = DateTimeFormatter.ofPattern("yyyy-MM-dd HH:mm:ss").withZone(ZoneOffset.UTC)

fun utcMsText(epochMs: Long?): String =
    if (epochMs == null) "n/a" else utcSecond.format(Instant.ofEpochMilli(epochMs)) + " UTC"

private fun n(x: Double?, f: String = "%.2f"): String = x?.let { f.format(it) } ?: "n/a"

fun replayLines(r: ReplayDto): List<String> = buildList {
    val q = r.quotesInfo
    add("${r.instrument} ${r.timeframe}: ${r.data.rows} bars ${utcText(r.data.firstBar)} - " +
        "${utcText(r.data.lastBar)} replayed on ${r.data.quotes} stored quotes" +
        (q?.let { " (${it.rawObjects} hourly files)" } ?: ""))
    r.holdoutCut?.let { add("Bars from ${utcText(it)} on are an active Infinity holdout and were not read.") }
    r.rebuild?.let {
        add(if (it.matched) "The quotes rebuild all ${it.rows} stored bars exactly."
            else "The quotes do not rebuild the stored bars (first difference in ${it.field}).")
    }
    if (q != null && q.missingHours.isNotEmpty()) add("Missing hourly files: ${q.missingHours.size}")
    val s = r.summary
    add("${s.trades} trades, ${s.wins} wins (${n(s.winRate?.times(100), "%.0f")}%), mean R ${n(s.meanR, "%.3f")}; " +
        "exits " + s.exitReasons.entries.sortedByDescending { it.value }.joinToString { "${it.key} ${it.value}" })
    add("Orders: " + listOf("filled", "expired", "rejected").joinToString { "${r.orders[it] ?: 0} $it" } +
        "; latency ${r.config.latencyMs} ms, slippage ${n(r.config.slippagePoints, "%.1f")} points")
    add("Median entry spread ${n(s.medianEntrySpreadPoints, "%.1f")} points, latency drift " +
        "${n(s.medianLatencyDriftPoints, "%.1f")} points, stop overshoot ${n(s.medianStopOvershootPoints)} points")
    r.comparison?.let {
        add("Bar backtester on the same bars: ${it.barTrades} trades, ${it.matchedBySignal} matched by signal, " +
            "${it.sameExitReason} with the same exit, median entry difference " +
            "${n(it.medianEntryDifferencePoints, "%.1f")} points, mean R ${n(it.barMeanR, "%.3f")}")
    }
    r.limitations.forEach { add("Limit: $it") }
}

fun costsLines(c: CostsDto): List<String> = buildList {
    add("${c.dataset}: costs from ${c.source}" + (c.quotes?.let { ", $it quotes" } ?: "") +
        (c.range.takeIf { it.size == 2 }?.let { " (rows ${it[0]}-${it[1]} of ${c.researchRows})" } ?: ""))
    c.holdoutCut?.let { add("Bars from ${utcText(it)} on are an active Infinity holdout and were not read.") }
    c.spreadPoints?.let {
        add("Spread: median ${n(it.median, "%.1f")} points, mean ${n(it.mean)}, 90th ${n(it.p90, "%.1f")}, " +
            "99th ${n(it.p99, "%.1f")} (${it.n} samples)")
    }
    c.spreadRelative?.median?.let { add("Relative spread median ${"%.2f".format(it * 1e4)} bp") }
    if (c.spreadByHour.any { it != null }) {
        val known = c.spreadByHour.withIndex().filter { it.value != null }
        val wide = known.maxByOrNull { it.value!! }
        val tight = known.minByOrNull { it.value!! }
        if (wide != null && tight != null) {
            add("Widest hour %02d:00 UTC (median %.1f points), tightest %02d:00 UTC (%.1f points)"
                .format(wide.index, wide.value, tight.index, tight.value))
        }
    }
    c.latencyDrift?.let { drift ->
        add("Mid drift after a bar's close, |points| median (90th): " + c.latencyMs.mapNotNull { ms ->
            drift[ms.toString()]?.let { "$ms ms ${n(it.absPoints.median, "%.1f")} (${n(it.absPoints.p90, "%.1f")})" }
        }.joinToString())
    }
    c.notes.forEach { add("Note: $it") }
}

/** Playback speeds, in frames per tick of the player. */
val ReplaySpeeds = listOf(1, 2, 4, 8, 16)

fun nextSpeed(speed: Int): Int = ReplaySpeeds[(ReplaySpeeds.indexOf(speed) + 1).mod(ReplaySpeeds.size)]

/** A mark on the chart: an entry or exit, at fractions of the page's time and price axes. */
data class ReplayMark(val x: Float, val y: Float, val entry: Boolean, val direction: Int, val reason: String?)

/**
 * Bid and ask paths of frames 0..[upTo], as fractions of the page: x by time
 * within [from_ms, to_ms], y by price between the page's lowest bid and highest
 * ask (so the axis does not move while it plays). Events up to the cursor's time.
 */
data class ReplayChart(
    val bid: List<Pair<Float, Float>>,
    val ask: List<Pair<Float, Float>>,
    val marks: List<ReplayMark>,
    val low: Double,
    val high: Double,
)

fun replayChart(page: ReplayFramesDto, upTo: Int): ReplayChart {
    if (page.frames.isEmpty()) return ReplayChart(emptyList(), emptyList(), emptyList(), 0.0, 0.0)
    val last = upTo.coerceIn(0, page.frames.size - 1)
    val low = page.frames.minOf { it[3] }
    val high = page.frames.maxOf { it[4] }
    val span = (page.toMs - page.fromMs).coerceAtLeast(1).toFloat()
    val range = (high - low).takeIf { it > 0 } ?: 1.0
    fun x(ms: Double) = ((ms - page.fromMs) / span).toFloat().coerceIn(0f, 1f)
    fun y(p: Double) = (1.0 - (p - low) / range).toFloat().coerceIn(0f, 1f)
    val shown = page.frames.subList(0, last + 1)
    val until = shown.last()[0]
    return ReplayChart(
        bid = shown.map { x(it[0]) to y(it[1]) },
        ask = shown.map { x(it[0]) to y(it[2]) },
        marks = page.events.filter { it.t <= until }.map {
            ReplayMark(x(it.t.toDouble()), y(it.price), it.kind == "entry", it.direction, it.reason)
        },
        low = low,
        high = high,
    )
}

/** What the cursor shows, for the screen and a screen reader. */
fun frameText(page: ReplayFramesDto, index: Int): String {
    val f = page.frames.getOrNull(index) ?: return "No quotes in this page."
    return "${utcMsText(f[0].toLong())}: bid ${"%.5f".format(f[1])}, ask ${"%.5f".format(f[2])}, " +
        "${f[5].toInt()} quotes in frame ${index + 1} of ${page.frames.size}"
}

fun eventLines(page: ReplayFramesDto): List<String> = page.events.map {
    val side = if (it.direction > 0) "long" else "short"
    if (it.kind == "entry") "${utcMsText(it.t)} ${it.tradeId} $side entry ${"%.5f".format(it.price)} " +
        "(stop ${it.stop?.let { s -> "%.5f".format(s) } ?: "n/a"}, target ${it.target?.let { s -> "%.5f".format(s) } ?: "n/a"})"
    else "${utcMsText(it.t)} ${it.tradeId} $side exit ${"%.5f".format(it.price)} (${it.reason ?: "exit"})"
}

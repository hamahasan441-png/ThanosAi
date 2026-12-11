package ai.thanos.core.network

import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable

// M23: POST /quant/microstructure and POST /intelligence/regimes/timeline.
// Both read only a dataset's research rows (before any active Infinity
// holdout); every measure names its input or why it was not computed.

@Serializable
data class MicrostructureRequestDto(
    @SerialName("dataset_id") val datasetId: String,
    val version: String,
    // Null: the backend reads the latest research rows it allows in one window.
    val start: Int? = null,
    val end: Int? = null,
)

@Serializable
data class FlowSummaryDto(
    val source: String? = null,
    val reason: String? = null,
    val coverage: Double? = null,
    @SerialName("mean_imbalance") val meanImbalance: Double? = null,
    @SerialName("imbalance_autocorr_1") val imbalanceAutocorr1: Double? = null,
    @SerialName("return_imbalance_corr") val returnImbalanceCorr: Double? = null,
)

@Serializable
data class KyleDto(
    val available: Boolean = false,
    val reason: String? = null,
    val lambda: Double? = null,
    @SerialName("se_slope") val seSlope: Double? = null,
    @SerialName("t_slope") val tSlope: Double? = null,
    val r2: Double? = null,
    val rows: Int? = null,
    @SerialName("hac_lags") val hacLags: Int? = null,
    @SerialName("flow_unit") val flowUnit: String? = null,
    val reading: String? = null,
)

@Serializable
data class AmihudDto(
    val available: Boolean = false,
    val reason: String? = null,
    @SerialName("volume_kind") val volumeKind: String? = null,
    @SerialName("illiq_per_million") val illiqPerMillion: Double? = null,
    val rows: Int? = null,
)

@Serializable
data class EstimatorCheckDto(
    @SerialName("defined_windows") val definedWindows: Int = 0,
    @SerialName("undefined_windows") val undefinedWindows: Int = 0,
    @SerialName("median_ratio") val medianRatio: Double? = null,
    val correlation: Double? = null,
)

@Serializable
data class SpreadCheckDto(
    @SerialName("window_bars") val windowBars: Int = 0,
    @SerialName("measured_available") val measuredAvailable: Boolean = false,
    @SerialName("measured_mean") val measuredMean: Double? = null,
    @SerialName("measured_median") val measuredMedian: Double? = null,
    val roll: Double? = null,
    @SerialName("roll_note") val rollNote: String? = null,
    @SerialName("corwin_schultz_mean") val corwinSchultzMean: Double? = null,
    val windows: Int? = null,
    @SerialName("roll_vs_measured") val rollVsMeasured: EstimatorCheckDto? = null,
    @SerialName("corwin_schultz_vs_measured") val corwinSchultzVsMeasured: EstimatorCheckDto? = null,
    val note: String? = null,
)

@Serializable
data class SeriesDto(val t: List<Long> = emptyList(), val value: List<Double> = emptyList())

@Serializable
data class VpinDto(
    val available: Boolean = false,
    val reason: String? = null,
    val classification: String? = null,
    @SerialName("bucket_volume") val bucketVolume: Double? = null,
    val buckets: Int? = null,
    val window: Int? = null,
    val mean: Double? = null,
    val last: Double? = null,
    val p95: Double? = null,
    val series: SeriesDto? = null,
)

@Serializable
data class MicrostructureDto(
    val dataset: String = "",
    @SerialName("holdout_cut") val holdoutCut: Long? = null,
    @SerialName("research_rows") val researchRows: Int = 0,
    val instrument: String = "",
    val timeframe: String = "",
    val source: String = "",
    val rows: Int = 0,
    val start: Long? = null,
    val end: Long? = null,
    @SerialName("volume_kind") val volumeKind: String = "",
    val flow: FlowSummaryDto = FlowSummaryDto(),
    val kyle: KyleDto = KyleDto(),
    val amihud: AmihudDto = AmihudDto(),
    val spreads: SpreadCheckDto = SpreadCheckDto(),
    val vpin: VpinDto = VpinDto(),
    val limitations: List<String> = emptyList(),
)

@Serializable
data class TimelineRequestDto(
    @SerialName("dataset_id") val datasetId: String,
    val version: String,
    val start: Int? = null,
    val end: Int? = null,
    val seed: Int = 0,
)

@Serializable
data class TimelineSegmentDto(
    val start: Long = 0,
    val end: Long = 0,
    @SerialName("start_index") val startIndex: Int = 0,
    @SerialName("end_index") val endIndex: Int = 0,
    val bars: Int = 0,
    val state: String = "",
    @SerialName("return_std") val returnStd: Double? = null,
    @SerialName("mean_z") val meanZ: Double? = null,
)

@Serializable
data class TimelineChangeDto(
    val index: Int = 0,
    val t: Long = 0,
    @SerialName("detected_at_index") val detectedAtIndex: Int? = null,
    @SerialName("detected_at") val detectedAt: Long? = null,
    @SerialName("delay_bars") val delayBars: Int? = null,
)

@Serializable
data class TimelineLaneDto(
    val causal: Boolean? = null,
    val kind: String? = null,
    val available: Boolean = true,
    val reason: String? = null,
    val segments: List<TimelineSegmentDto> = emptyList(),
    @SerialName("change_points") val changePoints: List<TimelineChangeDto> = emptyList(),
)

@Serializable
data class RegimeTimelineDto(
    val dataset: String = "",
    @SerialName("holdout_cut") val holdoutCut: Long? = null,
    @SerialName("research_rows") val researchRows: Int = 0,
    val instrument: String = "",
    val timeframe: String = "",
    val range: List<Int> = emptyList(),
    val start: Long? = null,
    val end: Long? = null,
    val rows: Int = 0,
    val lanes: Map<String, TimelineLaneDto> = emptyMap(),
    val notes: List<String> = emptyList(),
)

private fun g(x: Double?): String = x?.let { "%.3g".format(it) } ?: "n/a"

private fun bp(rel: Double?): String = rel?.let { "%.2f bp".format(it * 1e4) } ?: "n/a"

private fun holdoutLine(cut: Long?): String? =
    cut?.let { "Bars from ${utcText(it)} on are an active Infinity holdout and were not read." }

fun microstructureLines(m: MicrostructureDto): List<String> = buildList {
    add("${m.instrument} ${m.timeframe}: ${m.rows} research bars ${utcText(m.start)} - ${utcText(m.end)}; " +
        "volume is ${m.volumeKind.replace('_', ' ')}")
    holdoutLine(m.holdoutCut)?.let(::add)
    val f = m.flow
    add(
        if (f.source == null) "Signed flow: not observed (${f.reason ?: "no taker-buy volume"})"
        else "Signed flow from ${f.source.replace('_', ' ')}, ${"%.0f".format((f.coverage ?: 0.0) * 100)}% of bars; " +
            "mean imbalance ${g(f.meanImbalance)}, lag-1 autocorrelation ${g(f.imbalanceAutocorr1)}, " +
            "correlation with the bar's return ${g(f.returnImbalanceCorr)}",
    )
    val k = m.kyle
    add(
        if (!k.available) "Kyle lambda: not computed (${k.reason ?: "no reason given"})"
        else "Kyle lambda ${g(k.lambda)} per ${k.flowUnit ?: "unit of flow"} (HAC se ${g(k.seSlope)}, " +
            "t ${g(k.tSlope)}, ${k.hacLags ?: 0} lags, R² ${g(k.r2)}): impact within the bar, not a forecast",
    )
    val a = m.amihud
    add(
        if (!a.available) "Amihud illiquidity: not computed (${a.reason ?: "no reason given"})"
        else "Amihud illiquidity ${g(a.illiqPerMillion)} |log return| per million of quote volume over ${a.rows} bars",
    )
    val s = m.spreads
    if (s.measuredAvailable) {
        add("Measured spread (ask minus bid): mean ${bp(s.measuredMean)}, median ${bp(s.measuredMedian)}")
    } else {
        add("Measured spread: not in these bars, so the estimators cannot be checked here")
    }
    add("Roll ${s.roll?.let(::bp) ?: "undefined" + (s.rollNote?.let { " ($it)" } ?: "")}; " +
        "Corwin-Schultz ${bp(s.corwinSchultzMean)}")
    listOf("Roll" to s.rollVsMeasured, "Corwin-Schultz" to s.corwinSchultzVsMeasured).forEach { (name, c) ->
        if (c != null) {
            add("  $name vs measured over ${s.windows ?: 0} windows of ${s.windowBars} bars: median ratio " +
                "${g(c.medianRatio)}, correlation ${g(c.correlation)}, undefined in ${c.undefinedWindows}")
        }
    }
    s.note?.let { add("  $it") }
    val v = m.vpin
    if (!v.available) {
        add("VPIN: not computed (${v.reason ?: "no reason given"})")
    } else {
        add("VPIN mean ${g(v.mean)}, last ${g(v.last)}, 95th percentile ${g(v.p95)} over ${v.buckets} buckets " +
            "(window ${v.window})")
        add(
            if (v.classification == "bvc_estimate") "  Buy volume estimated from price changes (bulk volume " +
                "classification), not observed"
            else "  Buy volume as the exchange classified each taker",
        )
    }
    m.limitations.forEach { add("Limit: $it") }
}

fun vpinSeries(m: MicrostructureDto): List<Float> = m.vpin.series?.value.orEmpty().map { it.toFloat() }

/** Display order of the timeline lanes, with a plain name. */
val TimelineLanes = listOf(
    "trend" to "Trend (rules)",
    "volatility" to "Volatility (rules)",
    "hmm" to "HMM (filtered)",
    "pelt_volatility" to "Volatility segments (PELT)",
    "pelt_drift" to "Drift segments (PELT)",
    "bocpd" to "Volatility changes (BOCPD)",
)

/** One lane of the regime band, as fractions of the window. */
data class TimelineBand(
    val key: String,
    val name: String,
    val causal: Boolean,
    val spans: List<Triple<Float, Float, String>>,
    val marks: List<Float>,
)

fun timelineBands(t: RegimeTimelineDto): List<TimelineBand> {
    val from = t.range.getOrNull(0) ?: 0
    val to = t.range.getOrNull(1) ?: (from + t.rows)
    val width = (to - from).coerceAtLeast(1).toFloat()
    fun frac(i: Int) = ((i - from) / width).coerceIn(0f, 1f)
    return TimelineLanes.mapNotNull { (key, name) ->
        val lane = t.lanes[key] ?: return@mapNotNull null
        if (!lane.available) return@mapNotNull null
        TimelineBand(
            key = key,
            name = name,
            causal = lane.causal == true,
            spans = lane.segments.map { Triple(frac(it.startIndex), frac(it.endIndex + 1), it.state) },
            marks = lane.changePoints.map { frac(it.index) },
        )
    }
}

fun timelineLines(t: RegimeTimelineDto): List<String> = buildList {
    add("${t.instrument} ${t.timeframe}: ${t.rows} bars ${utcText(t.start)} - ${utcText(t.end)} " +
        "(rows ${t.range.joinToString("-")} of ${t.researchRows} research rows)")
    holdoutLine(t.holdoutCut)?.let(::add)
    TimelineLanes.forEach { (key, name) ->
        val lane = t.lanes[key] ?: return@forEach
        if (!lane.available) {
            add("$name: not available (${lane.reason ?: "no reason given"})")
            return@forEach
        }
        val how = if (lane.causal == true) "past bars only" else "retrospective: reads the whole window"
        if (lane.kind == "points") {
            add("$name, $how: ${lane.changePoints.size} changes")
            lane.changePoints.take(12).forEach {
                add("  change at ${utcText(it.t)}" + (it.detectedAt?.let { d ->
                    ", detected ${utcText(d)} (${it.delayBars ?: 0} bars later)"
                } ?: ""))
            }
        } else {
            val share = lane.segments.groupBy { it.state }.mapValues { (_, v) -> v.sumOf { it.bars } }
            val total = share.values.sum().coerceAtLeast(1)
            add("$name, $how: ${lane.segments.size} segments; " +
                share.entries.sortedByDescending { it.value }
                    .joinToString { "${it.key} ${"%.0f".format(100.0 * it.value / total)}%" })
        }
    }
    t.notes.forEach { add("Note: $it") }
}

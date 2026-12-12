package ai.thanos.core.network

// M26: plain views over two existing endpoints, so screens need no JSON types:
// POST /infinity/physics/profile (M21) as gauges, and POST /intelligence/chart
// on a live feed's latest snapshot as a price line. Nothing here computes a
// measurement: a value the backend left null stays null.

/** Display names of the M21 profile measurements; an unknown key is shown as sent. */
val PhysicsNames = mapOf(
    "dfa_alpha" to "DFA exponent (memory)",
    "mfdfa_width" to "Multifractal width",
    "permutation_entropy" to "Permutation entropy",
    "sample_entropy" to "Sample entropy",
    "bds_w2" to "BDS nonlinear dependence",
    "time_reversal" to "Time-reversal asymmetry",
    "lyapunov_lambda1" to "Largest Lyapunov exponent",
    "correlation_dimension_m6" to "Correlation dimension (m = 6)",
)

/**
 * One measurement against its surrogates. [z] is the backend's distance from the
 * surrogate median in surrogate standard deviations; null when undefined.
 */
data class PhysicsGaugeData(
    val key: String,
    val name: String,
    val value: Double?,
    val surrogate: String,
    val nullMedian: Double?,
    val z: Double?,
    val p: Double?,
    val reliable: Boolean,
    val reading: String,
    val meaning: String,
)

/** The request for a stored version; the backend reads only rows before an active holdout. */
fun physicsRequest(datasetId: String, version: String, surrogates: Int = 19, seed: Int = 0) =
    PhysicsProfileRequestDto(dataset = "$datasetId@$version", surrogates = surrogates, seed = seed)

fun physicsGauges(p: PhysicsProfileDto): List<PhysicsGaugeData> = p.measurements.map { m ->
    PhysicsGaugeData(
        key = m.name,
        name = PhysicsNames[m.name] ?: m.name,
        value = m.value?.takeIf { it.isFinite() },
        surrogate = m.surrogate,
        nullMedian = m.nullMedian?.takeIf { it.isFinite() },
        z = m.z?.takeIf { it.isFinite() },
        p = m.p?.takeIf { it.isFinite() },
        reliable = m.reliable,
        reading = m.reading,
        meaning = m.meaning,
    )
}

private fun num(v: Double?): String = v?.let { "%.3g".format(it) } ?: "undefined"

/** One plain line per gauge, the text a screen reader hears and the fallback without a chart. */
fun physicsGaugeText(g: PhysicsGaugeData): String {
    val head = "${g.name}: ${num(g.value)} vs ${g.surrogate} surrogate median ${num(g.nullMedian)}"
    val stat = if (g.z == null) "z undefined" else "z ${"%.2f".format(g.z)}, p ${num(g.p)}"
    val trust = if (g.reliable) g.reading else "not reliable on this series"
    return "$head; $stat; $trust"
}

fun physicsLines(p: PhysicsProfileDto): List<String> = buildList {
    add("${p.instrument} ${p.timeframe}: ${p.researchRows} research rows to ${utcText(p.dataEnd)}; " +
        "${p.surrogates} surrogates per measurement, seed ${p.seed} (${p.version})")
    p.holdoutCut?.let { add("Bars from ${utcText(it)} on are an active Infinity holdout and were not read.") }
    val c = p.dataCheck
    add(
        if (c.reliable) {
            "Data check passed: ${"%.2f".format(100 * c.share)}% exactly-zero returns (limit ${"%.0f".format(100 * c.limit)}%)"
        } else {
            "Data check failed: ${c.reason ?: "the backend gave no reason"}"
        },
    )
    val s = p.correlationDimension.saturation
    add(
        if (s.saturated) {
            "Correlation dimension saturates near ${num(s.plateau)}"
        } else {
            "Correlation dimension does not saturate: ${s.reason.ifEmpty { "the backend gave no reason" }}"
        },
    )
    if (p.note.isNotEmpty()) add(p.note)
}

/** The newest snapshot a feed registered, or null before its first one. */
fun latestSnapshot(f: QuantFeedDto): QuantFeedSnapshotDto? = f.snapshotLog.maxByOrNull { it.seq }

/** The last [bars] closed bars of [s], bars only: no detector runs (families empty, no outcomes). */
fun snapshotChartRequest(s: QuantFeedSnapshotDto, bars: Int = 500): IntelChartRequestDto {
    require(bars in 2..3000) { "a chart window holds 2 to 3000 bars" }
    val end = s.rows.coerceAtMost(Int.MAX_VALUE.toLong()).toInt()
    return IntelChartRequestDto(
        datasetId = s.datasetId,
        version = s.version,
        start = (end - bars).coerceAtLeast(0),
        end = end,
        families = emptyList(),
        outcomes = false,
    )
}

/** Closes as (x, y) fractions: x by position in the window, y 0 at the top (the high). */
data class PriceLineData(
    val label: String,
    val points: List<Pair<Float, Float>>,
    val firstTime: Long,
    val lastTime: Long,
    val lastClose: Double,
    val low: Double,
    val high: Double,
)

/** Null when the window holds fewer than two finite closes: nothing is drawn rather than a guess. */
fun priceLine(c: IntelChartDto): PriceLineData? {
    val pairs = c.bars.t.zip(c.bars.close).filter { it.second.isFinite() }
    if (pairs.size < 2) return null
    val lo = pairs.minOf { it.second }
    val hi = pairs.maxOf { it.second }
    val span = (hi - lo).takeIf { it > 0 } ?: 1.0
    val last = pairs.size - 1
    return PriceLineData(
        label = "${c.instrument} ${c.timeframe} ${c.dataset}",
        points = pairs.mapIndexed { i, (_, close) -> i / last.toFloat() to ((hi - close) / span).toFloat() },
        firstTime = pairs.first().first,
        lastTime = pairs.last().first,
        lastClose = pairs.last().second,
        low = lo,
        high = hi,
    )
}

fun priceLineText(line: PriceLineData): String =
    "${line.label}: ${line.points.size} closed bars ${utcText(line.firstTime)} - ${utcText(line.lastTime)}; " +
        "last close ${"%.6g".format(line.lastClose)}, range ${"%.6g".format(line.low)} - ${"%.6g".format(line.high)}"

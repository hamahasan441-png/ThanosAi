package ai.thanos.core.network

import java.time.Duration
import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonNull
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.booleanOrNull
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.doubleOrNull
import kotlinx.serialization.json.intOrNull
import kotlinx.serialization.json.put
import okhttp3.MediaType.Companion.toMediaType
import retrofit2.Retrofit
import retrofit2.converter.kotlinx.serialization.asConverterFactory
import retrofit2.http.Body
import retrofit2.http.GET
import retrofit2.http.POST
import retrofit2.http.Path
import retrofit2.http.Query

// Master plan v1.0 (THANOS Command): test bench, command summary, improve loop,
// acquire-best and focus-run. JSON stays in :core:network; screens get strings
// and typed chart data. Every number comes from a stored immutable report.

@Serializable
data class QuantTestRequestDto(
    val instrument: String,
    val timeframe: String,
    val window: String = "1y",
    @SerialName("strategy_ref") val strategyRef: JsonObject? = null,
    @SerialName("risk_per_trade") val riskPerTrade: Double = 0.01,
    val assumptions: JsonObject = defaultAssumptions(),
    val depth: String = "quick",
)

fun defaultAssumptions(): JsonObject = buildJsonObject {
    put("commission_rate", 0.0)
    put("slippage", 0.0)
}

fun strategyRefSpec(specJson: String): JsonObject = buildJsonObject {
    put("spec", Json.parseToJsonElement(specJson))
}

fun strategyRefDna(dnaId: String): JsonObject = buildJsonObject { put("dna_id", dnaId.trim()) }

fun strategyRefIdea(candidateId: String): JsonObject = buildJsonObject { put("idea_candidate_id", candidateId.trim()) }

@Serializable
data class QuantTestRecordDto(
    @SerialName("test_id") val testId: String = "",
    @SerialName("id") val idAlt: String = "",
    val state: String = "",
    val status: String = "",
    val stage: String = "queued",
    val progress: Double? = null,
    val instrument: String = "",
    val timeframe: String = "",
    val window: String = "",
    val depth: String = "",
    val kind: String = "",
    val origin: String = "",
    val verdict: String = "",
    val error: String? = null,
    @SerialName("report_hash") val reportHash: String? = null,
    @SerialName("deterministic_hash") val deterministicHash: String? = null,
    @SerialName("request_hash") val requestHash: String? = null,
    @SerialName("repeat_of") val repeatOf: String? = null,
    @SerialName("created_at") val createdAt: Double? = null,
) {
    val id: String get() = testId.ifBlank { idAlt }
    val effectiveState: String get() = state.ifBlank { status }
}

@Serializable
data class QuantTestListDto(val tests: List<QuantTestRecordDto> = emptyList())

@Serializable
data class TestReportDto(
    @SerialName("test_id") val testId: String = "",
    @SerialName("report_hash") val reportHash: String = "",
    @SerialName("deterministic_hash") val deterministicHash: String = "",
    val kind: String = "",
    val origin: String = "",
    val instrument: String = "",
    val timeframe: String = "",
    val window: String = "",
    val verdict: String = "",
    val sections: JsonObject = JsonObject(emptyMap()),
    val data: JsonElement = JsonNull,
    val performance: JsonElement = JsonNull,
    val risk: JsonElement = JsonNull,
    val costs: JsonElement = JsonNull,
    val stress: JsonElement = JsonNull,
    val charts: JsonElement = JsonNull,
    val limitations: List<String> = emptyList(),
)

@Serializable
data class ReproduceDto(
    @SerialName("test_id") val testId: String = "",
    @SerialName("report_hash") val reportHash: String = "",
    @SerialName("deterministic_hash") val deterministicHash: String = "",
    val same: Boolean = false,
    val message: String = "",
)

@Serializable
data class CommandSummaryDto(
    val focus: List<QuantFocusDto> = emptyList(),
    val targets: List<FocusTargetDto> = emptyList(),
    val robust: Int = 0,
    val rejected: Int = 0,
    val running: Int = 0,
    @SerialName("latest_report") val latestReport: QuantTestRecordDto? = null,
    val status: String = "",
)

@Serializable
data class AcquireBestRequestDto(
    val instrument: String,
    val timeframe: String,
    val window: String = "1y",
    val needs: List<String> = emptyList(),
    val follow: Boolean = false,
)

@Serializable
data class AcquireBestDto(
    val plan: JsonObject = JsonObject(emptyMap()),
    val acquisitions: List<QuantAcquisitionDto> = emptyList(),
    val created: Boolean = false,
    val follow: JsonElement = JsonNull,
    val notes: List<String> = emptyList(),
)

@Serializable
data class AcquireBestStatusDto(
    val state: String = "",
    val acquisitions: List<QuantAcquisitionDto> = emptyList(),
    val partial: JsonElement = JsonNull,
    @SerialName("can_resume") val canResume: Boolean = false,
)

@Serializable
data class FocusRunDto(
    val state: String = "",
    val message: String = "",
    val acquisition: JsonElement = JsonNull,
    val feed: JsonElement = JsonNull,
    val program: JsonElement = JsonNull,
)

@Serializable
data class ImproveSummaryDto(
    val failures: List<JsonElement> = emptyList(),
    @SerialName("negative_knowledge") val negativeKnowledge: List<JsonElement> = emptyList(),
    @SerialName("eligible_parents") val eligibleParents: List<JsonElement> = emptyList(),
    @SerialName("open_proposals") val openProposals: List<JsonElement> = emptyList(),
    @SerialName("gate_reason") val gateReason: String = "",
    @SerialName("can_mutate") val canMutate: Boolean = false,
    val notes: List<String> = emptyList(),
)

@Serializable
data class ImproveSummaryEnvelopeDto(
    val summary: ImproveSummaryDto = ImproveSummaryDto(),
)

interface CommandApi {
    @POST("quant/tests")
    suspend fun createTest(@Body body: QuantTestRequestDto): QuantTestRecordDto

    @GET("quant/tests")
    suspend fun tests(@Query("limit") limit: Int = 20): QuantTestListDto

    @GET("quant/tests/{id}")
    suspend fun test(@Path("id") id: String): QuantTestRecordDto

    @GET("quant/tests/{id}/report")
    suspend fun report(@Path("id") id: String): TestReportDto

    @POST("quant/tests/{id}/reproduce")
    suspend fun reproduce(@Path("id") id: String): ReproduceDto

    @GET("quant/command/summary")
    suspend fun commandSummary(): CommandSummaryDto

    @GET("infinity/improve/summary")
    suspend fun improveSummary(): JsonElement

    @POST("infinity/focus-run")
    suspend fun focusRun(): FocusRunDto

    @POST("quant/acquire-best")
    suspend fun acquireBest(@Body body: AcquireBestRequestDto): AcquireBestDto

    @GET("quant/acquire-best/status")
    suspend fun acquireBestStatus(@Query("ids") ids: String): AcquireBestStatusDto
}

/** Display model derived only from the stored report DTO. */
data class TestReportView(
    val testId: String,
    val reportHash: String,
    val deterministicHash: String,
    val kind: String,
    val origin: String,
    val symbol: String,
    val timeframe: String,
    val window: String,
    val verdict: String,
    val notLive: Boolean = true,
    val dataLines: List<String> = emptyList(),
    val performanceLines: List<String> = emptyList(),
    val riskLines: List<String> = emptyList(),
    val costLines: List<String> = emptyList(),
    val stressLines: List<String> = emptyList(),
    val limitationLines: List<String> = emptyList(),
    val equity: List<Pair<Int, Double>> = emptyList(),
    val priceBars: List<ReportBar> = emptyList(),
    val priceMarks: List<ReportMark> = emptyList(),
    val priceDescription: String = "",
    val histogram: List<Pair<String, Double>> = emptyList(),
    val regimeNote: String = "",
    val maxDrawdown: String = "-",
    val winRate: String = "-",
    val trades: String = "-",
    val source: String = "unknown",
    val singleSource: Boolean? = null,
) {
    val verdictTone: String
        get() = when {
            verdict.contains("PAPER ELIGIBLE", ignoreCase = true) -> "robust"
            verdict.contains("HISTORICAL", ignoreCase = true) -> "neutral"
            else -> "rejected"
        }

    /** Text rendered on the shareable result card; tests assert hash and caveats are present. */
    fun shareText(): String = buildString {
        appendLine("$symbol $timeframe $window")
        appendLine(verdict.ifBlank { "HISTORICAL ONLY" })
        appendLine("NOT LIVE")
        appendLine("Max DD $maxDrawdown · Win rate $winRate · $trades trades")
        appendLine("Source: $source" + when (singleSource) {
            true -> " (single source)"
            false -> " (crosschecked)"
            null -> ""
        })
        appendLine("Report hash ${reportHash.take(16).ifBlank { "n/a" }}")
        append("Historical simulation only. Not live trading.")
    }
}

data class ReportBar(val index: Int, val open: Double, val high: Double, val low: Double, val close: Double)
data class ReportMark(val index: Int, val price: Double, val entry: Boolean, val long: Boolean)

private fun primitive(v: JsonElement?): JsonPrimitive? = v as? JsonPrimitive
private fun str(v: JsonElement?): String? = primitive(v)?.takeUnless { it is JsonNull }?.content
private fun num(v: JsonElement?): Double? = primitive(v)?.doubleOrNull
private fun bool(v: JsonElement?): Boolean? = primitive(v)?.booleanOrNull
private fun int(v: JsonElement?): Int? = primitive(v)?.intOrNull

private fun display(v: JsonElement?): String = when (v) {
    null, is JsonNull -> "-"
    is JsonPrimitive -> v.content
    is JsonArray -> v.joinToString(", ") { display(it) }
    is JsonObject -> v.entries.take(6).joinToString("; ") { "${it.key}: ${display(it.value)}" }
}

private fun flattenLines(prefix: String, e: JsonElement?, out: MutableList<String>) {
    when (e) {
        null, is JsonNull -> Unit
        is JsonPrimitive -> out += "$prefix: ${e.content}"
        is JsonArray -> if (e.all { it is JsonPrimitive }) {
            if (e.isNotEmpty()) out += "$prefix: " + e.joinToString(", ") { display(it) }
        } else {
            e.take(12).forEachIndexed { i, item -> flattenLines("$prefix ${i + 1}", item, out) }
        }
        is JsonObject -> e.entries.forEach { (k, v) ->
            when (v) {
                is JsonObject -> flattenLines(if (prefix.isEmpty()) k else "$prefix.$k", v, out)
                else -> if (out.size < 60) out += "${if (prefix.isEmpty()) k else "$prefix.$k"}: ${display(v)}"
            }
        }
    }
}

private fun sectionLines(e: JsonElement?): List<String> {
    val out = mutableListOf<String>()
    flattenLines("", e, out)
    return out
}

private fun pairsFrom(e: JsonElement?): List<Pair<Int, Double>> {
    val arr = e as? JsonArray ?: return emptyList()
    return arr.mapNotNull { item ->
        when (item) {
            is JsonArray -> {
                val x = int(item.getOrNull(0)) ?: return@mapNotNull null
                val y = num(item.getOrNull(1)) ?: return@mapNotNull null
                x to y
            }
            is JsonObject -> {
                val x = int(item["x"] ?: item["t"] ?: item["index"]) ?: return@mapNotNull null
                val y = num(item["y"] ?: item["equity"] ?: item["value"] ?: item["equity_after"]) ?: return@mapNotNull null
                x to y
            }
            else -> null
        }
    }
}

private fun barsFrom(e: JsonElement?): List<ReportBar> {
    val arr = e as? JsonArray ?: return emptyList()
    return arr.mapNotNull { item ->
        val o = item as? JsonObject ?: return@mapNotNull null
        val index = int(o["index"] ?: o["t"] ?: o["time"]) ?: return@mapNotNull null
        val open = num(o["open"]) ?: return@mapNotNull null
        val high = num(o["high"]) ?: open
        val low = num(o["low"]) ?: open
        val close = num(o["close"]) ?: open
        ReportBar(index, open, high, low, close)
    }
}

private fun marksFrom(e: JsonElement?): List<ReportMark> {
    val arr = e as? JsonArray ?: return emptyList()
    val out = mutableListOf<ReportMark>()
    for (item in arr.take(12)) {
        val o = item as? JsonObject ?: continue
        if (o.containsKey("entry_index") || o.containsKey("entry_price")) {
            val long = (str(o["direction"]) == "long") || (int(o["direction"]) == 1) || (bool(o["long"]) ?: true)
            int(o["entry_index"])?.let { idx -> num(o["entry_price"])?.let { p -> out += ReportMark(idx, p, true, long) } }
            int(o["exit_index"])?.let { idx -> num(o["exit_price"])?.let { p -> out += ReportMark(idx, p, false, long) } }
        } else {
            val idx = int(o["index"]) ?: continue
            val price = num(o["price"]) ?: continue
            out += ReportMark(idx, price, bool(o["entry"]) ?: true, bool(o["long"]) ?: true)
        }
    }
    return out
}

private fun histogramFrom(e: JsonElement?): List<Pair<String, Double>> {
    val arr = e as? JsonArray ?: return emptyList()
    return arr.mapNotNull { item ->
        when (item) {
            is JsonObject -> {
                val label = str(item["label"] ?: item["bin"]) ?: return@mapNotNull null
                val value = num(item["count"] ?: item["value"]) ?: return@mapNotNull null
                label to value
            }
            is JsonPrimitive -> (item.intOrNull?.toString() ?: item.content) to (item.doubleOrNull ?: return@mapNotNull null)
            else -> null
        }
    }
}

/**
 * Turns the stored report DTO into strings and chart data for the Result UI.
 * Sections are read from `sections` when present, otherwise from the top-level
 * `data`/`performance`/`risk`/`costs`/`stress`/`charts` keys. The UI performs
 * no arithmetic: every displayed number is read from the report.
 */
fun reportView(dto: TestReportDto): TestReportView {
    val sections = dto.sections
    fun section(name: String, top: JsonElement): JsonElement =
        sections[name]?.takeUnless { it is JsonNull } ?: top

    val data = section("data", dto.data)
    val performance = section("performance", dto.performance)
    val risk = section("risk", dto.risk)
    val costs = section("costs", dto.costs)
    val stress = section("stress", dto.stress)
    val charts = section("charts", dto.charts) as? JsonObject ?: JsonObject(emptyMap())

    val perfObj = (performance as? JsonObject)?.let { it["metrics"] as? JsonObject ?: it } ?: JsonObject(emptyMap())
    val dataObj = data as? JsonObject ?: JsonObject(emptyMap())
    val verdictObj = sections["verdict"]

    val verdict = dto.verdict.ifBlank {
        (verdictObj as? JsonObject)?.let { str(it["label"] ?: it["verdict"]) }
            ?: str(verdictObj) ?: "HISTORICAL ONLY"
    }

    val equity = pairsFrom(charts["equity"])
    val priceChart = charts["price_entries"] as? JsonObject
    val priceBars = barsFrom(priceChart?.get("bars") ?: priceChart?.get("candles"))
    val priceMarks = marksFrom(priceChart?.get("trades") ?: priceChart?.get("entries") ?: priceChart?.get("marks"))
    val histogram = histogramFrom(charts["histogram"])
    val regime = charts["regime_strip"]
    val regimeNote = when {
        regime == null || regime is JsonNull -> "Regime strip omitted: no regime lanes exist for this dataset."
        else -> str((regime as? JsonObject)?.get("note")) ?: "Regime strip included in the report."
    }

    val sources = dataObj["sources"]
    val sourceName = when (sources) {
        is JsonArray -> (sources.firstOrNull() as? JsonObject)?.let {
            str(it["provider"]) ?: str(it["provider_id"]) ?: str(it["source"])
        } ?: str(dataObj["source"])
        is JsonObject -> str(sources["provider"]) ?: str(sources["provider_id"])
        else -> str(dataObj["source"]) ?: str(dataObj["best_source"])
    } ?: "unknown"

    val singleSource = bool(dataObj["single_source"])
    val symbol = dto.instrument.ifBlank { str(dataObj["instrument"]) ?: str(dataObj["symbol"]) ?: "" }
    val timeframe = dto.timeframe.ifBlank { str(dataObj["timeframe"]) ?: "" }
    val window = dto.window.ifBlank { str(dataObj["window"]) ?: str(dataObj["range"]) ?: "" }

    fun metric(vararg keys: String): String =
        keys.firstNotNullOfOrNull { k -> perfObj[k]?.let { display(it) } } ?: "-"

    return TestReportView(
        testId = dto.testId.ifBlank { str(dataObj["test_id"]) ?: "" },
        reportHash = dto.reportHash,
        deterministicHash = dto.deterministicHash,
        kind = dto.kind.ifBlank { str(dataObj["kind"]) ?: "" },
        origin = dto.origin.ifBlank { str(dataObj["origin"]) ?: "" },
        symbol = symbol,
        timeframe = timeframe,
        window = window,
        verdict = verdict,
        notLive = true,
        dataLines = sectionLines(data),
        performanceLines = sectionLines(performance),
        riskLines = sectionLines(risk),
        costLines = sectionLines(costs),
        stressLines = sectionLines(stress),
        limitationLines = dto.limitations,
        equity = equity,
        priceBars = priceBars,
        priceMarks = priceMarks,
        priceDescription = if (priceBars.isEmpty()) "Price with entries: no sample window in this report"
            else "Price window with ${priceMarks.count { it.entry }} entries and ${priceMarks.count { !it.entry }} exits",
        histogram = histogram,
        regimeNote = regimeNote,
        maxDrawdown = metric("max_drawdown", "max_dd"),
        winRate = metric("win_rate"),
        trades = metric("trades"),
        source = sourceName,
        singleSource = singleSource,
    )
}

fun summaryLines(s: CommandSummaryDto): List<String> = listOf(
    "Robust ${s.robust} · Rejected ${s.rejected} · Running ${s.running}",
)

fun improveSummaryFrom(raw: JsonElement): ImproveSummaryDto = runCatching {
    val obj = raw as? JsonObject ?: return@runCatching ImproveSummaryDto()
    val inner = obj["summary"] as? JsonObject ?: obj
    val json = Json { ignoreUnknownKeys = true }
    json.decodeFromString(ImproveSummaryDto.serializer(), inner.toString())
}.getOrElse { ImproveSummaryDto() }

class RetrofitCommandApiFactory {
    fun create(baseUrl: String, callTimeoutSeconds: Long = 60): CommandApi {
        require(callTimeoutSeconds in 1..600) { "call timeout must be 1..600 seconds" }
        val client = secureClientBuilder()
            .callTimeout(Duration.ofSeconds(callTimeoutSeconds))
            .build()
        val normalized = if (baseUrl.endsWith("/")) baseUrl else "$baseUrl/"
        validateBaseUrl(normalized)
        val json = Json { ignoreUnknownKeys = true }
        val retrofit = Retrofit.Builder()
            .baseUrl(normalized)
            .client(client)
            .addConverterFactory(json.asConverterFactory("application/json".toMediaType()))
            .build()
        return retrofit.create(CommandApi::class.java)
    }
}

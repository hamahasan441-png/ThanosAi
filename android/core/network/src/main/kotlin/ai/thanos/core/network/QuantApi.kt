package ai.thanos.core.network

import java.time.Duration
import java.time.Instant
import java.time.ZoneOffset
import java.time.format.DateTimeFormatter
import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonNull
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonArray
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.put
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import retrofit2.Retrofit
import retrofit2.converter.kotlinx.serialization.asConverterFactory
import retrofit2.http.Body
import retrofit2.http.GET
import retrofit2.http.POST
import retrofit2.http.Path
import retrofit2.http.Query

// ------------------------------------------------------------------ DTOs
// Field names follow /api/v1/quant. JSON stays in this module: callers get
// typed DTOs and the plain-text helpers below.

@Serializable
data class QuantLimitsDto(
    @SerialName("max_concurrent_acquisitions") val maxConcurrentAcquisitions: Int = 0,
    @SerialName("max_bars_per_acquisition") val maxBarsPerAcquisition: Long = 0,
    @SerialName("max_concurrent_runs") val maxConcurrentRuns: Int = 0,
    @SerialName("max_units_per_run") val maxUnitsPerRun: Int = 0,
    @SerialName("batch_seconds") val batchSeconds: Double = 0.0,
)

@Serializable
data class QuantStatusDto(
    val status: String = "",
    val reason: String? = null,
    val execution: String = "",
    val providers: List<String> = emptyList(),
    @SerialName("mt5_import") val mt5Import: String = "",
    val limits: QuantLimitsDto? = null,
    @SerialName("metadata_version") val metadataVersion: String = "",
    @SerialName("followable_providers") val followableProviders: List<String> = emptyList(),
)

@Serializable
data class QuantProviderDto(
    @SerialName("provider_id") val providerId: String = "",
    val name: String = "",
    @SerialName("asset_classes") val assetClasses: List<String> = emptyList(),
    @SerialName("data_types") val dataTypes: List<String> = emptyList(),
    val timeframes: List<String> = emptyList(),
    @SerialName("historical_coverage") val coverage: String = "",
    val authentication: String = "",
    @SerialName("rate_limit") val rateLimit: String = "",
    val configured: Boolean = false,
    @SerialName("configuration_note") val configurationNote: String = "",
    val notes: String = "",
    val state: String = "",
    @SerialName("last_success_at") val lastSuccessAt: Double? = null,
    @SerialName("last_failure_at") val lastFailureAt: Double? = null,
    @SerialName("last_failure_kind") val lastFailureKind: String? = null,
    @SerialName("live_tested") val liveTested: Boolean = false,
    val instruments: List<String> = emptyList(),
)

@Serializable
data class QuantProviderListDto(val providers: List<QuantProviderDto> = emptyList())

@Serializable
data class QuantProviderSymbolDto(
    @SerialName("provider_id") val providerId: String = "",
    val symbol: String = "",
    @SerialName("price_side") val priceSide: String = "",
    val timeframes: List<String> = emptyList(),
)

@Serializable
data class QuantInstrumentDto(
    val symbol: String = "",
    val name: String = "",
    @SerialName("asset_class") val assetClass: String = "",
    @SerialName("tick_size") val tickSize: Double = 0.0,
    val session: String = "",
    @SerialName("contract_size") val contractSize: Double? = null,
    val providers: List<QuantProviderSymbolDto> = emptyList(),
    @SerialName("supported_timeframes") val supportedTimeframes: List<String> = emptyList(),
    @SerialName("data_types") val dataTypes: List<String> = emptyList(),
)

@Serializable
data class QuantInstrumentListDto(
    @SerialName("metadata_version") val metadataVersion: String = "",
    val instruments: List<QuantInstrumentDto> = emptyList(),
)

@Serializable
data class QuantAcquisitionDto(
    @SerialName("acquisition_id") val acquisitionId: String = "",
    @SerialName("provider_id") val providerId: String = "",
    val instrument: String = "",
    val timeframe: String = "",
    val start: Long = 0,
    val end: Long = 0,
    val status: String = "",
    @SerialName("cancel_requested") val cancelRequested: Boolean = false,
    @SerialName("chunks_total") val chunksTotal: Int = 0,
    @SerialName("chunks_done") val chunksDone: Int = 0,
    val rows: Long = 0,
    val error: String? = null,
    @SerialName("dataset_id") val datasetId: String? = null,
    @SerialName("dataset_version") val datasetVersion: String? = null,
    @SerialName("workflow_run_id") val workflowRunId: String? = null,
    val live: Boolean = false,
    val report: JsonElement = JsonNull,
    @SerialName("chunk_status") val chunkStatus: Map<String, Int> = emptyMap(),
)

@Serializable
data class QuantAcquisitionCreatedDto(val created: Boolean = false, val acquisition: QuantAcquisitionDto)

@Serializable
data class QuantAcquisitionListDto(val acquisitions: List<QuantAcquisitionDto> = emptyList())

@Serializable
data class QuantDatasetDto(
    @SerialName("dataset_id") val datasetId: String = "",
    val version: String = "",
    val instrument: String = "",
    val timeframe: String = "",
    val rows: Long = 0,
    val start: Long? = null,
    val end: Long? = null,
    val source: String = "",
    val series: String = "",
    @SerialName("quality_state") val qualityState: String = "",
    val provider: String? = null,
    @SerialName("has_provenance") val hasProvenance: Boolean = false,
)

@Serializable
data class QuantDatasetListDto(val datasets: List<QuantDatasetDto> = emptyList())

@Serializable
data class QuantFindingDto(
    @SerialName("rule_id") val ruleId: String = "",
    val dimension: String = "",
    val severity: String = "",
    val count: Int = 0,
    val evidence: String = "",
    @SerialName("research_impact") val researchImpact: String = "",
    @SerialName("suggested_investigation") val suggestedInvestigation: String = "",
)

@Serializable
data class QuantDimensionDto(val score: Double = 0.0, val status: String = "", val findings: Int = 0)

@Serializable
data class QuantEligibilityDto(val eligible: Boolean = false, val reasons: List<String> = emptyList())

@Serializable
data class QuantQualityDto(
    val state: String = "",
    @SerialName("aggregate_score") val aggregateScore: Double = 0.0,
    @SerialName("critical_failures") val criticalFailures: List<String> = emptyList(),
    @SerialName("validation_version") val validationVersion: String = "",
    val rows: Long = 0,
    val dimensions: Map<String, QuantDimensionDto> = emptyMap(),
    val findings: List<QuantFindingDto> = emptyList(),
    val eligibility: Map<String, QuantEligibilityDto> = emptyMap(),
)

@Serializable
data class QuantProvenanceDto(
    @SerialName("provider_id") val providerId: String = "",
    @SerialName("acquisition_id") val acquisitionId: String? = null,
    @SerialName("raw_hash") val rawHash: String = "",
    @SerialName("normalized_hash") val normalizedHash: String = "",
    @SerialName("code_version") val codeVersion: String = "",
    @SerialName("normalization_version") val normalizationVersion: String = "",
    @SerialName("validation_version") val validationVersion: String = "",
    val parent: String? = null,
)

@Serializable
data class QuantLineageDto(
    val dataset: String = "",
    val provenance: QuantProvenanceDto? = null,
    @SerialName("used_by_experiments") val usedByExperiments: List<String> = emptyList(),
)

@Serializable
data class QuantExperimentSummaryDto(
    @SerialName("experiment_id") val experimentId: String = "",
    val name: String = "",
    val kind: String = "",
    @SerialName("config_hash") val configHash: String = "",
    @SerialName("repeat_of") val repeatOf: String? = null,
)

@Serializable
data class QuantExperimentListDto(val experiments: List<QuantExperimentSummaryDto> = emptyList())

@Serializable
data class QuantRunDto(
    @SerialName("run_id") val runId: String = "",
    @SerialName("experiment_id") val experimentId: String = "",
    val status: String = "",
    @SerialName("units_total") val unitsTotal: Int = 0,
    @SerialName("units_done") val unitsDone: Int = 0,
    val error: String? = null,
    @SerialName("workflow_run_id") val workflowRunId: String? = null,
)

@Serializable
data class QuantReportSourceDto(
    val dataset: String = "",
    @SerialName("dataset_hash") val datasetHash: String = "",
    val instrument: String = "",
    val timeframe: String = "",
    val provider: String? = null,
    @SerialName("raw_hash") val rawHash: String? = null,
    @SerialName("quality_state") val qualityState: String? = null,
    @SerialName("quality_warnings") val qualityWarnings: List<String> = emptyList(),
)

@Serializable
data class QuantReportDto(
    @SerialName("experiment_id") val experimentId: String = "",
    val name: String = "",
    val kind: String = "",
    val hypothesis: String = "",
    val sources: List<QuantReportSourceDto> = emptyList(),
    @SerialName("code_version") val codeVersion: String = "",
    @SerialName("config_hash") val configHash: String = "",
    val parameters: JsonElement = JsonNull,
    val result: JsonElement = JsonNull,
    @SerialName("repeat_of") val repeatOf: String? = null,
    val limitations: List<String> = emptyList(),
    val status: String = "",
)

@Serializable
data class QuantComparisonIssueDto(
    @SerialName("experiment_id") val experimentId: String = "",
    val field: String = "",
    val detail: String = "",
)

@Serializable
data class QuantComparisonDto(
    @SerialName("comparison_id") val comparisonId: String = "",
    @SerialName("experiment_ids") val experimentIds: List<String> = emptyList(),
    val compatible: Boolean = false,
    val issues: List<QuantComparisonIssueDto> = emptyList(),
    val rows: List<JsonObject> = emptyList(),
    val note: String = "",
)

@Serializable
data class QuantAcquisitionRequestDto(
    @SerialName("provider_id") val providerId: String,
    val instrument: String,
    val timeframe: String,
    val start: String,
    val end: String,
)

// M19 live feeds: /quant/feeds. A feed records closed bars only and never places orders.
@Serializable
data class QuantFeedGapDto(
    @SerialName("segment_seq") val segmentSeq: Int = 0,
    val start: Long = 0,
    val end: Long = 0,
    val kind: String = "",
    val reason: String = "",
)

@Serializable
data class QuantGapCountDto(val count: Int = 0, val seconds: Long = 0)

@Serializable
data class QuantFeedSnapshotDto(
    val seq: Int = 0,
    @SerialName("dataset_id") val datasetId: String = "",
    val version: String = "",
    val rows: Long = 0,
    val start: Long = 0,
    val end: Long = 0,
    val segments: Int = 0,
    val gaps: Int = 0,
    @SerialName("quality_state") val qualityState: String = "",
    val parent: String? = null,
)

@Serializable
data class QuantFeedInFlightDto(
    @SerialName("acquisition_id") val acquisitionId: String = "",
    val status: String = "",
    @SerialName("chunks_done") val chunksDone: Int = 0,
    @SerialName("chunks_total") val chunksTotal: Int = 0,
)

@Serializable
data class QuantFeedDto(
    @SerialName("feed_id") val feedId: String = "",
    @SerialName("provider_id") val providerId: String = "",
    val instrument: String = "",
    val timeframe: String = "",
    val status: String = "",
    val start: Long = 0,
    val cursor: Long = 0,
    @SerialName("poll_s") val pollS: Double = 0.0,
    @SerialName("settle_s") val settleS: Long = 0,
    val segments: Int = 0,
    val rows: Long = 0,
    val gaps: Int = 0,
    val snapshots: Int = 0,
    @SerialName("rows_since_snapshot") val rowsSinceSnapshot: Long = 0,
    @SerialName("last_snapshot") val lastSnapshot: String? = null,
    @SerialName("last_poll_at") val lastPollAt: Double? = null,
    @SerialName("last_note") val lastNote: String = "",
    @SerialName("in_flight") val inFlight: QuantFeedInFlightDto? = null,
    @SerialName("gap_log") val gapLog: List<QuantFeedGapDto> = emptyList(),
    @SerialName("gap_summary") val gapSummary: Map<String, QuantGapCountDto> = emptyMap(),
    @SerialName("snapshot_log") val snapshotLog: List<QuantFeedSnapshotDto> = emptyList(),
    @SerialName("places_orders") val placesOrders: Boolean = false,
)

@Serializable
data class QuantFeedListDto(val feeds: List<QuantFeedDto> = emptyList())

@Serializable
data class QuantFeedCreatedDto(val created: Boolean = false, val feed: QuantFeedDto)

@Serializable
data class QuantFeedRequestDto(
    @SerialName("provider_id") val providerId: String,
    val instrument: String,
    val timeframe: String,
    @SerialName("backfill_days") val backfillDays: Double,
    @SerialName("poll_s") val pollS: Double,
)

@Serializable
data class QuantComparisonRequestDto(@SerialName("experiment_ids") val experimentIds: List<String>)

// -------------------------------------------------------------------- API
interface QuantApi {
    @GET("quant/status")
    suspend fun status(): QuantStatusDto

    @GET("quant/providers")
    suspend fun providers(): QuantProviderListDto

    @GET("quant/instruments")
    suspend fun instruments(): QuantInstrumentListDto

    @GET("quant/acquisitions")
    suspend fun acquisitions(@Query("limit") limit: Int = 20): QuantAcquisitionListDto

    @POST("quant/acquisitions")
    suspend fun acquire(@Body body: QuantAcquisitionRequestDto): QuantAcquisitionCreatedDto

    @POST("quant/acquisitions/{id}/{action}")
    suspend fun acquisitionControl(@Path("id") id: String, @Path("action") action: String): QuantAcquisitionDto

    @GET("quant/feeds")
    suspend fun feeds(@Query("limit") limit: Int = 20): QuantFeedListDto

    @GET("quant/feeds/{id}")
    suspend fun feed(@Path("id") id: String): QuantFeedDto

    @POST("quant/feeds")
    suspend fun follow(@Body body: QuantFeedRequestDto): QuantFeedCreatedDto

    @POST("quant/feeds/{id}/{action}")
    suspend fun feedControl(@Path("id") id: String, @Path("action") action: String): QuantFeedDto

    @GET("quant/datasets")
    suspend fun datasets(): QuantDatasetListDto

    @GET("quant/datasets/{id}/{version}/quality")
    suspend fun quality(@Path("id") datasetId: String, @Path("version") version: String): QuantQualityDto

    @GET("quant/datasets/{id}/{version}/lineage")
    suspend fun lineage(@Path("id") datasetId: String, @Path("version") version: String): QuantLineageDto

    @GET("quant/experiments")
    suspend fun experiments(@Query("limit") limit: Int = 30): QuantExperimentListDto

    @POST("quant/experiments")
    suspend fun createExperiment(@Body body: JsonObject): QuantExperimentSummaryDto

    @POST("quant/experiments/{id}/run")
    suspend fun run(@Path("id") experimentId: String): QuantRunDto

    @GET("quant/runs/{id}")
    suspend fun runStatus(@Path("id") runId: String): QuantRunDto

    @GET("quant/experiments/{id}/report")
    suspend fun report(@Path("id") experimentId: String): QuantReportDto

    @POST("quant/comparisons")
    suspend fun compare(@Body body: QuantComparisonRequestDto): QuantComparisonDto
}

val AcquisitionActions = setOf("cancel", "resume")

val ExperimentKinds = listOf(
    "single", "multi_instrument", "multi_timeframe", "strategy_comparison", "parameter_sensitivity",
    "walk_forward", "out_of_sample", "robustness", "portfolio",
)

/** Workspace sections of the Quant Lab screen, in display order. */
val QuantSections = listOf("Backtest", "Data", "Datasets", "Acquire", "Live", "Experiments", "Reports", "AMQI X")

val FeedActions = setOf("pause", "resume", "stop", "snapshot")

fun quantSectionOrDefault(name: String?): String = QuantSections.firstOrNull { it == name } ?: QuantSections.first()

suspend fun QuantApi.controlAcquisition(id: String, action: String): QuantAcquisitionDto {
    require(action in AcquisitionActions) { "unknown acquisition action $action" }
    return acquisitionControl(id, action)
}

suspend fun QuantApi.controlFeed(id: String, action: String): QuantFeedDto {
    require(action in FeedActions) { "unknown feed action $action" }
    return feedControl(id, action)
}

/** Builds the follow request from what the user typed; minutes become seconds. */
fun feedRequest(provider: String, instrument: String, timeframe: String, backfillDays: String, pollMinutes: String):
    QuantFeedRequestDto {
    val days = backfillDays.trim().toDoubleOrNull()
    val minutes = pollMinutes.trim().toDoubleOrNull()
    require(days != null && days >= 0) { "backfill days must be a number, 0 or more" }
    require(minutes != null && minutes >= 1) { "poll minutes must be a number, 1 or more" }
    return QuantFeedRequestDto(provider.trim(), instrument.trim().uppercase(), timeframe.trim().uppercase(), days, minutes * 60)
}

/**
 * Builds the experiment request from plain values so callers need no JSON types.
 * [strategySpec] is the strategy JSON the user typed; [spread] null means
 * "use observed spreads", which the backend gate refuses for data without them.
 */
suspend fun QuantApi.createExperimentFrom(
    name: String,
    kind: String,
    datasets: List<Pair<String, String>>,
    strategySpec: String,
    spread: Double?,
    seed: Int = 0,
): QuantExperimentSummaryDto {
    require(kind in ExperimentKinds) { "unknown experiment kind $kind" }
    require(datasets.isNotEmpty()) { "choose at least one dataset" }
    val spec = parseSpec(strategySpec)
    val body = buildJsonObject {
        put("name", name.ifBlank { kind })
        put("kind", kind)
        put("seed", seed)
        put("datasets", buildJsonArray {
            datasets.forEach { (id, version) ->
                add(buildJsonObject { put("dataset_id", id); put("version", version) })
            }
        })
        put("strategies", buildJsonArray { add(buildJsonObject { put("name", "spec"); put("spec", spec) }) })
        put("execution", buildJsonObject { if (spread != null) put("spread", spread) })
    }
    return createExperiment(body)
}

// ---------------------------------------------------------- plain helpers
private val utcDay = DateTimeFormatter.ofPattern("yyyy-MM-dd HH:mm").withZone(ZoneOffset.UTC)

fun utcText(epochSeconds: Long?): String =
    if (epochSeconds == null) "n/a" else utcDay.format(Instant.ofEpochSecond(epochSeconds)) + " UTC"

fun statusLines(s: QuantStatusDto): List<String> = if (s.status != "configured") {
    listOf("Quant lab ${s.status}: ${s.reason ?: "no reason given"}")
} else {
    listOfNotNull(
        "Quant lab configured; execution ${s.execution}; MT5 import ${s.mt5Import}",
        s.limits?.let {
            "Limits: ${it.maxConcurrentAcquisitions} acquisitions, ${it.maxConcurrentRuns} runs, " +
                "${it.maxUnitsPerRun} units per run, ${it.batchSeconds.toInt()} s per batch"
        },
        "Instrument metadata ${s.metadataVersion}",
    )
}

fun providerLine(p: QuantProviderDto): String {
    val tested = if (p.liveTested) "live-tested" else "not live-tested"
    return "${p.name} [${p.state}, $tested] ${p.dataTypes.joinToString("/")} ${p.timeframes.joinToString(",")}" +
        if (p.configured) "" else " - ${p.configurationNote}"
}

fun instrumentLine(i: QuantInstrumentDto): String =
    "${i.symbol} ${i.assetClass} tick ${i.tickSize} ${i.session}; providers " +
        i.providers.joinToString { "${it.providerId}(${it.priceSide})" }

fun acquisitionLine(a: QuantAcquisitionDto): String {
    val progress = if (a.chunksTotal > 0) "${a.chunksDone}/${a.chunksTotal} chunks" else "no chunks"
    val tail = when {
        a.datasetVersion != null -> " -> ${a.datasetId}@${a.datasetVersion}"
        a.error != null -> " - ${a.error}"
        else -> ""
    }
    return "${a.instrument} ${a.timeframe} ${a.providerId} ${a.status} $progress ${a.rows} rows$tail"
}

/** Partial or failed data is never shown as usable. */
fun acquisitionUsable(a: QuantAcquisitionDto): Boolean = a.status == "completed" && a.datasetVersion != null

fun feedLine(f: QuantFeedDto): String =
    "${f.instrument} ${f.timeframe} ${f.providerId} ${f.status}: ${f.rows} rows to ${utcText(f.cursor)}, " +
        "${f.segments} segments, ${f.gaps} gaps, ${f.snapshots} snapshots"

/** The controls a feed in this state accepts; a snapshot needs rows it has not registered yet. */
fun feedActions(f: QuantFeedDto): List<String> = buildList {
    when (f.status) {
        "active" -> { add("pause"); add("stop") }
        "paused" -> { add("resume"); add("stop") }
    }
    if (f.rowsSinceSnapshot > 0) add("snapshot")
}

fun feedDetailLines(f: QuantFeedDto): List<String> = buildList {
    add(feedLine(f))
    add("Closed bars only: a range is read ${f.settleS / 60} min after it closes; polled every ${(f.pollS / 60).toInt()} min")
    add("Recorded ${utcText(f.start)} - ${utcText(f.cursor)}; ${f.rowsSinceSnapshot} rows since the last snapshot")
    f.inFlight?.let { add("In flight: ${it.acquisitionId} ${it.status} ${it.chunksDone}/${it.chunksTotal} chunks") }
    if (f.lastNote.isNotEmpty()) add("Last poll: ${f.lastNote}")
    f.gapSummary.toSortedMap().forEach { (kind, n) ->
        add("Gaps $kind: ${n.count}, ${n.seconds / 60} min in total; not filled")
    }
    f.gapLog.takeLast(10).forEach { add("  ${it.kind} ${utcText(it.start)} - ${utcText(it.end)}: ${it.reason}") }
    f.snapshotLog.forEach {
        add("Snapshot ${it.seq}: ${it.datasetId}@${it.version} ${it.rows} rows [${it.qualityState}]")
    }
    add(if (f.placesOrders) "WARNING: the server reports this feed places orders" else "Places no orders: market data only")
}

fun datasetLine(d: QuantDatasetDto): String =
    "${d.instrument} ${d.timeframe} ${d.rows} bars ${utcText(d.start)} - ${utcText(d.end)} " +
        "[${d.qualityState}] ${d.provider ?: d.source}"

fun qualityLines(q: QuantQualityDto): List<String> = buildList {
    add("State ${q.state}; score ${"%.1f".format(q.aggregateScore)}; validation ${q.validationVersion}")
    if (q.criticalFailures.isNotEmpty()) add("Critical: ${q.criticalFailures.joinToString()}")
    q.dimensions.toSortedMap().forEach { (k, v) -> add("$k: ${v.status} ${"%.1f".format(v.score)}") }
    q.eligibility.toSortedMap().forEach { (k, v) ->
        add("$k: " + if (v.eligible) "eligible" else "not eligible (${v.reasons.joinToString("; ")})")
    }
    q.findings.filter { it.severity != "info" }.take(10).forEach {
        add("${it.severity} ${it.ruleId}: ${it.evidence}")
    }
}

fun lineageLines(l: QuantLineageDto): List<String> {
    val p = l.provenance ?: return listOf("${l.dataset}: no Phase 11 provenance (registered before the lab)")
    return listOfNotNull(
        "${l.dataset} from ${p.providerId}" + (p.acquisitionId?.let { " acquisition $it" } ?: ""),
        "raw ${p.rawHash.take(16)} normalized ${p.normalizedHash.take(16)} code ${p.codeVersion}",
        p.parent?.let { "supersedes $it" },
        if (l.usedByExperiments.isEmpty()) null else "used by ${l.usedByExperiments.joinToString()}",
    )
}

private fun text(e: JsonElement?): String = when (e) {
    null, is JsonNull -> "n/a"
    is JsonPrimitive -> e.content
    else -> e.toString()
}

private fun obj(e: JsonElement?): JsonObject? = e as? JsonObject

/** Everything the report must show: source, hashes, versions, parameters, statistics,
 * warnings, limitations and reproducibility. */
fun reportLines(r: QuantReportDto): List<String> = buildList {
    add("${r.name} (${r.kind}) ${r.status}")
    if (r.hypothesis.isNotBlank()) add("Hypothesis: ${r.hypothesis}")
    r.sources.forEach {
        add("Source ${it.dataset} ${it.provider ?: "phase08"} hash ${it.datasetHash.take(16)} [${it.qualityState}]" +
            if (it.qualityWarnings.isEmpty()) "" else " warnings ${it.qualityWarnings.joinToString()}")
    }
    add("Code ${r.codeVersion}; config ${r.configHash.take(16)}" + (r.repeatOf?.let { "; repeat of $it" } ?: ""))
    obj(r.parameters)?.let { p -> add("Execution ${text(p["execution"])}; seed ${text(p["seed"])}") }
    val result = obj(r.result)
    if (result == null) {
        add("No result yet")
    } else {
        val stats = obj(result["statistics"])
        add("Evidence ${text(stats?.get("weakest_label"))} to ${text(stats?.get("strongest_label"))}; " +
            "tradability ${text(stats?.get("tradability"))}; trials ${text(stats?.get("effective_trials"))}")
        (result["units"] as? JsonArray)?.take(6)?.forEach { u ->
            val o = u.jsonObject
            val perf = obj(o["performance"])
            add("${text(o["strategy"])} ${text(o["window"])}: net ${text(perf?.get("net_return"))} " +
                "sharpe ${text(perf?.get("sharpe"))} maxDD ${text(perf?.get("max_drawdown"))} " +
                "trades ${text(perf?.get("trades"))} p ${text(o["p_value"])}")
        }
        (result["warnings"] as? JsonArray)?.forEach { add("Warning: ${text(it)}") }
        add("Reproducibility ${text(obj(result["reproducibility"])?.get("status"))}; result hash " +
            text(result["result_hash"]).take(16) + "; verified ${text(result["hash_verified"])}")
    }
    r.limitations.forEach { add("Limitation: $it") }
}

fun comparisonLines(c: QuantComparisonDto): List<String> = buildList {
    add(if (c.compatible) "Compatible inputs" else "INCOMPATIBLE inputs: do not compare the numbers")
    c.issues.forEach { add("${it.field}: ${it.detail}") }
    c.rows.forEach { row ->
        val units = row["units"] as? JsonArray
        val first = units?.firstOrNull() as? JsonObject
        add("${text(row["name"])}: net ${text(first?.get("net_return"))} sharpe ${text(first?.get("sharpe"))} " +
            "evidence ${text(obj(row["evidence"])?.get("weakest_label"))}")
    }
    add(c.note)
}

/** The state a section should show, from what the last load returned. */
fun quantViewState(loading: Boolean, offline: Boolean, error: String?, items: Int, partial: Boolean = false): String =
    when {
        loading -> "loading"
        offline -> "offline"
        error != null -> "error"
        partial -> "partial"
        items == 0 -> "empty"
        else -> "ready"
    }

class RetrofitQuantApiFactory {
    fun create(baseUrl: String): QuantApi {
        val client = secureClientBuilder()
            .callTimeout(Duration.ofSeconds(30))
            .build()
        val normalized = if (baseUrl.endsWith("/")) baseUrl else "$baseUrl/"
        validateBaseUrl(normalized)
        val retrofit = Retrofit.Builder()
            .baseUrl(normalized)
            .client(client)
            .addConverterFactory(discoveryJson.asConverterFactory("application/json".toMediaType()))
            .build()
        return retrofit.create(QuantApi::class.java)
    }
}

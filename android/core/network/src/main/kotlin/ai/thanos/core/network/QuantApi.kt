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
import retrofit2.http.PUT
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

/** The stored version an extension feed continues (M20); [error] when it cannot be read. */
@Serializable
data class QuantFeedBaseDto(
    val dataset: String = "",
    val rows: Long = 0,
    val start: Long? = null,
    val end: Long? = null,
    val accepted: Boolean = false,
    val error: String? = null,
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
    val extends: String? = null,
    val until: Long? = null,
    val base: QuantFeedBaseDto? = null,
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
    val extends: String? = null,
    val until: Long? = null,
)

// M20 data catalogue: /quant/catalogue and /quant/resolve read every source together.
@Serializable
data class QuantCapabilitiesDto(
    val spread: Boolean = false,
    val flow: Boolean = false,
    val ticks: Boolean = false,
    val follow: Boolean = false,
)

@Serializable
data class QuantSourceDto(
    @SerialName("provider_id") val providerId: String = "",
    @SerialName("provider_symbol") val providerSymbol: String = "",
    @SerialName("price_side") val priceSide: String = "",
    val capabilities: QuantCapabilitiesDto = QuantCapabilitiesDto(),
    val installed: Boolean = false,
    val configured: Boolean = false,
    @SerialName("live_tested") val liveTested: Boolean = false,
    @SerialName("historical_coverage") val historicalCoverage: String = "",
)

@Serializable
data class QuantCatalogueDatasetDto(
    val dataset: String = "",
    val rows: Long = 0,
    val start: Long? = null,
    val end: Long? = null,
    val series: String = "",
    val parent: String? = null,
    val accepted: Boolean = false,
    @SerialName("quality_state") val qualityState: String = "",
    val provider: String? = null,
    @SerialName("has_provenance") val hasProvenance: Boolean = false,
    val spread: Boolean = false,
    val flow: Boolean = false,
)

@Serializable
data class QuantCatalogueFeedDto(
    @SerialName("feed_id") val feedId: String = "",
    @SerialName("provider_id") val providerId: String = "",
    val status: String = "",
    val cursor: Long = 0,
    val extends: String? = null,
    val until: Long? = null,
    @SerialName("last_snapshot") val lastSnapshot: String? = null,
    val rows: Long = 0,
)

@Serializable
data class QuantCatalogueEntryDto(
    val instrument: String = "",
    @SerialName("asset_class") val assetClass: String? = null,
    val registered: Boolean = false,
    val timeframe: String = "",
    val sources: List<QuantSourceDto> = emptyList(),
    val datasets: List<QuantCatalogueDatasetDto> = emptyList(),
    val feeds: List<QuantCatalogueFeedDto> = emptyList(),
    val freshest: String? = null,
    @SerialName("freshest_end") val freshestEnd: Long? = null,
)

@Serializable
data class QuantCatalogueDto(
    @SerialName("metadata_version") val metadataVersion: String = "",
    val entries: List<QuantCatalogueEntryDto> = emptyList(),
    val note: String = "",
)

@Serializable
data class QuantResolveCandidateDto(
    @SerialName("provider_id") val providerId: String = "",
    val ok: Boolean = false,
    val missing: List<String> = emptyList(),
    val capabilities: QuantCapabilitiesDto = QuantCapabilitiesDto(),
    @SerialName("live_tested") val liveTested: Boolean = false,
    @SerialName("price_side") val priceSide: String = "",
)

@Serializable
data class QuantResolveDto(
    val instrument: String = "",
    val timeframe: String = "",
    val needs: List<String> = emptyList(),
    val chosen: String? = null,
    val reason: String = "",
    val candidates: List<QuantResolveCandidateDto> = emptyList(),
    @SerialName("stored_versions_covering") val storedVersionsCovering: List<String> = emptyList(),
)

@Serializable
data class QuantComparisonRequestDto(@SerialName("experiment_ids") val experimentIds: List<String>)

// M27 research focus: the pairs and timeframes the owner chose; at most three.
@Serializable
data class FocusTargetDto(val instrument: String = "", val timeframe: String = "")

@Serializable
data class FocusSourceDto(
    @SerialName("provider_id") val providerId: String = "",
    val native: Boolean = false,
    @SerialName("from_timeframe") val fromTimeframe: String = "",
    @SerialName("price_side") val priceSide: String = "",
    val configured: Boolean = false,
    val followable: Boolean = false,
    val coverage: String = "",
)

@Serializable
data class FocusTimeframeDto(val timeframe: String = "", val sources: List<FocusSourceDto> = emptyList())

@Serializable
data class FocusInstrumentDto(
    val instrument: String = "",
    val name: String = "",
    @SerialName("asset_class") val assetClass: String = "",
    val timeframes: List<FocusTimeframeDto> = emptyList(),
)

@Serializable
data class QuantFocusOptionsDto(
    @SerialName("max_targets") val maxTargets: Int = 3,
    val instruments: List<FocusInstrumentDto> = emptyList(),
)

@Serializable
data class FocusRecordDto(
    val seq: Int = 0,
    val targets: List<FocusTargetDto> = emptyList(),
    @SerialName("set_by") val setBy: String? = null,
    @SerialName("set_at") val setAt: Double? = null,
)

@Serializable
data class QuantFocusDto(
    val targets: List<FocusTargetDto> = emptyList(),
    @SerialName("set_by") val setBy: String? = null,
    @SerialName("set_at") val setAt: Double? = null,
    val history: List<FocusRecordDto> = emptyList(),
)

@Serializable
data class QuantFocusRequestDto(val targets: List<FocusTargetDto>)

@Serializable
data class FocusAcquireRequestDto(val days: Int = 90, val follow: Boolean = true)

@Serializable
data class FocusHistoryDto(
    val created: Boolean = false,
    val acquisition: QuantAcquisitionDto = QuantAcquisitionDto(),
    @SerialName("resample_to") val resampleTo: String? = null,
)

@Serializable
data class FocusFollowDto(val created: Boolean = false, val feed: QuantFeedDto = QuantFeedDto())

@Serializable
data class FocusAcquireDto(
    val target: FocusTargetDto = FocusTargetDto(),
    val history: FocusHistoryDto = FocusHistoryDto(),
    val follow: FocusFollowDto? = null,
    val notes: List<String> = emptyList(),
    @SerialName("research_started") val researchStarted: Boolean = false,
)

// M27 cross-source check: stored datasets of different sources and the ECB reference.
@Serializable
data class CrossCheckRequestDto(val instrument: String, val datasets: List<String>, val ecb: Boolean = true)

@Serializable
data class DiffStatsDto(
    val median: Double = 0.0,
    val p95: Double = 0.0,
    val max: Double = 0.0,
    @SerialName("max_at") val maxAt: Long = 0,
)

@Serializable
data class CrossSourceDto(
    val label: String = "",
    val source: String = "",
    val timeframe: String = "",
    val bars: Int = 0,
    val first: Long = 0,
    val last: Long = 0,
)

@Serializable
data class CrossPairDto(
    val a: String = "",
    val b: String = "",
    @SerialName("overlap_bars") val overlapBars: Int = 0,
    @SerialName("only_in_a") val onlyInA: Int = 0,
    @SerialName("only_in_b") val onlyInB: Int = 0,
    @SerialName("close_diff_bp") val closeDiffBp: DiffStatsDto? = null,
    @SerialName("close_diff_pips") val closeDiffPips: DiffStatsDto? = null,
    @SerialName("mean_signed_diff_bp") val meanSignedDiffBp: Double? = null,
    @SerialName("return_correlation") val returnCorrelation: Double? = null,
    val verdict: String = "",
    val reasons: List<String> = emptyList(),
    val reason: String? = null,
)

@Serializable
data class EcbSourceDto(
    val source: String = "",
    @SerialName("fixings_compared") val fixingsCompared: Int = 0,
    @SerialName("median_diff_bp") val medianDiffBp: Double? = null,
    @SerialName("max_diff_bp") val maxDiffBp: Double? = null,
    @SerialName("in_bar_range_share") val inBarRangeShare: Double? = null,
    val verdict: String = "",
    val reason: String? = null,
)

@Serializable
data class EcbCheckDto(
    val method: String = "",
    val fixing: String = "",
    @SerialName("by_source") val bySource: List<EcbSourceDto> = emptyList(),
)

@Serializable
data class CrossCheckDto(
    val instrument: String = "",
    val timeframe: String = "",
    val sources: List<CrossSourceDto> = emptyList(),
    val pairs: List<CrossPairDto> = emptyList(),
    val ecb: EcbCheckDto? = null,
    @SerialName("ecb_note") val ecbNote: String? = null,
    val notes: List<String> = emptyList(),
    @SerialName("holdout_cuts") val holdoutCuts: Map<String, Long?> = emptyMap(),
)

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

    @GET("quant/catalogue")
    suspend fun catalogue(@Query("instrument") instrument: String? = null): QuantCatalogueDto

    @GET("quant/resolve")
    suspend fun resolve(
        @Query("instrument") instrument: String,
        @Query("timeframe") timeframe: String,
        @Query("needs") needs: String = "",
        @Query("start") start: Long? = null,
        @Query("end") end: Long? = null,
    ): QuantResolveDto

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

    // M23: bounded computations on a dataset's research rows; use a client
    // made with a longer call timeout (see RetrofitQuantApiFactory).
    @POST("quant/microstructure")
    suspend fun microstructure(@Body body: MicrostructureRequestDto): MicrostructureDto

    @POST("intelligence/regimes/timeline")
    suspend fun regimeTimeline(@Body body: TimelineRequestDto): RegimeTimelineDto

    // M24: tick replay (paper only) and measured costs; use the longer-timeout client.
    @POST("quant/replays")
    suspend fun createReplay(@Body body: ReplayRequestDto): ReplayDto

    @GET("quant/replays")
    suspend fun replays(@Query("limit") limit: Int = 50): ReplayListDto

    @GET("quant/replays/{id}")
    suspend fun replay(@Path("id") replayId: String): ReplayDto

    @GET("quant/replays/{id}/frames")
    suspend fun replayFrames(
        @Path("id") replayId: String,
        @Query("from_ms") fromMs: Long? = null,
        @Query("span_ms") spanMs: Long = 3_600_000,
        @Query("max_frames") maxFrames: Int = 240,
    ): ReplayFramesDto

    @POST("quant/costs")
    suspend fun costs(@Body body: CostsRequestDto): CostsDto

    // M27: research focus (target pair and timeframe), target acquisition, cross-check.
    @GET("quant/focus/options")
    suspend fun focusOptions(): QuantFocusOptionsDto

    @GET("quant/focus")
    suspend fun focus(): QuantFocusDto

    @PUT("quant/focus")
    suspend fun setFocus(@Body body: QuantFocusRequestDto): QuantFocusDto

    @POST("quant/focus/{symbol}/acquire")
    suspend fun acquireTarget(@Path("symbol") symbol: String, @Body body: FocusAcquireRequestDto): FocusAcquireDto

    @POST("quant/crosscheck")
    suspend fun crossCheck(@Body body: CrossCheckRequestDto): CrossCheckDto
}

val AcquisitionActions = setOf("cancel", "resume")

val ExperimentKinds = listOf(
    "single", "multi_instrument", "multi_timeframe", "strategy_comparison", "parameter_sensitivity",
    "walk_forward", "out_of_sample", "robustness", "portfolio",
)

/** Workspace sections of the Quant Lab screen, in display order. */
val QuantSections = listOf(
    "Backtest", "Data", "Datasets", "Liquidity", "Regimes", "Physics", "Replay", "Acquire", "Live", "Experiments", "Reports",
    "AMQI X",
)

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

/** What a catalogue or resolve request may ask a source to publish. */
val ResolveNeeds = listOf("spread", "flow", "ticks", "follow")

private val EXTENDS_LABEL = Regex("^[A-Za-z0-9_.-]+@[A-Za-z0-9_.-]+$")
private val utcInput = DateTimeFormatter.ofPattern("yyyy-MM-dd HH:mm").withZone(ZoneOffset.UTC)

/** Reads "yyyy-MM-dd" or "yyyy-MM-dd HH:mm" as UTC; blank is null. */
fun utcEpochOrNull(text: String): Long? {
    val t = text.trim()
    if (t.isEmpty()) return null
    val full = if (t.length == 10) "$t 00:00" else t
    return runCatching { Instant.from(utcInput.parse(full)).epochSecond }.getOrNull()
        ?: throw IllegalArgumentException("dates are yyyy-MM-dd or yyyy-MM-dd HH:mm, in UTC")
}

/**
 * Builds the follow request from what the user typed; minutes become seconds.
 * [extendsLabel] continues a stored version (id@version) exactly; [untilText] bounds the feed,
 * which then records history once and stops instead of following.
 */
fun feedRequest(
    provider: String,
    instrument: String,
    timeframe: String,
    backfillDays: String,
    pollMinutes: String,
    extendsLabel: String = "",
    untilText: String = "",
): QuantFeedRequestDto {
    val days = backfillDays.trim().toDoubleOrNull()
    val minutes = pollMinutes.trim().toDoubleOrNull()
    require(days != null && days >= 0) { "backfill days must be a number, 0 or more" }
    require(minutes != null && minutes >= 1) { "poll minutes must be a number, 1 or more" }
    val base = extendsLabel.trim().ifEmpty { null }
    require(base == null || EXTENDS_LABEL.matches(base)) { "extends is a stored version: dataset_id@version" }
    return QuantFeedRequestDto(
        provider.trim(),
        instrument.trim().uppercase(),
        timeframe.trim().uppercase(),
        days,
        minutes * 60,
        extends = base,
        until = utcEpochOrNull(untilText),
    )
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
    f.extends?.let { label ->
        val b = f.base
        add(
            when {
                b == null -> "Extends $label"
                b.error != null -> "Extends $label: the base cannot be read (${b.error})"
                else -> "Extends $label: ${b.rows} rows ${utcText(b.start)} - ${utcText(b.end)}; " +
                    "snapshots keep those rows unchanged and add only later bars"
            },
        )
    }
    f.until?.let { add("Bounded: records history to ${utcText(it)} once, then stops; no schedule") }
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

fun capabilityText(c: QuantCapabilitiesDto): String = buildList {
    if (c.spread) add("spread")
    if (c.flow) add("taker flow")
    if (c.ticks) add("ticks")
    if (c.follow) add("follow")
}.ifEmpty { listOf("bars only") }.joinToString("/")

fun sourceLine(s: QuantSourceDto): String {
    val state = when {
        !s.installed -> "not installed"
        !s.configured -> "not configured"
        s.liveTested -> "live-tested"
        else -> "not live-tested"
    }
    return "${s.providerId} ${s.providerSymbol} (${s.priceSide}) ${capabilityText(s.capabilities)} [$state]"
}

/** Catalogue entries worth a row: something is stored or followed there. */
fun catalogueHoldings(c: QuantCatalogueDto): List<QuantCatalogueEntryDto> =
    c.entries.filter { it.datasets.isNotEmpty() || it.feeds.isNotEmpty() }

fun catalogueLines(e: QuantCatalogueEntryDto): List<String> = buildList {
    add(
        "${e.instrument} ${e.timeframe}: ${e.datasets.size} stored versions, ${e.feeds.size} feeds; " +
            "freshest ${e.freshest ?: "none accepted"}" + (e.freshestEnd?.let { " to ${utcText(it)}" } ?: ""),
    )
    e.sources.forEach { add("  source ${sourceLine(it)}") }
    e.datasets.takeLast(5).forEach {
        val carries = buildList { if (it.spread) add("spread"); if (it.flow) add("flow") }
        add(
            "  ${it.dataset} ${it.rows} bars ${utcText(it.start)} - ${utcText(it.end)} [${it.qualityState}]" +
                (if (carries.isEmpty()) "" else " carries ${carries.joinToString("/")}") +
                (it.parent?.let { p -> " from $p" } ?: ""),
        )
    }
    e.feeds.forEach {
        add("  feed ${it.feedId} ${it.providerId} ${it.status} to ${utcText(it.cursor)}" + (it.extends?.let { x -> " extends $x" } ?: ""))
    }
}

fun resolveLines(r: QuantResolveDto): List<String> = buildList {
    add(if (r.chosen != null) "Use ${r.chosen}: ${r.reason}" else "No source: ${r.reason}")
    r.candidates.forEach {
        add("  ${it.providerId}: " + if (it.ok) "serves it" else it.missing.joinToString("; "))
    }
    add(
        if (r.storedVersionsCovering.isEmpty()) "No stored version covers this yet"
        else "Stored versions covering it: ${r.storedVersionsCovering.joinToString()}",
    )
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

// ------------------------------------------------------------ M27 focus
fun focusLabel(t: FocusTargetDto): String = "${t.instrument} ${t.timeframe}"

/** The timeframes some source serves for [instrument], natively or by resampling. */
fun focusTimeframes(options: QuantFocusOptionsDto, instrument: String): List<String> =
    options.instruments.firstOrNull { it.instrument == instrument }?.timeframes?.map { it.timeframe }.orEmpty()

/** The targets after adding one, or why it cannot be added. The server checks again. */
fun addFocusTarget(current: List<FocusTargetDto>, target: FocusTargetDto, max: Int): Result<List<FocusTargetDto>> =
    when {
        target.instrument.isBlank() || target.timeframe.isBlank() -> Result.failure(IllegalArgumentException("choose a pair and a timeframe"))
        target in current -> Result.failure(IllegalArgumentException("${focusLabel(target)} is already a target"))
        current.size >= max -> Result.failure(IllegalArgumentException("at most $max targets; remove one first"))
        else -> Result.success(current + target)
    }

/** Who serves a target and how: native or resampled, which prices, and whether it can be followed. */
fun focusSourceLines(options: QuantFocusOptionsDto, target: FocusTargetDto): List<String> {
    val tf = options.instruments.firstOrNull { it.instrument == target.instrument }
        ?.timeframes?.firstOrNull { it.timeframe == target.timeframe }
        ?: return listOf("no source serves ${focusLabel(target)}")
    return tf.sources.map { s ->
        val how = if (s.native) "native ${target.timeframe}" else "resampled from ${s.fromTimeframe}"
        val follow = if (s.followable) ", can be followed" else ""
        val ready = if (s.configured) "" else " (not configured)"
        "${s.providerId}: $how, ${s.priceSide} prices$follow$ready"
    }
}

fun focusAcquireLines(a: FocusAcquireDto): List<String> = buildList {
    add("Target ${focusLabel(a.target)}")
    add("History: ${acquisitionLine(a.history.acquisition)}" +
        (a.history.resampleTo?.let { " (research resamples to $it)" } ?: ""))
    a.follow?.let { add("Follow: ${feedLine(it.feed)}" + if (it.created) "" else " (already running)") }
    a.notes.forEach { add(it) }
    if (!a.researchStarted) add("No research started: start a cycle or programme on the data")
}

private fun fmt(x: Double?, digits: Int = 2): String = x?.let { "%.${digits}f".format(java.util.Locale.ROOT, it) } ?: "-"

/**
 * The datasets a cross-check of [instrument] compares: the newest stored version from
 * each source, at most four. Two versions from one source are never compared.
 */
fun crossCheckDatasets(datasets: List<QuantDatasetDto>, instrument: String): List<String> =
    datasets.filter { it.instrument == instrument }
        .groupBy { it.provider ?: it.source }
        .map { (_, versions) -> versions.maxBy { it.end ?: 0L } }
        .sortedBy { it.provider ?: it.source }
        .take(4)
        .map { "${it.datasetId}@${it.version}" }

fun crossCheckLines(c: CrossCheckDto): List<String> = buildList {
    add("${c.instrument} ${c.timeframe}: ${c.sources.joinToString { "${it.source} ${it.bars} bars" }}")
    c.pairs.forEach { p ->
        val head = "${p.a.substringBefore(':')} vs ${p.b.substringBefore(':')}: ${p.verdict.uppercase()}"
        if (p.closeDiffBp == null) {
            add("$head - ${p.reason ?: ""}".trimEnd(' ', '-'))
        } else {
            add("$head, ${p.overlapBars} common bars, median ${fmt(p.closeDiffBp.median)} bp " +
                "(max ${fmt(p.closeDiffBp.max)} bp), return correlation ${fmt(p.returnCorrelation, 3)}")
            if (p.onlyInA + p.onlyInB > 0) add("  missing: ${p.onlyInA} only in first, ${p.onlyInB} only in second")
            p.reasons.forEach { add("  $it") }
        }
    }
    c.ecb?.let { e ->
        add("ECB (${e.method})")
        e.bySource.forEach { s ->
            add(if (s.medianDiffBp == null) "  ${s.source.substringBefore(':')}: ${s.verdict} - ${s.reason ?: ""}"
                else "  ${s.source.substringBefore(':')}: ${s.verdict.uppercase()}, ${s.fixingsCompared} fixings, " +
                    "median ${fmt(s.medianDiffBp)} bp, in bar range ${fmt((s.inBarRangeShare ?: 0.0) * 100, 0)}%")
        }
    }
    c.ecbNote?.let { add(it) }
    c.notes.forEach { add(it) }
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
    /** [callTimeoutSeconds]: 30 for ordinary reads; the M23 analyses take longer on a phone. */
    fun create(baseUrl: String, callTimeoutSeconds: Long = 30): QuantApi {
        require(callTimeoutSeconds in 1..600) { "call timeout must be 1..600 seconds" }
        val client = secureClientBuilder()
            .callTimeout(Duration.ofSeconds(callTimeoutSeconds))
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

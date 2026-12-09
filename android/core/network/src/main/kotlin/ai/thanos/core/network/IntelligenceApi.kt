package ai.thanos.core.network

import java.time.Duration
import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonNull
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import retrofit2.Retrofit
import retrofit2.converter.kotlinx.serialization.asConverterFactory
import retrofit2.http.Body
import retrofit2.http.GET
import retrofit2.http.POST
import retrofit2.http.Path
import retrofit2.http.Query

@Serializable
data class JobBriefDto(
    @SerialName("job_id") val jobId: String = "",
    val kind: String = "",
    val status: String = "",
    val stage: String = "",
    val progress: Double = 0.0,
    val priority: Int = 0,
    val error: String = "",
    @SerialName("requested_by") val requestedBy: String = "",
)

@Serializable
data class JobListDto(val jobs: List<JobBriefDto> = emptyList())

@Serializable
data class JobCreatedDto(val job: JobBriefDto = JobBriefDto(), val created: Boolean = false)

@Serializable
data class ResearchRequestDto(
    @SerialName("dataset_id") val datasetId: String,
    val version: String,
    val depth: String = "standard",
    val objectives: List<String> = listOf("known", "novel"),
    val horizon: Int = 10,
)

@Serializable
data class ScanRequestDto(
    val include: List<String> = emptyList(),
    val exclude: List<String> = emptyList(),
    val depth: String = "quick",
    @SerialName("max_instruments") val maxInstruments: Int = 10,
)

@Serializable
data class OrchestratorStatusDto(
    val dispatching: Boolean = false,
    val paused: Boolean = false,
    val workers: Int = 0,
    val counts: Map<String, Int> = emptyMap(),
)

@Serializable
data class JobBucketsDto(
    val active: List<JobBriefDto> = emptyList(),
    val completed: List<JobBriefDto> = emptyList(),
    val failed: List<JobBriefDto> = emptyList(),
)

@Serializable
data class UniverseItemDto(
    @SerialName("dataset_id") val datasetId: String = "",
    val version: String = "",
    val instrument: String = "",
    val timeframe: String = "",
    val rows: Int = 0,
    val series: String = "",
)

@Serializable
data class ProfileBriefDto(
    val instrument: String = "",
    val timeframe: String = "",
    val dataset: String = "",
    val series: String? = null,
    @SerialName("profile_version") val profileVersion: String = "",
    val persistence: String? = null,
    @SerialName("significant_tests") val significantTests: List<String> = emptyList(),
)

@Serializable
data class PatternBriefDto(
    @SerialName("pattern_key") val patternKey: String = "",
    val name: String = "",
    val instrument: String = "",
    @SerialName("evidence_level") val evidenceLevel: String = "",
    val series: String? = null,
)

@Serializable
data class PatternSectionDto(
    val levels: Map<String, Int> = emptyMap(),
    val recent: List<PatternBriefDto> = emptyList(),
)

@Serializable
data class HypothesisBriefDto(
    @SerialName("hypothesis_id") val hypothesisId: String = "",
    val statement: String = "",
    val instrument: String = "",
    val outcome: String = "",
)

@Serializable
data class HypothesisSectionDto(
    val outcomes: Map<String, Int> = emptyMap(),
    val recent: List<HypothesisBriefDto> = emptyList(),
)

@Serializable
data class RelationshipBriefDto(val pair: String = "", val relationship: String = "", val r: Double? = null)

@Serializable
data class ReportBriefDto(
    @SerialName("report_id") val reportId: String = "",
    val kind: String = "",
    val subject: String = "",
    @SerialName("report_hash") val reportHash: String = "",
)

@Serializable
data class KnowledgeSectionDto(val negative: Int = 0, val reports: List<ReportBriefDto> = emptyList())

@Serializable
data class OverviewDto(val orchestrator: OrchestratorStatusDto = OrchestratorStatusDto(), val datasets: Int = 0)

@Serializable
data class IntelDashboardDto(
    val status: String = "",
    @SerialName("live_trading") val liveTrading: Boolean = false,
    @SerialName("A_overview") val overview: OverviewDto = OverviewDto(),
    @SerialName("B_jobs") val jobs: JobBucketsDto = JobBucketsDto(),
    @SerialName("C_universe") val universe: List<UniverseItemDto> = emptyList(),
    @SerialName("D_profiles") val profiles: List<ProfileBriefDto> = emptyList(),
    @SerialName("E_patterns") val patterns: PatternSectionDto = PatternSectionDto(),
    @SerialName("F_hypotheses") val hypotheses: HypothesisSectionDto = HypothesisSectionDto(),
    @SerialName("G_relationships") val relationships: List<RelationshipBriefDto> = emptyList(),
    @SerialName("H_rankings_note") val rankingsNote: String = "",
    @SerialName("I_knowledge") val knowledge: KnowledgeSectionDto = KnowledgeSectionDto(),
)

@Serializable
data class IntelChartRequestDto(
    @SerialName("dataset_id") val datasetId: String,
    val version: String,
    val start: Int = 0,
    val end: Int? = null,
    val families: List<String> = listOf("structure", "liquidity"),
    val outcomes: Boolean = true,
)

@Serializable
data class IntelBarsDto(
    val t: List<Long> = emptyList(),
    val open: List<Double> = emptyList(),
    val high: List<Double> = emptyList(),
    val low: List<Double> = emptyList(),
    val close: List<Double> = emptyList(),
)

@Serializable
data class AnnotationDto(
    @SerialName("annotation_id") val annotationId: String = "",
    val kind: String = "",
    val ref: String = "",
    val label: String = "",
    val family: String = "",
    val time: Long = 0,
    val index: Int = 0,
    @SerialName("visible_from") val visibleFrom: Long = 0,
    val price: Double = 0.0,
    val direction: Int = 0,
    val status: String = "",
)

@Serializable
data class IntelChartDto(
    val instrument: String = "",
    val timeframe: String = "",
    val series: String = "",
    val dataset: String = "",
    val range: List<Int> = emptyList(),
    val bars: IntelBarsDto = IntelBarsDto(),
    val annotations: List<AnnotationDto> = emptyList(),
    @SerialName("events_hash") val eventsHash: String = "",
    val problems: List<String> = emptyList(),
)

@Serializable
data class ReportSectionDto(val key: String = "", val title: String = "", val content: JsonElement = JsonNull)

@Serializable
data class IntelReportDto(
    @SerialName("report_id") val reportId: String = "",
    val subject: String = "",
    @SerialName("report_hash") val reportHash: String = "",
    val sections: List<ReportSectionDto> = emptyList(),
)

interface IntelligenceApi {
    @GET("api/v1/intelligence/dashboard")
    suspend fun dashboard(): IntelDashboardDto

    @GET("api/v1/intelligence/jobs")
    suspend fun jobs(@Query("status") status: String? = null): JobListDto

    @POST("api/v1/intelligence/research")
    suspend fun research(@Body body: ResearchRequestDto): JobCreatedDto

    @POST("api/v1/intelligence/autonomous/scan")
    suspend fun scan(@Body body: ScanRequestDto): JobCreatedDto

    @POST("api/v1/intelligence/autonomous/{action}")
    suspend fun autonomous(@Path("action") action: String): OrchestratorStatusDto

    @POST("api/v1/intelligence/jobs/{jobId}/{action}")
    suspend fun jobAction(@Path("jobId") jobId: String, @Path("action") action: String): JobBriefDto

    @GET("api/v1/intelligence/rankings")
    suspend fun rankings(): JsonObject

    @POST("api/v1/intelligence/chart")
    suspend fun chart(@Body body: IntelChartRequestDto): IntelChartDto

    @GET("api/v1/intelligence/reports/{reportId}")
    suspend fun report(@Path("reportId") reportId: String): IntelReportDto
}

val AnnotationKinds = listOf("known_at_time", "confirmed_later", "retrospective", "hypothetical_signal", "executed_trade")

/** Annotations a replay may show at [time]: known by then, and never retrospective labels. */
fun visibleAt(annotations: List<AnnotationDto>, time: Long): List<AnnotationDto> =
    annotations.filter { it.kind != "retrospective" && it.visibleFrom <= time }

/** One ranking list reduced to plain lines, so callers need no JSON types. */
data class RankingView(val name: String, val criteria: String, val disclaimer: String, val lines: List<String>)

private fun JsonElement?.text(): String = when (this) {
    null, is JsonNull -> ""
    is JsonPrimitive -> content
    else -> toString()
}

fun rankingViews(body: JsonObject, perList: Int = 10): List<RankingView> = body.map { (name, value) ->
    val obj = value as? JsonObject ?: JsonObject(emptyMap())
    val items = (obj["items"] as? JsonArray).orEmpty().take(perList).map { item ->
        val o = item as? JsonObject ?: JsonObject(emptyMap())
        val title = listOf("instrument", "name", "pair", "statement", "hypothesis")
            .firstNotNullOfOrNull { k -> o[k]?.text()?.takeIf { it.isNotEmpty() } } ?: "item"
        val why = o["why"].text()
        "${o["score"].text()}  $title${if (why.isNotEmpty()) " | $why" else ""}"
    }
    RankingView(name, obj["criteria"].text(), obj["disclaimer"].text(), items)
}

/** Fetches the ranking lists already flattened, so callers outside this module see no JSON types. */
suspend fun IntelligenceApi.rankingLists(perList: Int = 10): List<RankingView> = rankingViews(rankings(), perList)

/** Report sections as title and a short text rendering of the stored content. */
fun reportLines(report: IntelReportDto, maxChars: Int = 600): List<Pair<String, String>> =
    report.sections.mapIndexed { i, s ->
        val body = when (val c = s.content) {
            is JsonObject -> c.entries.joinToString("\n") { (k, v) -> "$k: ${v.text().take(160)}" }
            is JsonArray -> "${c.size} records"
            else -> c.text()
        }
        "${i + 1}. ${s.title}" to body.take(maxChars)
    }

class RetrofitIntelligenceApiFactory {
    fun create(baseUrl: String): IntelligenceApi {
        // Chart payloads and rankings are computed on request; allow a minute.
        val client = OkHttpClient.Builder()
            .callTimeout(Duration.ofSeconds(60))
            .build()
        val normalized = if (baseUrl.endsWith("/")) baseUrl else "$baseUrl/"
        validateBaseUrl(normalized)
        val retrofit = Retrofit.Builder()
            .baseUrl(normalized)
            .client(client)
            .addConverterFactory(discoveryJson.asConverterFactory("application/json".toMediaType()))
            .build()
        return retrofit.create(IntelligenceApi::class.java)
    }
}

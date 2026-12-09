package ai.thanos.core.network

import java.time.Duration
import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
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

// ------------------------------------------------------------------ DTOs
// Field names follow /api/v1/amqi. AMQI X needs no model provider; the
// policy says so and the screen shows it.

@Serializable
data class AmqiPolicyDto(
    val mode: String = "",
    @SerialName("core_requires_provider") val coreRequiresProvider: Boolean = false,
    @SerialName("narration_enabled") val narrationEnabled: Boolean = false,
    @SerialName("selected_provider") val selectedProvider: String? = null,
    @SerialName("selected_model") val selectedModel: String? = null,
    @SerialName("llm_allowed_to") val llmAllowedTo: List<String> = emptyList(),
    val notes: List<String> = emptyList(),
)

@Serializable
data class AmqiLimitsDto(
    @SerialName("max_active_programs") val maxActivePrograms: Int = 0,
    @SerialName("max_studies_per_program") val maxStudies: Int = 0,
    @SerialName("batch_seconds") val batchSeconds: Double = 0.0,
)

@Serializable
data class AmqiCalibrationRefDto(
    @SerialName("record_id") val recordId: String = "",
    val passed: Boolean? = null,
    @SerialName("created_at") val createdAt: Double = 0.0,
)

@Serializable
data class AmqiStatusDto(
    val status: String = "",
    val reason: String? = null,
    val version: String = "",
    val execution: String = "",
    val policy: AmqiPolicyDto = AmqiPolicyDto(),
    val studies: List<String> = emptyList(),
    val limits: AmqiLimitsDto? = null,
    @SerialName("active_programs") val activePrograms: Int = 0,
    val library: Map<String, Map<String, Int>> = emptyMap(),
    @SerialName("latest_calibration") val latestCalibration: AmqiCalibrationRefDto? = null,
)

@Serializable
data class AmqiOpportunityDto(
    @SerialName("opportunity_id") val opportunityId: String = "",
    val study: String = "",
    val dataset: String = "",
    val instrument: String = "",
    val timeframe: String? = null,
    val series: String? = null,
    val priority: Double = 0.0,
    val feasible: Boolean = false,
    @SerialName("needs_more_data") val needsMoreData: Boolean = false,
    @SerialName("estimated_seconds") val estimatedSeconds: Double = 0.0,
    val reasons: List<String> = emptyList(),
)

@Serializable
data class AmqiDataRecommendationDto(
    val dataset: String = "",
    @SerialName("bars_available") val barsAvailable: Int = 0,
    @SerialName("bars_needed") val barsNeeded: Int = 0,
    val action: String = "",
)

@Serializable
data class AmqiOpportunityListDto(
    val opportunities: List<AmqiOpportunityDto> = emptyList(),
    val total: Int = 0,
    @SerialName("data_recommendations") val dataRecommendations: List<AmqiDataRecommendationDto> = emptyList(),
)

@Serializable
data class AmqiPlanItemDto(
    @SerialName("opportunity_id") val opportunityId: String = "",
    val study: String = "",
    val dataset: String? = null,
)

@Serializable
data class AmqiStudyResultDto(
    val status: String = "",
    val study: String = "",
    val dataset: String? = null,
    val records: Int = 0,
    val new: Int = 0,
    val error: String? = null,
    val grades: Map<String, Int> = emptyMap(),
)

@Serializable
data class AmqiProgramDto(
    @SerialName("program_id") val programId: String = "",
    val name: String = "",
    val status: String = "",
    val plan: List<AmqiPlanItemDto> = emptyList(),
    val cursor: Int = 0,
    val results: Map<String, AmqiStudyResultDto> = emptyMap(),
    @SerialName("pause_requested") val pauseRequested: Boolean = false,
    @SerialName("cancel_requested") val cancelRequested: Boolean = false,
    @SerialName("workflow_run_id") val workflowRunId: String? = null,
)

@Serializable
data class AmqiProgramListDto(val programs: List<AmqiProgramDto> = emptyList())

@Serializable
data class AmqiProgramCreatedDto(
    val created: Boolean = false,
    val program: AmqiProgramDto = AmqiProgramDto(),
    val note: String? = null,
)

@Serializable
data class AmqiProgramRequestDto(
    val name: String,
    val studies: List<String> = emptyList(),
    val datasets: List<String> = emptyList(),
    @SerialName("selected_instruments") val selectedInstruments: List<String> = emptyList(),
    val calibrate: Boolean = false,
    val seed: Int = 0,
)

@Serializable
data class AmqiRecordDto(
    @SerialName("record_id") val recordId: String = "",
    val kind: String = "",
    val title: String = "",
    val dataset: String = "",
    val instrument: String = "",
    val timeframe: String = "",
    val series: String = "",
    @SerialName("evidence_grade") val evidenceGrade: String = "",
    @SerialName("code_version") val codeVersion: String = "",
    @SerialName("created_at") val createdAt: Double = 0.0,
    val limitations: List<String> = emptyList(),
    val confidence: JsonObject = JsonObject(emptyMap()),
    val payload: JsonObject? = null,
    val verified: Boolean? = null,
)

@Serializable
data class AmqiKnowledgeDto(
    val records: List<AmqiRecordDto> = emptyList(),
    val counts: Map<String, Map<String, Int>> = emptyMap(),
)

@Serializable
data class AmqiCalibrationDto(
    @SerialName("record_id") val recordId: String = "",
    val passed: Boolean? = null,
    val tests: Int? = null,
    @SerialName("false_out_of_sample_validated") val falseOos: Int? = null,
    @SerialName("statistically_supported_share") val supportedShare: Double? = null,
)

@Serializable
data class AmqiCalibrationListDto(val calibrations: List<AmqiCalibrationDto> = emptyList())

interface AmqiApi {
    @GET("api/v1/amqi/status")
    suspend fun status(): AmqiStatusDto

    @GET("api/v1/amqi/opportunities")
    suspend fun opportunities(@Query("limit") limit: Int = 20): AmqiOpportunityListDto

    @GET("api/v1/amqi/programs")
    suspend fun programs(@Query("limit") limit: Int = 20): AmqiProgramListDto

    @POST("api/v1/amqi/programs")
    suspend fun createProgram(@Body body: AmqiProgramRequestDto): AmqiProgramCreatedDto

    @POST("api/v1/amqi/programs/{id}/{action}")
    suspend fun programControl(@Path("id") programId: String, @Path("action") action: String): AmqiProgramDto

    @GET("api/v1/amqi/knowledge")
    suspend fun knowledge(
        @Query("kind") kind: String? = null,
        @Query("limit") limit: Int = 30,
    ): AmqiKnowledgeDto

    @GET("api/v1/amqi/knowledge/{id}")
    suspend fun record(@Path("id") recordId: String): AmqiRecordDto

    @GET("api/v1/amqi/calibration")
    suspend fun calibration(@Query("limit") limit: Int = 5): AmqiCalibrationListDto
}

val AmqiProgramActions = setOf("pause", "resume", "cancel")

suspend fun AmqiApi.controlProgram(id: String, action: String): AmqiProgramDto {
    require(action in AmqiProgramActions) { "unknown program action $action" }
    return programControl(id, action)
}

// ---------------------------------------------------------- plain helpers
fun amqiStatusLines(s: AmqiStatusDto): List<String> = buildList {
    val p = s.policy
    if (s.status != "configured") {
        add("AMQI X ${s.status}: ${s.reason ?: "no reason given"}")
    } else {
        add("AMQI X ${s.version}; execution ${s.execution}; ${s.activePrograms} active programs")
    }
    add("Mode ${p.mode}; research needs a model provider: " + if (p.coreRequiresProvider) "yes" else "no")
    add(
        if (p.narrationEnabled) {
            "Narration by ${p.selectedProvider}/${p.selectedModel} (describe only; never switched)"
        } else {
            "Narration off" + if (p.notes.isEmpty()) "" else ": ${p.notes.joinToString("; ")}"
        },
    )
    s.limits?.let { add("Limits: ${it.maxActivePrograms} programs, ${it.maxStudies} studies, ${it.batchSeconds.toInt()} s per batch") }
    s.latestCalibration?.let {
        add("Latest null calibration: " + when (it.passed) {
            true -> "passed"
            false -> "FAILED"
            null -> "unknown"
        })
    } ?: add("No null calibration has run yet")
    s.library.toSortedMap().forEach { (kind, grades) ->
        add("$kind: " + grades.toSortedMap().entries.joinToString { "${it.key} ${it.value}" })
    }
}

fun opportunityLine(o: AmqiOpportunityDto): String {
    val tail = if (o.reasons.isEmpty()) "" else " - ${o.reasons.joinToString("; ")}"
    val feasible = if (o.feasible) "" else " [not feasible]"
    return "${o.study} on ${o.instrument} ${o.timeframe ?: ""} priority ${"%.3f".format(o.priority)}" +
        " ~${o.estimatedSeconds.toInt()} s$feasible$tail"
}

fun recommendationLine(r: AmqiDataRecommendationDto): String =
    "${r.dataset}: ${r.barsAvailable} of ${r.barsNeeded} bars - ${r.action}"

fun programLine(p: AmqiProgramDto): String {
    val flags = listOfNotNull(
        "pause requested".takeIf { p.pauseRequested },
        "cancel requested".takeIf { p.cancelRequested },
    )
    return "${p.name} ${p.status} ${p.cursor}/${p.plan.size} studies" +
        if (flags.isEmpty()) "" else " (${flags.joinToString()})"
}

/** Actions the backend accepts for a program in its current state. */
fun programActions(p: AmqiProgramDto): List<String> = when (p.status) {
    "queued" -> listOf("pause", "cancel")
    "running" -> if (p.cancelRequested) emptyList() else listOf("pause", "cancel")
    "paused" -> listOf("resume", "cancel")
    "failed" -> listOf("resume")
    else -> emptyList()
}

fun programResultLines(p: AmqiProgramDto): List<String> = p.results.values.map { r ->
    if (r.status == "failed") {
        "${r.study} on ${r.dataset ?: "synthetic"}: FAILED ${r.error.orEmpty()}"
    } else {
        "${r.study} on ${r.dataset ?: "synthetic"}: ${r.records} records (${r.new} new) " +
            r.grades.toSortedMap().entries.joinToString { "${it.key} ${it.value}" }
    }
}

/** Grades that are never presented as evidence. */
fun gradeIsWeak(grade: String): Boolean =
    grade in setOf("not_graded", "experimental", "preliminary", "inconclusive", "requires_more_data", "rejected")

fun recordLine(r: AmqiRecordDto): String {
    val syn = if (r.series == "synthetic") " SYNTHETIC" else ""
    return "${r.kind} [${r.evidenceGrade}]$syn ${r.title}"
}

private fun plain(e: JsonElement?): String = when (e) {
    null, is JsonNull -> "n/a"
    is JsonPrimitive -> e.content
    else -> e.toString().take(120)
}

fun recordDetailLines(r: AmqiRecordDto): List<String> = buildList {
    add(recordLine(r))
    add("${r.instrument} ${r.timeframe} ${r.dataset}; code ${r.codeVersion}")
    if (r.verified != null) add(if (r.verified) "Record hash verified" else "RECORD HASH MISMATCH")
    if (r.series == "synthetic") add("Synthetic series: calibration only, never market evidence")
    r.confidence.entries.sortedBy { it.key }.take(12).forEach { (k, v) -> add("$k: ${plain(v)}") }
    r.limitations.forEach { add("Limitation: $it") }
}

fun calibrationLine(c: AmqiCalibrationDto): String = when (c.passed) {
    null -> "Calibration ${c.recordId}: no result"
    else -> "Calibration ${if (c.passed) "passed" else "FAILED"}: ${c.tests ?: 0} null tests, " +
        "${c.falseOos ?: 0} false out-of-sample findings, supported share " +
        "%.3f".format(c.supportedShare ?: 0.0)
}

class RetrofitAmqiApiFactory {
    fun create(baseUrl: String): AmqiApi {
        val client = OkHttpClient.Builder()
            .callTimeout(Duration.ofSeconds(30))
            .build()
        val normalized = if (baseUrl.endsWith("/")) baseUrl else "$baseUrl/"
        validateBaseUrl(normalized)
        val retrofit = Retrofit.Builder()
            .baseUrl(normalized)
            .client(client)
            .addConverterFactory(discoveryJson.asConverterFactory("application/json".toMediaType()))
            .build()
        return retrofit.create(AmqiApi::class.java)
    }
}

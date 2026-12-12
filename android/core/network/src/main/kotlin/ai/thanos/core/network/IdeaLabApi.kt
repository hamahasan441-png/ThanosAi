package ai.thanos.core.network

import java.time.Duration
import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject
import okhttp3.MediaType.Companion.toMediaType
import retrofit2.Retrofit
import retrofit2.converter.kotlinx.serialization.asConverterFactory
import retrofit2.http.Body
import retrofit2.http.GET
import retrofit2.http.POST
import retrofit2.http.PUT
import retrofit2.http.Path
import retrofit2.http.Query

// THANOS Infinity M12: the Idea & Hypothesis Lab (/api/v1/infinity/ideas...,
// /proposals, /agents, /suggestions) and provider intelligence
// (/api/v1/ai/intelligence). Field names follow backend/app/api/v1/idealab.py.
// Open-ended parts (a hypothesis specification, a proposal protocol, a model
// response) stay JSON and are shown as text, never reinterpreted. No DTO
// carries a credential: the backend never returns one.

// ------------------------------------------------------------------ ideas
/** IdeaFields: every field optional except in IdeaRequestBody's own checks. */
@Serializable
data class IdeaFieldsBody(
    val title: String? = null,
    val description: String? = null,
    val market: String? = null,
    val timeframe: String? = null,
    val domain: String? = null,
    @SerialName("expected_relationship") val expectedRelationship: String? = null,
    val expression: String? = null,
    val feature: String? = null,
    val observations: List<String>? = null,
    val assumptions: List<String>? = null,
    val alternatives: List<String>? = null,
    @SerialName("data_preference") val dataPreference: String? = null,
    val instructions: String? = null,
)

/** IdeaIn: the fields of IdeaFieldsBody plus submit (extra="forbid"). */
@Serializable
data class IdeaRequestBody(
    val title: String,
    val description: String,
    val market: String? = null,
    val timeframe: String? = null,
    val domain: String? = null,
    @SerialName("expected_relationship") val expectedRelationship: String? = null,
    val expression: String? = null,
    val feature: String? = null,
    val observations: List<String>? = null,
    val assumptions: List<String>? = null,
    val alternatives: List<String>? = null,
    @SerialName("data_preference") val dataPreference: String? = null,
    val instructions: String? = null,
    val submit: Boolean = false,
)

@Serializable
data class IdeaSummaryDto(
    @SerialName("idea_id") val ideaId: String = "",
    val title: String = "",
    val origin: String = "",
    val status: String = "",
    val version: Int = 0,
    @SerialName("created_at") val createdAt: Double = 0.0,
    @SerialName("created_by") val createdBy: String = "",
    val market: String? = null,
    val timeframe: String? = null,
)

@Serializable
data class IdeaListDto(
    val ideas: List<IdeaSummaryDto> = emptyList(),
    val statuses: List<String> = emptyList(),
    val origins: List<String> = emptyList(),
)

@Serializable
data class IdeaVersionDto(
    val version: Int = 0,
    val fields: JsonObject = JsonObject(emptyMap()),
    val changed: List<String> = emptyList(),
    val note: String = "",
    val by: String = "",
    @SerialName("record_id") val recordId: String = "",
    val at: Double = 0.0,
)

@Serializable
data class IdeaDecisionDto(
    @SerialName("record_id") val recordId: String = "",
    val action: String = "",
    val from: String? = null,
    val to: String? = null,
    val by: String = "",
    val reason: String = "",
    val at: Double? = null,
    val target: String = "",
    @SerialName("proposal_id") val proposalId: String? = null,
    @SerialName("workflow_run_id") val workflowRunId: String? = null,
)

@Serializable
data class IdeaDto(
    @SerialName("idea_id") val ideaId: String = "",
    @SerialName("record_id") val recordId: String = "",
    val title: String = "",
    val origin: String = "",
    @SerialName("origin_detail") val originDetail: JsonObject = JsonObject(emptyMap()),
    val original: JsonObject = JsonObject(emptyMap()),
    val fields: JsonObject = JsonObject(emptyMap()),
    val version: Int = 0,
    val versions: List<IdeaVersionDto> = emptyList(),
    val status: String = "",
    val decisions: List<IdeaDecisionDto> = emptyList(),
    @SerialName("created_by") val createdBy: String = "",
    @SerialName("created_at") val createdAt: Double = 0.0,
    @SerialName("evidence_level") val evidenceLevel: EvidenceLevelDto = EvidenceLevelDto(),
    val verified: Boolean = false,
)

@Serializable
data class VersionRequestBody(
    @SerialName("base_version") val baseVersion: Int,
    val changes: IdeaFieldsBody,
    val note: String = "",
)

@Serializable
data class IdeaDecisionRequestBody(val action: String, val reason: String = "")

@Serializable
data class ClarificationDto(val id: String = "", val field: String = "", val question: String = "")

@Serializable
data class InterpretationDto(
    val variables: List<String> = emptyList(),
    val direction: String? = null,
    @SerialName("magnitude_only") val magnitudeOnly: Boolean = false,
    val market: String? = null,
    val timeframe: String? = null,
    val horizon: JsonElement? = null,
    @SerialName("other_instruments") val otherInstruments: List<String> = emptyList(),
    val flags: Map<String, List<String>> = emptyMap(),
    val datasets: List<String> = emptyList(),
    val clarifications: List<ClarificationDto> = emptyList(),
    val note: String = "",
)

@Serializable
data class InterpretationResultDto(
    @SerialName("record_id") val recordId: String? = null,
    val interpretation: InterpretationDto = InterpretationDto(),
)

@Serializable
data class CandidateDto(
    @SerialName("record_id") val recordId: String = "",
    val version: Int? = null,
    val category: String = "",
    val statement: String = "",
    @SerialName("user_wording") val userWording: String = "",
    @SerialName("why_worth_testing") val why: String = "",
    val supports: String = "",
    val falsifies: String = "",
    val alternatives: List<String> = emptyList(),
    val tests: String = "",
    @SerialName("engine_kind") val engineKind: String? = null,
    @SerialName("testable_now") val testableNow: Boolean = false,
    @SerialName("not_testable_reason") val notTestableReason: String? = null,
    @SerialName("clarifications_needed") val clarificationsNeeded: List<String> = emptyList(),
)

@Serializable
data class CandidatesDto(
    val interpretation: InterpretationDto = InterpretationDto(),
    val candidates: List<CandidateDto> = emptyList(),
)

@Serializable
data class FormalizeRequestBody(val answers: Map<String, String>, val datasets: List<String>)

@Serializable
data class HypothesisCreatedDto(
    @SerialName("record_id") val recordId: String = "",
    val hypothesis: JsonObject = JsonObject(emptyMap()),
)

// -------------------------------------------------------------- proposals
@Serializable
data class ProposalRequestBody(
    @SerialName("hypothesis_record_id") val hypothesisRecordId: String,
    @SerialName("cross_sources") val crossSources: List<String> = emptyList(),
    @SerialName("max_questions") val maxQuestions: Int = 4,
)

@Serializable
data class ProposalDto(
    @SerialName("record_id") val recordId: String = "",
    @SerialName("idea_id") val ideaId: String? = null,
    @SerialName("idea_title") val ideaTitle: String? = null,
    val status: String = "",
    @SerialName("workflow_run_id") val workflowRunId: String? = null,
    @SerialName("proposal_hash") val proposalHash: String? = null,
    @SerialName("research_question") val researchQuestion: String = "",
    val rationale: String = "",
    @SerialName("mathematical_definition") val mathematicalDefinition: JsonObject? = null,
    @SerialName("candidate_features") val candidateFeatures: List<String> = emptyList(),
    @SerialName("sample_size") val sampleSize: JsonObject? = null,
    val protocol: JsonObject? = null,
    @SerialName("statistical_tests") val statisticalTests: List<String> = emptyList(),
    val placebos: List<String> = emptyList(),
    @SerialName("negative_controls") val negativeControls: List<String> = emptyList(),
    @SerialName("confounder_checks") val confounderChecks: List<String> = emptyList(),
    @SerialName("alternative_explanations") val alternativeExplanations: List<String> = emptyList(),
    @SerialName("computational_budget") val computationalBudget: JsonObject? = null,
    @SerialName("provider_cost_usd") val providerCostUsd: Double? = null,
    @SerialName("provider_cost") val providerCost: String = "unknown",
    val limitations: List<String> = emptyList(),
    val launch: JsonObject? = null,
    @SerialName("requires_human_approval") val requiresHumanApproval: Boolean = true,
    val decisions: List<IdeaDecisionDto> = emptyList(),
    @SerialName("created_at") val createdAt: Double = 0.0,
    val execution: ExecutionRefDto? = null,
    val controls: Map<String, String>? = null,
    @SerialName("cycle_report_id") val cycleReportId: String? = null,
)

@Serializable
data class ProposalListDto(val proposals: List<ProposalDto> = emptyList())

@Serializable
data class ProposalDecisionBody(
    val decision: String,
    val confirm: Boolean,
    @SerialName("proposal_hash") val proposalHash: String,
    val reason: String = "",
)

// ---------------------------------------------------------------- council
@Serializable
data class TargetBody(val provider: String, val model: String)

@Serializable
data class ReviewRequestBody(
    @SerialName("use_providers") val useProviders: Boolean,
    val participants: List<TargetBody> = emptyList(),
)

@Serializable
data class ParticipantDto(val provider: String = "", val model: String = "", val configured: Boolean = false)

@Serializable
data class ReviewStartedDto(
    @SerialName("session_id") val sessionId: String = "",
    @SerialName("idea_version") val ideaVersion: Int = 0,
    val participants: List<ParticipantDto> = emptyList(),
    val created: Boolean = false,
    @SerialName("workflow_run_id") val workflowRunId: String = "",
    val status: String = "",
    val controls: Map<String, String>? = null,
)

@Serializable
data class LabProgressDto(val done: Int = 0, val total: Int = 0, val next: String? = null)

@Serializable
data class ContributionDto(
    @SerialName("role_id") val roleId: String = "",
    @SerialName("agent_id") val agentId: String = "",
    @SerialName("agent_version") val agentVersion: String = "",
    @SerialName("executed_by") val executedBy: String = "",
    val position: String = "",
    val reasons: List<String> = emptyList(),
    val concerns: List<String> = emptyList(),
    val model: JsonObject? = null,
    @SerialName("provider_calls") val providerCalls: Int = 0,
    val retries: Int = 0,
    @SerialName("failed_calls") val failedCalls: List<JsonObject> = emptyList(),
    val governance: List<JsonObject> = emptyList(),
    @SerialName("inputs_hash") val inputsHash: String = "",
)

@Serializable
data class DebateRoundDto(
    @SerialName("record_id") val recordId: String = "",
    val round: Int = 0,
    val kind: String = "",
    val entries: List<JsonObject> = emptyList(),
    val synthesis: JsonObject? = null,
    val agreement: JsonObject? = null,
)

@Serializable
data class LabSessionDto(
    @SerialName("session_id") val sessionId: String = "",
    @SerialName("idea_id") val ideaId: String = "",
    @SerialName("idea_version") val ideaVersion: Int = 0,
    @SerialName("use_providers") val useProviders: Boolean = false,
    val participants: List<ParticipantDto> = emptyList(),
    @SerialName("max_provider_calls") val maxProviderCalls: Int = 0,
    val progress: LabProgressDto = LabProgressDto(),
    val contributions: List<ContributionDto> = emptyList(),
    val debate: List<DebateRoundDto> = emptyList(),
    val synthesis: JsonObject? = null,
    val execution: ExecutionRefDto? = null,
    val controls: Map<String, String>? = null,
)

@Serializable
data class SessionSummaryDto(
    @SerialName("session_id") val sessionId: String = "",
    @SerialName("idea_version") val ideaVersion: Int = 0,
    val progress: LabProgressDto = LabProgressDto(),
    @SerialName("use_providers") val useProviders: Boolean = false,
)

@Serializable
data class RelatedDto(
    @SerialName("record_id") val recordId: String = "",
    val kind: String = "",
    val title: String = "",
    @SerialName("evidence_grade") val evidenceGrade: String? = null,
)

@Serializable
data class SimilarIdeaDto(
    @SerialName("idea_id") val ideaId: String = "",
    val title: String = "",
    val similarity: Double = 0.0,
    @SerialName("duplicate_suspected") val duplicateSuspected: Boolean = false,
)

@Serializable
data class HistoryEntryDto(
    @SerialName("record_id") val recordId: String = "",
    val kind: String = "",
    val title: String = "",
    val at: Double = 0.0,
    @SerialName("record_hash") val recordHash: String = "",
)

@Serializable
data class IdeaDetailDto(
    val idea: IdeaDto = IdeaDto(),
    val interpretations: List<JsonObject> = emptyList(),
    val candidates: List<CandidateDto> = emptyList(),
    val hypotheses: List<JsonObject> = emptyList(),
    val proposals: List<ProposalDto> = emptyList(),
    val sessions: List<SessionSummaryDto> = emptyList(),
    @SerialName("related_findings") val relatedFindings: List<RelatedDto> = emptyList(),
    @SerialName("similar_ideas") val similarIdeas: List<SimilarIdeaDto> = emptyList(),
    val contradictions: List<RelatedDto> = emptyList(),
    val history: List<HistoryEntryDto> = emptyList(),
)

@Serializable
data class HistoryListDto(val history: List<HistoryEntryDto> = emptyList())

@Serializable
data class SuggestRequestBody(val limit: Int = 5)

@Serializable
data class SuggestionsDto(val created: List<IdeaDto> = emptyList(), val note: String = "")

@Serializable
data class RoleDto(
    @SerialName("agent_id") val agentId: String = "",
    @SerialName("role_id") val roleId: String = "",
    val name: String = "",
    val description: String = "",
    val version: String = "",
    @SerialName("allowed_ops") val allowedOps: List<String> = emptyList(),
    @SerialName("forbidden_ops") val forbiddenOps: List<String> = emptyList(),
    val inputs: List<String> = emptyList(),
    val outputs: List<String> = emptyList(),
    val provider: String = "none",
    @SerialName("timeout_s") val timeoutS: Double? = null,
    @SerialName("max_retries") val maxRetries: Int? = null,
    @SerialName("calls_per_day") val callsPerDay: Int? = null,
    @SerialName("max_cost_usd") val maxCostUsd: Double? = null,
    val governance: JsonObject? = null,
)

@Serializable
data class LabAgentsDto(val roles: List<RoleDto> = emptyList(), val count: Int = 0)

// --------------------------------------------------- provider intelligence
@Serializable
data class PriceDto(
    @SerialName("input_per_million_usd") val inputPerMillionUsd: Double? = null,
    @SerialName("output_per_million_usd") val outputPerMillionUsd: Double? = null,
    val source: String? = null,
)

@Serializable
data class ProviderModelDto(
    @SerialName("model_id") val modelId: String = "",
    @SerialName("capability_source") val capabilitySource: String = "unknown",
    @SerialName("context_window") val contextWindow: Int? = null,
    @SerialName("max_output_tokens") val maxOutputTokens: Int? = null,
    val streaming: Boolean = false,
    val tools: Boolean = false,
    val vision: Boolean = false,
    val audio: Boolean = false,
    val tags: List<String> = emptyList(),
    val priority: Int? = null,
    val price: PriceDto? = null,
    val observed: JsonObject? = null,
)

@Serializable
data class LiveTestDto(
    @SerialName("record_id") val recordId: String = "",
    val at: Double = 0.0,
    val model: String = "",
    val outcome: String = "",
    @SerialName("latency_ms") val latencyMs: Double? = null,
    @SerialName("error_kind") val errorKind: String? = null,
    val mocked: Boolean = false,
)

@Serializable
data class ProviderRowDto(
    val id: String = "",
    val adapter: String? = null,
    val configured: Boolean = false,
    val status: String = "",
    val blocker: String? = null,
    @SerialName("last_live_test") val lastLiveTest: LiveTestDto? = null,
    val health: String = "unknown",
    val circuit: String? = null,
    @SerialName("cooldown_remaining_s") val cooldownRemainingS: Double? = null,
    val models: List<ProviderModelDto> = emptyList(),
    /** "set", "missing" or "not_required"; never the key. */
    val credential: String = "",
    /** "selection" (chosen in the app), "settings" (THANOS_*_MODELS) or null. */
    @SerialName("model_source") val modelSource: String? = null,
    val discoverable: Boolean = false,
)

@Serializable
data class ProvidersDto(
    val providers: List<ProviderRowDto> = emptyList(),
    @SerialName("declaration_errors") val declarationErrors: List<String> = emptyList(),
    val notes: List<String> = emptyList(),
    val strategies: List<String> = emptyList(),
    val modes: List<String> = emptyList(),
)

@Serializable
data class RouteRequestBody(
    val strategy: String,
    val model: String = "",
    val prompt: String = "",
    @SerialName("max_tokens") val maxTokens: Int? = null,
)

@Serializable
data class RouteCandidateDto(
    val provider: String = "",
    val model: String = "",
    val eligible: Boolean = false,
    val reasons: List<String> = emptyList(),
    @SerialName("capability_source") val capabilitySource: String = "",
    @SerialName("estimated_cost_usd") val estimatedCostUsd: Double? = null,
    val cost: String = "unknown",
    @SerialName("observed_latency_ms") val observedLatencyMs: Double? = null,
    val health: String = "unknown",
)

@Serializable
data class LabRouteDto(
    val strategy: String = "",
    val pinned: Boolean = false,
    val selected: TargetBody? = null,
    val rationale: String = "",
    val candidates: List<RouteCandidateDto> = emptyList(),
    val fallback: List<TargetBody> = emptyList(),
    @SerialName("estimated_cost_usd") val estimatedCostUsd: Double? = null,
    val cost: String = "unknown",
    val notes: List<String> = emptyList(),
)

@Serializable
data class ProviderRequestBody(val provider: String)

@Serializable
data class DiscoveredModelDto(
    @SerialName("model_id") val modelId: String = "",
    @SerialName("context_window") val contextWindow: Int? = null,
    val registered: Boolean = false,
)

@Serializable
data class DiscoveryDto(
    val provider: String = "",
    val outcome: String = "",
    @SerialName("error_kind") val errorKind: String? = null,
    val models: List<DiscoveredModelDto> = emptyList(),
    @SerialName("not_listed_but_registered") val notListedButRegistered: List<String> = emptyList(),
    val note: String = "",
)

@Serializable
data class ModelChoiceDto(
    val provider: String = "",
    val models: List<String> = emptyList(),
    val source: String? = null,
    val credential: String = "",
)

@Serializable
data class ModelSelectionDto(
    val configurable: Boolean = false,
    @SerialName("max_models") val maxModels: Int = 20,
    val providers: List<ModelChoiceDto> = emptyList(),
)

@Serializable
data class ModelSelectionBody(val models: List<String>)

@Serializable
data class ProbeDto(
    val provider: String = "",
    val model: String = "",
    val outcome: String = "",
    val status: String = "",
    @SerialName("error_kind") val errorKind: String? = null,
    @SerialName("latency_ms") val latencyMs: Double? = null,
    val mocked: Boolean = false,
    @SerialName("record_id") val recordId: String? = null,
)

// ------------------------------------------------------------------ API
interface IdeaLabApi {
    @GET("infinity/ideas")
    suspend fun ideas(
        @Query("status") status: String? = null,
        @Query("origin") origin: String? = null,
        @Query("limit") limit: Int = 100,
    ): IdeaListDto

    @POST("infinity/ideas")
    suspend fun createIdea(@Body body: IdeaRequestBody): IdeaDto

    @GET("infinity/ideas/{id}")
    suspend fun idea(@Path("id") ideaId: String): IdeaDetailDto

    @GET("infinity/ideas/{id}/history")
    suspend fun history(@Path("id") ideaId: String): HistoryListDto

    @POST("infinity/ideas/{id}/versions")
    suspend fun revise(@Path("id") ideaId: String, @Body body: VersionRequestBody): IdeaDto

    @POST("infinity/ideas/{id}/decisions")
    suspend fun decide(@Path("id") ideaId: String, @Body body: IdeaDecisionRequestBody): IdeaDto

    @POST("infinity/ideas/{id}/interpretations")
    suspend fun interpret(@Path("id") ideaId: String): InterpretationResultDto

    @POST("infinity/ideas/{id}/hypotheses")
    suspend fun candidates(@Path("id") ideaId: String): CandidatesDto

    @POST("infinity/ideas/{id}/hypotheses/{candidate}/formalize")
    suspend fun formalize(
        @Path("id") ideaId: String,
        @Path("candidate") candidateId: String,
        @Body body: FormalizeRequestBody,
    ): HypothesisCreatedDto

    @POST("infinity/ideas/{id}/reviews")
    suspend fun startReview(@Path("id") ideaId: String, @Body body: ReviewRequestBody): ReviewStartedDto

    @GET("infinity/ideas/{id}/reviews/{session}")
    suspend fun review(@Path("id") ideaId: String, @Path("session") sessionId: String): LabSessionDto

    @POST("infinity/ideas/{id}/proposals")
    suspend fun createProposal(@Path("id") ideaId: String, @Body body: ProposalRequestBody): ProposalDto

    @GET("infinity/proposals")
    suspend fun proposals(@Query("limit") limit: Int = 100): ProposalListDto

    @GET("infinity/proposals/{id}")
    suspend fun proposal(@Path("id") proposalId: String): ProposalDto

    @POST("infinity/proposals/{id}/decision")
    suspend fun decideProposal(@Path("id") proposalId: String, @Body body: ProposalDecisionBody): ProposalDto

    @POST("infinity/suggestions")
    suspend fun suggest(@Body body: SuggestRequestBody): SuggestionsDto

    @GET("infinity/agents")
    suspend fun agents(): LabAgentsDto

    @GET("ai/intelligence/providers")
    suspend fun providers(): ProvidersDto

    @POST("ai/intelligence/route")
    suspend fun route(@Body body: RouteRequestBody): LabRouteDto

    @POST("ai/intelligence/discovery")
    suspend fun discover(@Body body: ProviderRequestBody): DiscoveryDto

    @POST("ai/intelligence/probes")
    suspend fun probe(@Body body: TargetBody): ProbeDto

    @GET("ai/models/selection")
    suspend fun modelSelection(): ModelSelectionDto

    @PUT("ai/models/selection/{provider}")
    suspend fun chooseModels(@Path("provider") provider: String, @Body body: ModelSelectionBody): ModelSelectionDto
}

class RetrofitIdeaLabApiFactory {
    fun create(baseUrl: String): IdeaLabApi {
        // A provider probe or discovery waits on the provider (up to its own timeout).
        val client = secureClientBuilder()
            .callTimeout(Duration.ofSeconds(120))
            .build()
        val normalized = if (baseUrl.endsWith("/")) baseUrl else "$baseUrl/"
        validateBaseUrl(normalized)
        return Retrofit.Builder()
            .baseUrl(normalized)
            .client(client)
            .addConverterFactory(infinityJson.asConverterFactory("application/json".toMediaType()))
            .build()
            .create(IdeaLabApi::class.java)
    }
}

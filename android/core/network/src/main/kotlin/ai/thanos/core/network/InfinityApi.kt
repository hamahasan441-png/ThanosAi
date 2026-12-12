package ai.thanos.core.network

import java.io.IOException
import java.time.Duration
import java.util.Locale
import kotlinx.serialization.ExperimentalSerializationApi
import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonNull
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.booleanOrNull
import kotlinx.serialization.json.doubleOrNull
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.longOrNull
import okhttp3.MediaType.Companion.toMediaType
import retrofit2.HttpException
import retrofit2.Retrofit
import retrofit2.converter.kotlinx.serialization.asConverterFactory
import retrofit2.http.Body
import retrofit2.http.GET
import retrofit2.http.POST
import retrofit2.http.Path
import retrofit2.http.Query

// THANOS Infinity (/api/v1/infinity, M1-M10). Field names follow
// backend/app/api/v1/infinity.py and the records it returns; the test bodies in
// InfinityApiTest are trimmed copies of real responses. Deep, open-ended parts
// of a record (a hypothesis specification, a cycle configuration) stay JSON and
// are shown as key/value text, never reinterpreted.
//
// No DTO here models holdout bars or prices: the backend never returns them,
// and a field the client does not declare is dropped on decode.

/**
 * Nulls the backend sends for an optional value fall back to the declared
 * default; nulls in a request are omitted, so the backend applies its own
 * default (for example ``kinds``).
 */
@OptIn(ExperimentalSerializationApi::class)
val infinityJson = Json {
    ignoreUnknownKeys = true
    coerceInputValues = true
    explicitNulls = false
    encodeDefaults = true
}

// ------------------------------------------------------------------ status
@Serializable
data class InfinityMethodDto(
    val version: String = "",
    val family: String = "",
    val description: String = "",
    val tunable: List<String> = emptyList(),
    @SerialName("protected") val protectedParameters: List<String> = emptyList(),
)

@Serializable
data class GraphSummaryDto(
    val records: Int = 0,
    @SerialName("by_kind") val byKind: Map<String, Int> = emptyMap(),
    @SerialName("by_epistemic_status") val byEpistemicStatus: Map<String, Int> = emptyMap(),
)

@Serializable
data class InfinityStatusDto(
    val configured: Boolean = false,
    @SerialName("evidence_levels") val evidenceLevels: Map<String, String> = emptyMap(),
    @SerialName("evidence_levels_note") val evidenceLevelsNote: String = "",
    val classifications: List<String> = emptyList(),
    @SerialName("epistemic_statuses") val epistemicStatuses: List<String> = emptyList(),
    val methods: Map<String, InfinityMethodDto> = emptyMap(),
    @SerialName("never_assigned_by_a_cycle") val neverAssignedByACycle: List<String> = emptyList(),
    @SerialName("cycle_seconds") val cycleSeconds: Double? = null,
    @SerialName("max_rows") val maxRows: Int? = null,
    val graph: GraphSummaryDto? = null,
)

// ------------------------------------------------------------------ cycles
/** CycleIn: exactly the fields the backend accepts (extra="forbid"). */
@Serializable
data class CycleRequestBody(
    val datasets: List<String>,
    @SerialName("max_questions") val maxQuestions: Int,
    val seed: Int,
    val kinds: List<String>?,
    @SerialName("cross_sources") val crossSources: List<String>,
    /** M13: experiments as isolated child processes; parallelism > 1 needs "process". */
    val parallelism: Int = 1,
    val isolation: String = "none",
    /** M14: model templates the template kind offers; null (omitted) = every template the data can test. */
    val templates: List<String>? = null,
)

@Serializable
data class StartedDto(
    val created: Boolean = false,
    @SerialName("run_id") val runId: String? = null,
    @SerialName("workflow_run_id") val workflowRunId: String = "",
    val status: String = "",
    val controls: Map<String, String>? = null,
)

@Serializable
data class CycleResultDto(
    @SerialName("record_id") val recordId: String = "",
    val subject: String = "",
    val method: String = "",
    val classifications: List<String> = emptyList(),
    @SerialName("evidence_grade") val evidenceGrade: String = "",
    @SerialName("hypothesis_id") val hypothesisId: String? = null,
    @SerialName("posterior_upper_bound") val posteriorUpperBound: Double? = null,
    @SerialName("reproduced_on") val reproducedOn: List<JsonElement> = emptyList(),
)

@Serializable
data class ClockCheckDto(
    val available: Boolean = false,
    @SerialName("correlation_by_lag") val correlationByLag: Map<String, Double> = emptyMap(),
    val flagged: Boolean = false,
    val interpretation: String = "",
    val rows: Int? = null,
    @SerialName("strongest_lag") val strongestLag: Int? = null,
)

@Serializable
data class DerivedFeaturesDto(
    val built: List<String> = emptyList(),
    val clock: Map<String, ClockCheckDto> = emptyMap(),
    @SerialName("cross_sources") val crossSources: List<String> = emptyList(),
    val refused: List<JsonElement> = emptyList(),
)

@Serializable
data class NegativeControlsDto(
    val tested: Int = 0,
    @SerialName("passed_wrongly") val passedWrongly: List<JsonElement> = emptyList(),
)

@Serializable
data class CycleReportDto(
    @SerialName("record_id") val recordId: String = "",
    @SerialName("created_at") val createdAt: Double = 0.0,
    @SerialName("cycle_id") val cycleId: String = "",
    val dataset: String = "",
    val seconds: Double? = null,
    val candidates: Int = 0,
    @SerialName("questions_generated") val questionsGenerated: Int = 0,
    @SerialName("questions_run") val questionsRun: Int = 0,
    @SerialName("by_classification") val byClassification: Map<String, Int> = emptyMap(),
    val contradictions: Int = 0,
    val results: List<CycleResultDto> = emptyList(),
    val config: JsonObject = JsonObject(emptyMap()),
    @SerialName("derived_features") val derivedFeatures: DerivedFeaturesDto? = null,
    @SerialName("negative_controls") val negativeControls: NegativeControlsDto = NegativeControlsDto(),
    @SerialName("holdout_cuts") val holdoutCuts: Map<String, Long> = emptyMap(),
    @SerialName("replication_datasets") val replicationDatasets: List<String> = emptyList(),
    @SerialName("skipped_for_time") val skippedForTime: List<JsonElement> = emptyList(),
    val limitations: List<String> = emptyList(),
)

@Serializable
data class CycleListDto(val cycles: List<CycleReportDto> = emptyList())

@Serializable
data class PriorityDto(
    val score: Double? = null,
    val factors: Map<String, Double> = emptyMap(),
    val weights: Map<String, Double> = emptyMap(),
)

@Serializable
data class QuestionDto(
    @SerialName("record_id") val recordId: String = "",
    @SerialName("cycle_id") val cycleId: String = "",
    val kind: String = "",
    val key: String = "",
    val question: String = "",
    val priority: PriorityDto = PriorityDto(),
)

@Serializable
data class QuestionListDto(val questions: List<QuestionDto> = emptyList())

@Serializable
data class HypothesisValidationDto(
    val status: String = "",
    val reasons: List<String> = emptyList(),
    @SerialName("primary_p") val primaryP: Double? = null,
    @SerialName("cycle_bh_q") val cycleBhQ: Double? = null,
    @SerialName("posterior_upper_bound") val posteriorUpperBound: Double? = null,
    val prior: Double? = null,
    val replications: List<JsonElement> = emptyList(),
    @SerialName("not_assessed") val notAssessed: List<String> = emptyList(),
)

@Serializable
data class EvidenceLevelDto(val level: Int = 0, val name: String = "")

@Serializable
data class InfinityHypothesisDto(
    @SerialName("record_id") val recordId: String = "",
    val id: String = "",
    val question: String = "",
    @SerialName("null_hypothesis") val nullHypothesis: String = "",
    @SerialName("alternative_hypothesis") val alternativeHypothesis: String = "",
    val classifications: List<String> = emptyList(),
    val level: Int = 0,
    @SerialName("evidence_level") val evidenceLevel: EvidenceLevelDto = EvidenceLevelDto(),
    val specification: JsonObject = JsonObject(emptyMap()),
    val features: Map<String, JsonElement> = emptyMap(),
    val targets: Map<String, JsonElement> = emptyMap(),
    @SerialName("multiple_testing") val multipleTesting: Map<String, JsonElement> = emptyMap(),
    val validation: HypothesisValidationDto = HypothesisValidationDto(),
    @SerialName("rejection_conditions") val rejectionConditions: List<String> = emptyList(),
    val assumptions: List<String> = emptyList(),
    @SerialName("statistical_methods") val statisticalMethods: List<String> = emptyList(),
    @SerialName("expected_effect") val expectedEffect: String = "",
    val timeframe: String = "",
    @SerialName("data_requirements") val dataRequirements: Map<String, JsonElement> = emptyMap(),
    val novelty: JsonObject = JsonObject(emptyMap()),
    val reproducibility: Map<String, JsonElement> = emptyMap(),
)

@Serializable
data class InfinityHypothesisListDto(val hypotheses: List<InfinityHypothesisDto> = emptyList())

// ------------------------------------------------------------------ records and graph
@Serializable
data class RecordDto(
    @SerialName("record_id") val recordId: String = "",
    val kind: String = "",
    @SerialName("created_at") val createdAt: Double = 0.0,
    val source: String = "",
    val dataset: String = "",
    val instrument: String = "",
    val timeframe: String = "",
    val series: String = "",
    @SerialName("data_end") val dataEnd: Long? = null,
    @SerialName("code_version") val codeVersion: String = "",
    @SerialName("config_hash") val configHash: String = "",
    @SerialName("evidence_grade") val evidenceGrade: String = "",
    val confidence: Map<String, JsonElement> = emptyMap(),
    val limitations: List<String> = emptyList(),
    val title: String = "",
    val payload: JsonObject = JsonObject(emptyMap()),
    @SerialName("record_hash") val recordHash: String = "",
)

@Serializable
data class GraphNodeDto(
    @SerialName("record_id") val recordId: String = "",
    val distance: Int = 0,
    val kind: String = "",
    val title: String = "",
    @SerialName("evidence_grade") val evidenceGrade: String = "",
    val epistemic: String = "",
)

@Serializable
data class GraphEdgeDto(val parent: String = "", val child: String = "", val relation: String = "")

@Serializable
data class NeighbourhoodDto(
    val root: String = "",
    val nodes: List<GraphNodeDto> = emptyList(),
    val edges: List<GraphEdgeDto> = emptyList(),
)

@Serializable
data class RecordDetailDto(
    val record: RecordDto = RecordDto(),
    val verified: Boolean = false,
    val neighbourhood: NeighbourhoodDto = NeighbourhoodDto(),
)

@Serializable
data class SearchHitDto(
    @SerialName("record_id") val recordId: String = "",
    val kind: String = "",
    val title: String = "",
    @SerialName("evidence_grade") val evidenceGrade: String = "",
    val epistemic: String = "",
    val similarity: Double = 0.0,
)

@Serializable
data class SearchListDto(val results: List<SearchHitDto> = emptyList())

@Serializable
data class ClaimDto(
    val conclusion: String = "",
    val scope: String = "",
    val sign: String? = null,
    val subject: String = "",
)

@Serializable
data class ClaimRefDto(@SerialName("record_id") val recordId: String = "", val claim: ClaimDto = ClaimDto())

@Serializable
data class ContradictionDto(
    @SerialName("record_id") val recordId: String = "",
    val subject: String = "",
    val reason: String = "",
    val resolution: String = "",
    val earlier: ClaimRefDto = ClaimRefDto(),
    val later: ClaimRefDto = ClaimRefDto(),
)

@Serializable
data class ContradictionListDto(val contradictions: List<ContradictionDto> = emptyList())

// ------------------------------------------------------------------ M9 verification
@Serializable
data class StageResultDto(val passed: Boolean? = null)

@Serializable
data class VerificationSummaryDto(
    @SerialName("report_id") val reportId: String = "",
    @SerialName("run_id") val runId: String = "",
    @SerialName("record_id") val recordId: String = "",
    val subject: String = "",
    val verdict: String = "",
    @SerialName("evidence_grade") val evidenceGrade: String = "",
    val stages: Map<String, StageResultDto> = emptyMap(),
    @SerialName("created_at") val createdAt: Double = 0.0,
    /** "m9" for equations and relations; "template" for the M22 template verifier. */
    val method: String = "m9",
)

@Serializable
data class VerificationListDto(
    val verifications: List<VerificationSummaryDto> = emptyList(),
    val stages: List<String> = emptyList(),
    val verdicts: List<String> = emptyList(),
    @SerialName("template_stages") val templateStages: List<String> = emptyList(),
    @SerialName("template_verdicts") val templateVerdicts: List<String> = emptyList(),
)

@Serializable
data class StageProgressDto(
    val stage: String = "",
    val done: Boolean = false,
    val passed: Boolean? = null,
    @SerialName("record_id") val recordId: String? = null,
)

@Serializable
data class ProgressDto(
    @SerialName("run_id") val runId: String = "",
    val stages: List<StageProgressDto> = emptyList(),
    val done: Boolean = false,
    @SerialName("report_id") val reportId: String? = null,
    val verdict: String? = null,
    val method: String = "m9",
)

@Serializable
data class ExecutionRefDto(
    @SerialName("workflow_run_id") val workflowRunId: String = "",
    val status: String = "",
)

@Serializable
data class EffectDto(
    val estimate: Double? = null,
    val lo: Double? = null,
    val hi: Double? = null,
    val se: Double? = null,
    @SerialName("null_level") val nullLevel: Double? = null,
    val measure: String = "",
    val method: String = "",
    @SerialName("n_boot") val nBoot: Int? = null,
)

@Serializable
data class FdrDto(
    val tests: Int? = null,
    val discoveries: Int? = null,
    @SerialName("expected_false_discoveries_at_most") val expectedFalseDiscoveriesAtMost: Double? = null,
    val method: String = "",
)

@Serializable
data class FoldStabilityDto(
    val values: List<Double> = emptyList(),
    val stable: Boolean? = null,
    val cv: Double? = null,
    @SerialName("same_sign_share") val sameSignShare: Double? = null,
)

@Serializable
data class PowerDto(
    val mde: Double? = null,
    @SerialName("power_at_observed") val powerAtObserved: Double? = null,
    @SerialName("target_power") val targetPower: Double? = null,
    @SerialName("observed_excess") val observedExcess: Double? = null,
    val method: String = "",
)

@Serializable
data class SampleDto(
    val adequate: Boolean? = null,
    @SerialName("effective_rows") val effectiveRows: Double? = null,
    @SerialName("required_rows") val requiredRows: Double? = null,
    val rows: Double? = null,
)

@Serializable
data class ReliabilityDto(
    val passed: Boolean? = null,
    val effect: EffectDto? = null,
    @SerialName("effect_ci_above_null") val effectCiAboveNull: Boolean? = null,
    val fdr: FdrDto? = null,
    @SerialName("fold_stability") val foldStability: FoldStabilityDto? = null,
    val power: PowerDto? = null,
    val sample: SampleDto? = null,
)

@Serializable
data class StatisticsDto(
    val reliability: ReliabilityDto? = null,
    @SerialName("purged_cv_passed") val purgedCvPassed: Boolean? = null,
)

@Serializable
data class SensitivityDto(
    val classification: String = "",
    @SerialName("supported_share") val supportedShare: Double? = null,
    @SerialName("computed_share") val computedShare: Double? = null,
    @SerialName("failing_dimensions") val failingDimensions: List<String> = emptyList(),
)

@Serializable
data class ControlCheckDto(
    val name: String = "",
    val passed: Boolean? = null,
    val p: Double? = null,
    val level: Double? = null,
    val status: String = "",
)

@Serializable
data class AdversarialDto(
    val passed: Boolean? = null,
    val checks: List<ControlCheckDto> = emptyList(),
    @SerialName("regime_specific") val regimeSpecific: JsonObject? = null,
    @SerialName("beyond_own") val beyondOwn: JsonObject? = null,
)

@Serializable
data class SignDto(
    val passed: Boolean? = null,
    @SerialName("magnitude_only") val magnitudeOnly: Boolean? = null,
    val consistency: JsonObject? = null,
    val replications: List<JsonElement> = emptyList(),
)

@Serializable
data class ReplicationDto(
    val dataset: String = "",
    val instrument: String = "",
    val timeframe: String = "",
    val status: String = "",
    val p: Double? = null,
    @SerialName("value_nats") val valueNats: Double? = null,
    @SerialName("null_mean_nats") val nullMeanNats: Double? = null,
    @SerialName("rows_tested") val rowsTested: Int? = null,
    @SerialName("same_source") val sameSource: Boolean? = null,
    val reasons: List<String> = emptyList(),
)

@Serializable
data class HoldoutStageDto(
    val holdout: String? = null,
    @SerialName("partner_holdout") val partnerHoldout: String? = null,
    val passed: Boolean? = null,
    val status: String = "",
    val result: JsonObject? = null,
)

@Serializable
data class CodeDto(val verification: String = "", val commit: String? = null)

@Serializable
data class IntervalsDto(
    val fit: List<Long> = emptyList(),
    val test: List<Long> = emptyList(),
    val cv: String = "",
    val holdout: String? = null,
)

@Serializable
data class InfinityEvidenceDto(
    val finding: JsonObject? = null,
    val hypothesis: JsonObject? = null,
    @SerialName("dataset_lineage") val datasetLineage: JsonObject? = null,
    @SerialName("feature_definitions") val featureDefinitions: Map<String, JsonElement> = emptyMap(),
    @SerialName("feature_availability") val featureAvailability: Map<String, JsonElement> = emptyMap(),
    val configuration: Map<String, JsonElement> = emptyMap(),
    @SerialName("configuration_hash") val configurationHash: String = "",
    val code: CodeDto = CodeDto(),
    val intervals: IntervalsDto = IntervalsDto(),
    val statistics: StatisticsDto = StatisticsDto(),
    val sensitivity: SensitivityDto? = null,
    val adversarial: AdversarialDto? = null,
    val sign: SignDto? = null,
    val replication: List<ReplicationDto> = emptyList(),
    val holdout: HoldoutStageDto? = null,
    @SerialName("stage_records") val stageRecords: Map<String, String> = emptyMap(),
    /** M22 template verifier: the template's description, its research result and the cycle's seed. */
    val template: JsonObject? = null,
    @SerialName("research_result") val researchResult: JsonObject? = null,
    val cycle: JsonObject? = null,
)

@Serializable
data class VerificationPayloadDto(
    @SerialName("run_id") val runId: String = "",
    @SerialName("record_id") val recordId: String = "",
    val subject: String = "",
    val verdict: String = "",
    val reasons: List<String> = emptyList(),
    val classifications: List<String> = emptyList(),
    @SerialName("never_assigned") val neverAssigned: List<String> = emptyList(),
    val stages: Map<String, StageResultDto> = emptyMap(),
    val evidence: InfinityEvidenceDto = InfinityEvidenceDto(),
    @SerialName("result_hash") val resultHash: String = "",
    val actor: String = "",
    val trading: String = "",
    /** "template" for the M22 template verifier; M9 reports carry no method. */
    val method: String = "m9",
)

@Serializable
data class VerificationReportDto(
    @SerialName("record_id") val recordId: String = "",
    @SerialName("created_at") val createdAt: Double = 0.0,
    val dataset: String = "",
    val instrument: String = "",
    val timeframe: String = "",
    @SerialName("code_version") val codeVersion: String = "",
    @SerialName("config_hash") val configHash: String = "",
    @SerialName("evidence_grade") val evidenceGrade: String = "",
    val limitations: List<String> = emptyList(),
    val title: String = "",
    val payload: VerificationPayloadDto = VerificationPayloadDto(),
    @SerialName("record_hash") val recordHash: String = "",
)

@Serializable
data class VerificationDetailDto(
    val progress: ProgressDto = ProgressDto(),
    val report: VerificationReportDto? = null,
    val verified: Boolean? = null,
    val execution: ExecutionRefDto? = null,
    val controls: Map<String, String>? = null,
)

/** VerifyConfigIn; the defaults are the backend's. */
@Serializable
data class VerifyConfigBody(
    val alpha: Double = 0.05,
    val permutations: Int = 99,
    @SerialName("cv_folds") val cvFolds: Int = 5,
    @SerialName("cv_permutations") val cvPermutations: Int = 49,
    @SerialName("max_rows") val maxRows: Int? = null,
    val window: Int = 20,
    val seed: Int = 0,
    @SerialName("holdout_id") val holdoutId: String? = null,
    val dataset: String? = null,
)

@Serializable
data class VerificationRequestBody(
    @SerialName("record_id") val recordId: String,
    val config: VerifyConfigBody,
)

@Serializable
data class ReproductionDto(
    val verdict: String = "",
    @SerialName("record_id") val recordId: String = "",
    val original: String = "",
    val again: String = "",
    @SerialName("original_hash") val originalHash: String = "",
    @SerialName("new_hash") val newHash: String = "",
)

// ------------------------------------------------------------------ holdouts
/** Registration metadata only. Nothing here can carry an observation. */
@Serializable
data class HoldoutPayloadDto(
    @SerialName("dataset_id") val datasetId: String = "",
    val version: String = "",
    @SerialName("content_hash") val contentHash: String = "",
    @SerialName("holdout_start") val holdoutStart: Long = 0,
    @SerialName("holdout_rows") val holdoutRows: Int = 0,
    @SerialName("research_rows") val researchRows: Int = 0,
    val budget: Int = 0,
    val purpose: String = "",
    @SerialName("registered_by") val registeredBy: String = "",
    @SerialName("registered_at") val registeredAt: Double = 0.0,
)

@Serializable
data class HoldoutAccessDto(
    @SerialName("record_id") val recordId: String = "",
    @SerialName("query_hash") val queryHash: String = "",
    val outcome: String = "",
    val repeat: Boolean = false,
    val actor: String = "",
    val at: Double = 0.0,
)

@Serializable
data class HoldoutInvalidationDto(@SerialName("record_id") val recordId: String = "", val reason: String = "")

@Serializable
data class HoldoutDto(
    @SerialName("record_id") val recordId: String = "",
    @SerialName("created_at") val createdAt: Double = 0.0,
    val dataset: String = "",
    val instrument: String = "",
    val timeframe: String = "",
    @SerialName("code_version") val codeVersion: String = "",
    @SerialName("record_hash") val recordHash: String = "",
    val payload: HoldoutPayloadDto = HoldoutPayloadDto(),
    val status: String = "",
    val invalidations: List<HoldoutInvalidationDto> = emptyList(),
    val accesses: List<HoldoutAccessDto> = emptyList(),
    @SerialName("distinct_configurations") val distinctConfigurations: Int = 0,
    @SerialName("budget_left") val budgetLeft: Int = 0,
)

@Serializable
data class HoldoutListDto(val holdouts: List<HoldoutDto> = emptyList())

// ------------------------------------------------------------------ calibration and meta
@Serializable
data class CalibrationScenarioDto(
    val scenario: String = "",
    val passed: Boolean? = null,
    @SerialName("record_id") val recordId: String = "",
    val seconds: Double? = null,
    val checks: JsonElement = JsonNull,
)

@Serializable
data class CalibrationReportDto(
    @SerialName("report_id") val reportId: String = "",
    @SerialName("created_at") val createdAt: Double = 0.0,
    @SerialName("run_id") val runId: String = "",
    val passed: Boolean? = null,
    val scenarios: List<CalibrationScenarioDto> = emptyList(),
    val config: Map<String, JsonElement> = emptyMap(),
)

@Serializable
data class CalibrationListDto(val calibrations: List<CalibrationReportDto> = emptyList())

@Serializable
data class MethodPerformanceDto(
    val runs: Int = 0,
    val candidates: Int = 0,
    val survivors: Int = 0,
    val reproduced: Int = 0,
    val seconds: Double? = null,
    @SerialName("reproduction_rate_posterior_mean") val reproductionRatePosteriorMean: Double? = null,
    @SerialName("reproduction_rate_90") val reproductionRate90: List<Double> = emptyList(),
    @SerialName("seconds_per_reproduced") val secondsPerReproduced: Double? = null,
)

@Serializable
data class MethodVerificationDto(
    val verified: Int = 0,
    @SerialName("by_verdict") val byVerdict: Map<String, Int> = emptyMap(),
    val robust: Int = 0,
    @SerialName("robust_rate_posterior_mean") val robustRatePosteriorMean: Double? = null,
)

@Serializable
data class VerificationMetaDto(
    val methods: Map<String, MethodVerificationDto> = emptyMap(),
    @SerialName("verifications_considered") val verificationsConsidered: Int = 0,
)

@Serializable
data class MetaPerformanceDto(
    val methods: Map<String, MethodPerformanceDto> = emptyMap(),
    @SerialName("runs_considered") val runsConsidered: Int = 0,
    val definition: String = "",
    val verification: VerificationMetaDto = VerificationMetaDto(),
)

// ------------------------------------------------------------- compute (M13)
@Serializable
data class ComputeGpuDto(
    val supported: Boolean = false,
    val detected: Boolean? = null,
    val note: String = "",
)

@Serializable
data class ComputeHostDto(
    val cpus: Int? = null,
    @SerialName("memory_mb") val memoryMb: Int? = null,
    @SerialName("cgroup_memory_limit_mb") val cgroupMemoryLimitMb: Int? = null,
    @SerialName("cgroup_cpu_quota") val cgroupCpuQuota: Double? = null,
    val gpu: ComputeGpuDto = ComputeGpuDto(),
    @SerialName("measured_by") val measuredBy: String = "",
)

@Serializable
data class ComputeIsolationDto(val available: Boolean = false, val detail: String = "", val boundary: String = "")

@Serializable
data class ComputePoolDto(
    @SerialName("max_parallel") val maxParallel: Int = 0,
    @SerialName("memory_budget_mb") val memoryBudgetMb: Int = 0,
    val scope: String = "",
)

@Serializable
data class ComputeLimitsDto(
    @SerialName("cpu_seconds") val cpuSeconds: Double = 0.0,
    @SerialName("memory_mb") val memoryMb: Int = 0,
    @SerialName("wall_seconds") val wallSeconds: Double = 0.0,
    val gpus: Int = 0,
    @SerialName("max_output_mb") val maxOutputMb: Int = 0,
    val threads: Int = 0,
)

@Serializable
data class ComputeQuotaDto(
    @SerialName("max_active_runs") val maxActiveRuns: Int = 0,
    @SerialName("cpu_seconds_per_day") val cpuSecondsPerDay: Double = 0.0,
)

@Serializable
data class ComputeUsageDto(
    @SerialName("active_runs") val activeRuns: Int = 0,
    @SerialName("charged_cpu_seconds_24h") val chargedCpuSeconds24h: Double = 0.0,
    @SerialName("runs_24h") val runs24h: Int = 0,
)

@Serializable
data class ComputeFailureDto(
    val question: String = "",
    val method: String = "",
    val status: String = "",
    val error: String = "",
)

@Serializable
data class CycleComputeDto(
    val mode: String = "",
    val parallelism: Int = 1,
    val jobs: Int? = null,
    val succeeded: Int? = null,
    val failed: List<ComputeFailureDto> = emptyList(),
    val skipped: Int? = null,
    @SerialName("cpu_s_reported") val cpuSecondsReported: Double? = null,
    @SerialName("cpu_s_unreported_jobs") val unreportedJobs: Int? = null,
    @SerialName("max_rss_mb") val maxRssMb: Double? = null,
    @SerialName("wall_s") val wallSeconds: Double? = null,
    val incomplete: Boolean = false,
)

@Serializable
data class ComputeRecentDto(
    @SerialName("workflow_run_id") val workflowRunId: String = "",
    val status: String = "",
    @SerialName("created_at") val createdAt: Double = 0.0,
    @SerialName("charge_cpu_s") val chargeCpuSeconds: Double? = null,
    val compute: CycleComputeDto? = null,
)

/** GET /infinity/compute: measured host, isolation, limits, the caller's quota and recent cycles. */
@Serializable
data class ComputeDto(
    val host: ComputeHostDto = ComputeHostDto(),
    val isolation: ComputeIsolationDto = ComputeIsolationDto(),
    val pool: ComputePoolDto = ComputePoolDto(),
    @SerialName("job_limits") val jobLimits: ComputeLimitsDto = ComputeLimitsDto(),
    @SerialName("cycle_seconds") val cycleSeconds: Double = 0.0,
    val quota: ComputeQuotaDto = ComputeQuotaDto(),
    @SerialName("registered_jobs") val registeredJobs: List<String> = emptyList(),
    val usage: ComputeUsageDto? = null,
    val ledger: String = "",
    @SerialName("recent_cycles") val recentCycles: List<ComputeRecentDto> = emptyList(),
)

// ---------------------------------------------------- model templates (M14)
@Serializable
data class TemplateDto(
    val id: String = "",
    val discipline: String = "",
    val model: String = "",
    val reference: String = "",
    val mapping: Map<String, String> = emptyMap(),
    val prediction: String = "",
    val baseline: String = "",
    val falsification: String = "",
    val placebo: String = "",
    @SerialName("required_data") val requiredData: List<String> = emptyList(),
    val family: String = "",
    @SerialName("verifiable_by_m9") val verifiableByM9: Boolean = false,
    @SerialName("testable_on_stored_ohlcv") val testableOnStoredOhlcv: Boolean = false,
    @SerialName("not_testable_reason") val notTestableReason: String? = null,
    val limitations: List<String> = emptyList(),
    val version: String = "",
)

/** GET /infinity/templates: the static catalogue of cross-disciplinary model templates. */
@Serializable
data class TemplateCatalogueDto(
    val version: String = "",
    val templates: List<TemplateDto> = emptyList(),
    val note: String = "",
)

// ------------------------------------------------------- market physics (M21)
/** POST /infinity/physics/profile request: research rows only; the backend never reads a holdout. */
@Serializable
data class PhysicsProfileRequestDto(
    val dataset: String,
    val surrogates: Int = 19,
    val seed: Int = 0,
)

/**
 * One descriptive measurement read against its own surrogates. ``value`` and the
 * statistics are null when the estimator is undefined on the series (for example
 * a correlation dimension with no scaling range); nothing is filled in.
 */
@Serializable
data class PhysicsMeasurementDto(
    val name: String = "",
    val value: Double? = null,
    val surrogate: String = "",
    @SerialName("null_median") val nullMedian: Double? = null,
    val z: Double? = null,
    val p: Double? = null,
    val rows: Int = 0,
    val reading: String = "",
    val meaning: String = "",
    val reliable: Boolean = false,
)

/** Exactly-zero returns: flat filler bars make ordinal and small-distance measures unreliable. */
@Serializable
data class PhysicsDataCheckDto(
    val share: Double = 0.0,
    @SerialName("longest_run") val longestRun: Int = 0,
    val limit: Double = 0.0,
    val reliable: Boolean = false,
    val reason: String? = null,
)

@Serializable
data class PhysicsSaturationDto(
    val saturated: Boolean = false,
    val plateau: Double? = null,
    val spread: Double? = null,
    val reason: String = "",
)

@Serializable
data class PhysicsCorrelationDimensionDto(
    @SerialName("by_dimension") val byDimension: Map<String, Double?> = emptyMap(),
    val limit: Double = 0.0,
    val saturation: PhysicsSaturationDto = PhysicsSaturationDto(),
)

@Serializable
data class PhysicsProfileDto(
    val dataset: String = "",
    val instrument: String = "",
    val timeframe: String = "",
    @SerialName("research_rows") val researchRows: Int = 0,
    @SerialName("data_end") val dataEnd: Long? = null,
    @SerialName("holdout_cut") val holdoutCut: Long? = null,
    val version: String = "",
    @SerialName("rows_available") val rowsAvailable: Int = 0,
    val surrogates: Int = 0,
    val seed: Int = 0,
    val measurements: List<PhysicsMeasurementDto> = emptyList(),
    @SerialName("data_check") val dataCheck: PhysicsDataCheckDto = PhysicsDataCheckDto(),
    @SerialName("correlation_dimension") val correlationDimension: PhysicsCorrelationDimensionDto =
        PhysicsCorrelationDimensionDto(),
    val note: String = "",
)

// ------------------------------------------------------- Strategy DNA (M15)
/** One Strategy DNA record: an invention from one finding (refused, no survivor, or survivor). */
@Serializable
data class StrategyDnaDto(
    @SerialName("dna_id") val dnaId: String = "",
    @SerialName("record_id") val recordId: String? = null,
    @SerialName("report_id") val reportId: String? = null,
    val verdict: String? = null,
    val dataset: String = "",
    val instrument: String = "",
    val timeframe: String = "",
    val series: String = "",
    val outcome: String = "",
    val reasons: List<String> = emptyList(),
    val trials: Int = 0,
    val validated: Int = 0,
    val survivors: List<String> = emptyList(),
    @SerialName("cost_bps") val costBps: Double? = null,
    @SerialName("evidence_grade") val evidenceGrade: String = "",
    @SerialName("created_at") val createdAt: Double = 0.0,
)

/** The M9 gate for one finding: whether it may seed invention, and why not. */
@Serializable
data class StrategyGateDto(
    @SerialName("record_id") val recordId: String = "",
    val kind: String = "",
    val target: String? = null,
    @SerialName("report_id") val reportId: String? = null,
    val verdict: String? = null,
    @SerialName("holdout_passed") val holdoutPassed: Boolean? = null,
    val eligible: Boolean = false,
    val reasons: List<String> = emptyList(),
    @SerialName("required_verdict") val requiredVerdict: String = "",
)

/** GET /infinity/strategies (with record_id: plus that finding's gate). */
@Serializable
data class StrategyListDto(
    val strategies: List<StrategyDnaDto> = emptyList(),
    val gate: StrategyGateDto? = null,
    val ladder: List<String> = emptyList(),
    @SerialName("required_verdict") val requiredVerdict: String = "",
    val never: List<String> = emptyList(),
    @SerialName("research_store") val researchStore: Boolean = false,
)

@Serializable
data class InventConfigBody(
    @SerialName("cost_bps") val costBps: Double = 5.0,
    val seed: Int = 0,
    @SerialName("adversarial_top") val adversarialTop: Int = 2,
    @SerialName("max_trials") val maxTrials: Int = 36,
)

@Serializable
data class InventRequestBody(
    @SerialName("record_id") val recordId: String,
    val config: InventConfigBody = InventConfigBody(),
)

// ------------------------------------------------- Self-improvement (M16)
/** One proposal row from GET /infinity/improvements. [state] is the lifecycle the backend derives. */
@Serializable
data class ImprovementRowDto(
    @SerialName("proposal_id") val proposalId: String = "",
    val title: String = "",
    val author: String = "",
    @SerialName("author_kind") val authorKind: String = "",
    val status: String = "",
    val state: String? = null,
    @SerialName("base_commit") val baseCommit: String = "",
    val paths: List<String> = emptyList(),
    val reasons: List<String> = emptyList(),
    @SerialName("diff_sha256") val diffSha256: String = "",
    @SerialName("created_at") val createdAt: Double = 0.0,
)

@Serializable
data class ImprovementPolicyDto(
    val editable: String = "",
    @SerialName("new_tests") val newTests: String = "",
    @SerialName("protected_modules") val protectedModules: Map<String, String> = emptyMap(),
    val never: List<String> = emptyList(),
)

/** GET /infinity/improvements. */
@Serializable
data class ImprovementListDto(
    val proposals: List<ImprovementRowDto> = emptyList(),
    val policy: ImprovementPolicyDto = ImprovementPolicyDto(),
    @SerialName("source_configured") val sourceConfigured: Boolean = false,
    @SerialName("sandbox_runtime") val sandboxRuntime: String = "",
)

@Serializable
data class StaticCheckDto(val blocking: Int = 0)

@Serializable
data class ImprovementPayloadDto(
    val motivation: String = "",
    val diff: String = "",
    @SerialName("reverse_diff_sha256") val reverseDiffSha256: String = "",
    val static: StaticCheckDto = StaticCheckDto(),
)

@Serializable
data class ImprovementRecordDto(
    @SerialName("record_id") val recordId: String = "",
    val payload: ImprovementPayloadDto = ImprovementPayloadDto(),
)

/** One sandbox gate (improvement_evaluation record payload). */
@Serializable
data class GatePayloadDto(
    val status: String = "",
    val gate: String = "",
    val reasons: List<String> = emptyList(),
    val runner: String = "",
    val attempt: Int = 0,
    val seconds: Double? = null,
)

@Serializable
data class GateRecordDto(
    @SerialName("record_id") val recordId: String = "",
    @SerialName("created_at") val createdAt: Double = 0.0,
    val payload: GatePayloadDto = GatePayloadDto(),
)

@Serializable
data class DecisionPayloadDto(
    val decision: String = "",
    val actor: String = "",
    val reason: String = "",
    val version: String? = null,
    @SerialName("applied_by_system") val appliedBySystem: Boolean = false,
)

@Serializable
data class DecisionRecordDto(
    @SerialName("record_id") val recordId: String = "",
    val payload: DecisionPayloadDto = DecisionPayloadDto(),
)

/** GET /infinity/improvements/{id}: the proposal, every gate (oldest first) and the decision. */
@Serializable
data class ImprovementDetailDto(
    val proposal: ImprovementRecordDto = ImprovementRecordDto(),
    val summary: ImprovementRowDto = ImprovementRowDto(),
    val state: String = "",
    val evaluations: List<GateRecordDto> = emptyList(),
    val decision: DecisionRecordDto? = null,
    val verified: Boolean = false,
)

@Serializable
data class ImprovementDecisionBody(val decision: String, val reason: String)

@Serializable
data class ImprovementDecisionDto(
    val decision: DecisionRecordDto = DecisionRecordDto(),
    @SerialName("applied_by_system") val appliedBySystem: Boolean = false,
)

// ----------------------------------------------- Research programmes (M25)
/** The configuration a programme was created with (its research_program record). */
@Serializable
data class ProgramConfigDto(
    @SerialName("feed_id") val feedId: String = "",
    val kinds: List<String> = emptyList(),
    val templates: List<String> = emptyList(),
    @SerialName("max_questions") val maxQuestions: Int = 0,
    val seed: Long = 0,
    val candidates: Int = 0,
    @SerialName("holdout_rows") val holdoutRows: Int = 0,
    @SerialName("max_rounds") val maxRounds: Int = 0,
)

/** One result pre-registered before the forward bars existed. */
@Serializable
data class ProgramCandidateDto(
    @SerialName("record_id") val recordId: String = "",
    val subject: String? = null,
    val method: String? = null,
    @SerialName("evidence_grade") val evidenceGrade: String? = null,
)

/** The M9 (or M22 template) verdict on one candidate, read once on the forward holdout. */
@Serializable
data class ProgramVerdictDto(
    @SerialName("record_id") val recordId: String = "",
    @SerialName("run_id") val runId: String = "",
    val verdict: String = "",
    @SerialName("report_id") val reportId: String? = null,
    val holdout: String? = null,
    val reasons: List<String> = emptyList(),
)

/** One round: research, pre-registration, the wait for later bars, the holdout and the verdicts. */
@Serializable
data class ProgramRoundDto(
    val round: Int = 0,
    val phase: String = "",
    val snapshot: String? = null,
    @SerialName("cycle_id") val cycleId: String? = null,
    @SerialName("research_end") val researchEnd: Long? = null,
    @SerialName("holdout_start") val holdoutStart: Long? = null,
    val candidates: List<ProgramCandidateDto> = emptyList(),
    @SerialName("preregistered_at") val preregisteredAt: Double? = null,
    @SerialName("preregistration_id") val preregistrationId: String? = null,
    @SerialName("holdout_id") val holdoutId: String? = null,
    @SerialName("holdout_dataset") val holdoutDataset: String? = null,
    @SerialName("holdout_registered_at") val holdoutRegisteredAt: Double? = null,
    @SerialName("holdout_status") val holdoutStatus: String? = null,
    val outcome: String? = null,
    val reason: String? = null,
    val verdicts: List<ProgramVerdictDto> = emptyList(),
    @SerialName("closed_at") val closedAt: Double? = null,
)

@Serializable
data class ProgramStepResultDto(
    val action: String = "",
    val phase: String? = null,
    val round: Int? = null,
    val dataset: String? = null,
    val reason: String? = null,
    @SerialName("bars_after") val barsAfter: Int? = null,
    val needed: Int? = null,
)

/** One programme workflow execution (GET /infinity/programs/{id} recent_steps). */
@Serializable
data class ProgramStepDto(
    @SerialName("workflow_run_id") val workflowRunId: String = "",
    val status: String = "",
    @SerialName("created_at") val createdAt: Double = 0.0,
    val result: ProgramStepResultDto? = null,
)

/** GET /infinity/programs/{id}; the list and the control routes return the same view without recent_steps. */
@Serializable
data class ProgramDto(
    @SerialName("program_id") val programId: String = "",
    @SerialName("feed_id") val feedId: String = "",
    val instrument: String = "",
    val timeframe: String = "",
    val owner: String = "",
    @SerialName("created_at") val createdAt: Double = 0.0,
    val config: ProgramConfigDto = ProgramConfigDto(),
    val status: String = "",
    val phase: String = "",
    @SerialName("rounds_closed") val roundsClosed: Int = 0,
    val rounds: List<ProgramRoundDto> = emptyList(),
    @SerialName("subscription_id") val subscriptionId: String? = null,
    @SerialName("code_version") val codeVersion: String = "",
    val limitations: List<String> = emptyList(),
    @SerialName("recent_steps") val recentSteps: List<ProgramStepDto> = emptyList(),
)

@Serializable
data class ProgramListDto(
    val programs: List<ProgramDto> = emptyList(),
    val phases: List<String> = emptyList(),
)

/** POST /infinity/programs. Null kinds lets the backend use every kind that fits one feed. */
@Serializable
data class ProgramRequestBody(
    @SerialName("feed_id") val feedId: String,
    val kinds: List<String>? = null,
    @SerialName("max_questions") val maxQuestions: Int = 4,
    val candidates: Int = 3,
    @SerialName("holdout_rows") val holdoutRows: Int = 500,
    @SerialName("max_rounds") val maxRounds: Int = 10,
)

@Serializable
data class ProgramControlBody(val reason: String = "")

// ------------------------------------------------------------------ API
interface InfinityApi {
    @GET("infinity/status")
    suspend fun status(): InfinityStatusDto

    @POST("infinity/cycles")
    suspend fun startCycle(@Body body: CycleRequestBody): StartedDto

    @GET("infinity/compute")
    suspend fun compute(): ComputeDto

    @GET("infinity/templates")
    suspend fun templates(): TemplateCatalogueDto

    @POST("infinity/physics/profile")
    suspend fun physicsProfile(@Body body: PhysicsProfileRequestDto): PhysicsProfileDto

    @GET("infinity/cycles")
    suspend fun cycles(@Query("limit") limit: Int = 20): CycleListDto

    @GET("infinity/questions")
    suspend fun questions(@Query("limit") limit: Int = 100): QuestionListDto

    @GET("infinity/hypotheses")
    suspend fun hypotheses(
        @Query("classification") classification: String? = null,
        @Query("limit") limit: Int = 100,
    ): InfinityHypothesisListDto

    @GET("infinity/records/{id}")
    suspend fun record(@Path("id") recordId: String, @Query("depth") depth: Int = 1): RecordDetailDto

    @GET("infinity/search")
    suspend fun search(
        @Query("q") query: String,
        @Query("kind") kind: String? = null,
        @Query("limit") limit: Int = 20,
    ): SearchListDto

    @GET("infinity/contradictions")
    suspend fun contradictions(@Query("limit") limit: Int = 50): ContradictionListDto

    @GET("infinity/meta/performance")
    suspend fun metaPerformance(): MetaPerformanceDto

    @POST("infinity/verifications")
    suspend fun startVerification(@Body body: VerificationRequestBody): StartedDto

    @GET("infinity/verifications")
    suspend fun verifications(
        @Query("record_id") recordId: String? = null,
        @Query("verdict") verdict: String? = null,
        @Query("limit") limit: Int = 50,
    ): VerificationListDto

    @GET("infinity/verifications/{runId}")
    suspend fun verification(@Path("runId") runId: String): VerificationDetailDto

    @POST("infinity/verifications/{reportId}/reproduce")
    suspend fun reproduce(@Path("reportId") reportId: String): ReproductionDto

    /** M15: Strategy DNA records; with recordId also the M9 gate for that finding. */
    @GET("infinity/strategies")
    suspend fun strategies(
        @Query("record_id") recordId: String? = null,
        @Query("limit") limit: Int = 50,
    ): StrategyListDto

    /** M15: invent strategies from one finding (400 with reasons when the gate refuses). */
    @POST("infinity/strategies")
    suspend fun startInvention(@Body body: InventRequestBody): StartedDto

    /** M16: self-improvement proposals (never applied by the system). */
    @GET("infinity/improvements")
    suspend fun improvements(@Query("limit") limit: Int = 50): ImprovementListDto

    @GET("infinity/improvements/{proposalId}")
    suspend fun improvement(@Path("proposalId") proposalId: String): ImprovementDetailDto

    /** M16: start the sandbox regression gate (blocked without Docker, never passed). */
    @POST("infinity/improvements/{proposalId}/evaluate")
    suspend fun evaluateImprovement(@Path("proposalId") proposalId: String): StartedDto

    /** M16: approve or reject (admin; the backend refuses the proposer and an unpassed gate). */
    @POST("infinity/improvements/{proposalId}/decision")
    suspend fun decideImprovement(
        @Path("proposalId") proposalId: String,
        @Body body: ImprovementDecisionBody,
    ): ImprovementDecisionDto

    /** M25: autonomous research programmes over one live feed. */
    @GET("infinity/programs")
    suspend fun programs(@Query("limit") limit: Int = 50): ProgramListDto

    @GET("infinity/programs/{programId}")
    suspend fun program(@Path("programId") programId: String): ProgramDto

    @POST("infinity/programs")
    suspend fun createProgram(@Body body: ProgramRequestBody): ProgramDto

    /** M25: pause, resume or stop; [action] is checked by the caller. Stop is final. */
    @POST("infinity/programs/{programId}/{action}")
    suspend fun controlProgram(
        @Path("programId") programId: String,
        @Path("action") action: String,
        @Body body: ProgramControlBody,
    ): ProgramDto

    /** M25: ask for one step now (409 program_not_active unless the programme is active). */
    @POST("infinity/programs/{programId}/step")
    suspend fun stepProgram(@Path("programId") programId: String): StartedDto

    @GET("infinity/calibrations")
    suspend fun calibrations(@Query("limit") limit: Int = 20): CalibrationListDto

    @GET("infinity/holdouts")
    suspend fun holdouts(@Query("instrument") instrument: String? = null): HoldoutListDto

    @GET("infinity/holdouts/{id}")
    suspend fun holdout(@Path("id") holdoutId: String): HoldoutDto
}

class RetrofitInfinityApiFactory {
    // Reproduction re-runs every verification stage synchronously; a physics
    // profile (M26 caller) computes its surrogates synchronously too.
    fun create(baseUrl: String, callTimeoutSeconds: Long = 120): InfinityApi {
        require(callTimeoutSeconds in 1..600) { "call timeout must be 1..600 seconds" }
        val client = secureClientBuilder()
            .callTimeout(Duration.ofSeconds(callTimeoutSeconds))
            .build()
        val normalized = if (baseUrl.endsWith("/")) baseUrl else "$baseUrl/"
        validateBaseUrl(normalized)
        return Retrofit.Builder()
            .baseUrl(normalized)
            .client(client)
            .addConverterFactory(infinityJson.asConverterFactory("application/json".toMediaType()))
            .build()
            .create(InfinityApi::class.java)
    }
}

// ------------------------------------------------------------------ errors
/** A failed call as the backend described it; no token or body beyond code and message. */
data class ApiFailure(val httpStatus: Int?, val code: String, val message: String) {
    val offline: Boolean get() = httpStatus == null && code == "offline"
}

fun apiFailure(error: Throwable): ApiFailure = when (error) {
    is HttpException -> {
        val raw = runCatching { error.response()?.errorBody()?.string() }.getOrNull().orEmpty()
        val obj = runCatching { infinityJson.parseToJsonElement(raw).jsonObject["error"]?.jsonObject }
            .getOrNull()
        val code = (obj?.get("code") as? JsonPrimitive)?.content.orEmpty()
        val message = (obj?.get("message") as? JsonPrimitive)?.content.orEmpty()
        // FastAPI validation errors are {"detail": [...]} without an error object.
        ApiFailure(error.code(), code.ifEmpty { "http_${error.code()}" }, message.ifEmpty { raw.take(300) })
    }
    is IOException -> ApiFailure(null, "offline", "the backend did not answer")
    else -> ApiFailure(null, "client_error", error.message ?: error.javaClass.simpleName)
}

// ------------------------------------------------------------------ JSON display helpers
/** A JSON value as one line of plain text, numbers rounded for reading. */
fun jsonText(e: JsonElement?, maxChars: Int = 400): String = when (e) {
    null, is JsonNull -> "—"
    is JsonPrimitive -> if (e.isString) e.content else {
        e.longOrNull?.toString() ?: e.doubleOrNull?.let(::formatNumber) ?: e.booleanOrNull?.toString()
            ?: e.content
    }
    is JsonArray -> e.joinToString(", ", "[", "]") { jsonText(it, maxChars) }
    is JsonObject -> e.entries.joinToString(", ", "{", "}") { "${it.key}: ${jsonText(it.value, maxChars)}" }
}.take(maxChars)

/** Top-level fields of an object as label/value pairs, in backend order. */
fun jsonPairs(o: JsonObject?): List<Pair<String, String>> =
    o?.entries?.map { it.key to jsonText(it.value) } ?: emptyList()

fun jsonString(o: JsonObject?, key: String): String? =
    (o?.get(key) as? JsonPrimitive)?.takeUnless { it is JsonNull }?.content

fun jsonObject(o: JsonObject?, key: String): JsonObject? = o?.get(key) as? JsonObject

fun jsonDouble(o: JsonObject?, key: String): Double? = (o?.get(key) as? JsonPrimitive)?.doubleOrNull

fun jsonBool(o: JsonObject?, key: String): Boolean? = (o?.get(key) as? JsonPrimitive)?.booleanOrNull

/** p-values and nats span many orders of magnitude: fixed decimals would print 0.000. */
fun formatNumber(v: Double): String = when {
    v.isNaN() -> "NaN"
    v == 0.0 -> "0"
    kotlin.math.abs(v) >= 1000 -> String.format(Locale.ROOT, "%.0f", v)
    kotlin.math.abs(v) >= 1 -> String.format(Locale.ROOT, "%.3f", v).trimEnd('0').trimEnd('.')
    kotlin.math.abs(v) >= 0.001 -> String.format(Locale.ROOT, "%.4f", v).trimEnd('0').trimEnd('.')
    else -> String.format(Locale.ROOT, "%.2e", v)
}

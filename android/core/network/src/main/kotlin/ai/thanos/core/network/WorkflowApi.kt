package ai.thanos.core.network

import java.time.Duration
import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonNull
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.jsonObject
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import retrofit2.HttpException
import retrofit2.Retrofit
import retrofit2.converter.kotlinx.serialization.asConverterFactory
import retrofit2.http.Body
import retrofit2.http.GET
import retrofit2.http.POST
import retrofit2.http.Path
import retrofit2.http.Query

@Serializable
data class WorkflowQueueDto(
    val mode: String = "",
    val status: String = "",
    val reason: String = "",
    val length: Long? = null,
    val pending: Long? = null,
)

@Serializable
data class WorkflowWorkerDto(
    val id: String = "",
    val hostname: String = "",
    val status: String = "",
    @SerialName("queue_mode") val queueMode: String = "",
    val concurrency: Int = 0,
    @SerialName("heartbeat_age_s") val heartbeatAgeS: Double? = null,
)

@Serializable
data class WorkflowSystemDto(
    val status: String = "",
    val database: String = "",
    val queue: WorkflowQueueDto = WorkflowQueueDto(),
    val authenticated: Boolean = false,
    @SerialName("live_trading") val liveTrading: String = "",
    val workers: List<WorkflowWorkerDto> = emptyList(),
    @SerialName("active_workers") val activeWorkers: Int = 0,
    @SerialName("executions_by_status") val executionsByStatus: Map<String, Int> = emptyMap(),
    @SerialName("outbox_backlog") val outboxBacklog: Int = 0,
    @SerialName("dead_letters_open") val deadLettersOpen: Int = 0,
    @SerialName("approvals_pending") val approvalsPending: Int = 0,
    val note: String? = null,
)

@Serializable
data class WorkflowSummaryDto(
    val id: String = "",
    val name: String = "",
    val description: String = "",
    val enabled: Boolean = false,
    @SerialName("latest_version") val latestVersion: Int = 0,
)

@Serializable
data class WorkflowListDto(val workflows: List<WorkflowSummaryDto> = emptyList())

@Serializable
data class WorkflowErrorDto(val category: String = "", val message: String = "")

@Serializable
data class WorkflowRunDto(
    val id: String = "",
    @SerialName("workflow_id") val workflowId: String = "",
    val version: Int = 0,
    val status: String = "",
    val error: WorkflowErrorDto? = null,
    val trigger: String = "",
    @SerialName("created_at") val createdAt: Double = 0.0,
    @SerialName("started_at") val startedAt: Double? = null,
    @SerialName("updated_at") val updatedAt: Double? = null,
    @SerialName("finished_at") val finishedAt: Double? = null,
    @SerialName("step_counts") val stepCounts: Map<String, Int> = emptyMap(),
    val outputs: JsonElement = JsonNull,
)

@Serializable
data class WorkflowRunListDto(val runs: List<WorkflowRunDto> = emptyList())

@Serializable
data class ExecuteResultDto(val run: WorkflowRunDto = WorkflowRunDto(), val created: Boolean = false)

@Serializable
data class StepAttemptDto(
    val attempt: Int = 0,
    val kind: String = "",
    val status: String = "",
    @SerialName("duration_ms") val durationMs: Long? = null,
    @SerialName("error_category") val errorCategory: String? = null,
)

@Serializable
data class WorkflowStepDto(
    @SerialName("step_id") val stepId: String = "",
    val type: String = "",
    val status: String = "",
    val attempt: Int = 0,
    val error: WorkflowErrorDto? = null,
    @SerialName("outcome_uncertain") val outcomeUncertain: Boolean = false,
    @SerialName("approval_id") val approvalId: String? = null,
    val attempts: List<StepAttemptDto> = emptyList(),
)

@Serializable
data class WorkflowStepListDto(val steps: List<WorkflowStepDto> = emptyList())

@Serializable
data class WorkflowApprovalDto(
    val id: String = "",
    @SerialName("execution_id") val executionId: String = "",
    @SerialName("step_id") val stepId: String = "",
    val action: String = "",
    @SerialName("action_hash") val actionHash: String = "",
    val reason: String = "",
    val risk: String = "",
    val status: String = "",
    @SerialName("expires_at") val expiresAt: Double = 0.0,
    @SerialName("approver_ref") val approverRef: String? = null,
)

@Serializable
data class WorkflowApprovalListDto(val approvals: List<WorkflowApprovalDto> = emptyList())

@Serializable
data class WorkflowScheduleDto(
    val id: String = "",
    val name: String = "",
    @SerialName("workflow_id") val workflowId: String = "",
    val kind: String = "",
    val enabled: Boolean = false,
    @SerialName("next_run_at") val nextRunAt: Double? = null,
)

@Serializable
data class WorkflowScheduleListDto(val schedules: List<WorkflowScheduleDto> = emptyList())

@Serializable
data class ExecuteRequestDto(val inputs: JsonObject = JsonObject(emptyMap()))

@Serializable
data class RunControlDto(val actor: String, val reason: String = "")

/** The hash the approver was shown; the backend refuses the decision if the action changed since. */
@Serializable
data class DecisionDto(
    val approver: String,
    val note: String = "",
    @SerialName("action_hash") val actionHash: String,
)

interface WorkflowApi {
    @GET("workflow-system")
    suspend fun system(): WorkflowSystemDto

    @GET("workflows")
    suspend fun workflows(): WorkflowListDto

    @POST("workflows/{id}/execute")
    suspend fun execute(@Path("id") workflowId: String, @Body body: ExecuteRequestDto): ExecuteResultDto

    @GET("workflow-runs")
    suspend fun runs(
        @Query("limit") limit: Int = 30,
        @Query("workflow_id") workflowId: String? = null,
    ): WorkflowRunListDto

    @GET("workflow-runs/{id}")
    suspend fun run(@Path("id") runId: String): WorkflowRunDto

    @GET("workflow-runs/{id}/steps")
    suspend fun steps(@Path("id") runId: String): WorkflowStepListDto

    @POST("workflow-runs/{id}/{action}")
    suspend fun control(
        @Path("id") runId: String,
        @Path("action") action: String,
        @Body body: RunControlDto,
    ): WorkflowRunDto

    @GET("workflow-approvals")
    suspend fun approvals(@Query("status") status: String = "pending"): WorkflowApprovalListDto

    @POST("workflow-approvals/{id}/{decision}")
    suspend fun decide(
        @Path("id") approvalId: String,
        @Path("decision") decision: String,
        @Body body: DecisionDto,
    ): WorkflowApprovalDto

    @GET("workflow-schedules")
    suspend fun schedules(): WorkflowScheduleListDto
}

/** Run controls the backend accepts; anything else is refused before a request is made. */
val RunActions = setOf("pause", "resume", "cancel")

/** Starts a run with no inputs, so callers outside this module need no JSON types. */
suspend fun WorkflowApi.executeWithoutInputs(workflowId: String): ExecuteResultDto =
    execute(workflowId, ExecuteRequestDto())

suspend fun WorkflowApi.controlRun(runId: String, action: String, actor: String): WorkflowRunDto {
    require(action in RunActions) { "unknown run action $action" }
    return control(runId, action, RunControlDto(actor))
}

suspend fun WorkflowApi.decideApproval(
    approval: WorkflowApprovalDto,
    approve: Boolean,
    approver: String,
): WorkflowApprovalDto = decide(
    approval.id,
    if (approve) "approve" else "reject",
    DecisionDto(approver = approver, actionHash = approval.actionHash),
)

/** Short text for a run's outputs, so callers see no JSON types. */
fun outputsText(run: WorkflowRunDto, maxChars: Int = 200): String = when (val o = run.outputs) {
    is JsonNull -> ""
    is JsonPrimitive -> o.content
    else -> o.toString()
}.take(maxChars)

/**
 * The backend's error code and message for a failed HTTP call, or null when the
 * failure was not an HTTP error response (for example, the network was down).
 */
fun workflowErrorMessage(error: Throwable): String? {
    if (error !is HttpException) return null
    val raw = runCatching { error.response()?.errorBody()?.string() }.getOrNull().orEmpty()
    val parsed = runCatching {
        val obj = discoveryJson.parseToJsonElement(raw).jsonObject["error"]?.jsonObject
        val code = (obj?.get("code") as? JsonPrimitive)?.content.orEmpty()
        val message = (obj?.get("message") as? JsonPrimitive)?.content.orEmpty()
        if (code.isEmpty()) null else "$code: $message"
    }.getOrNull()
    return parsed ?: "HTTP ${error.code()}"
}

class RetrofitWorkflowApiFactory {
    fun create(baseUrl: String): WorkflowApi {
        val client = secureClientBuilder()
            .callTimeout(Duration.ofSeconds(20))
            .build()
        val normalized = if (baseUrl.endsWith("/")) baseUrl else "$baseUrl/"
        validateBaseUrl(normalized)
        val retrofit = Retrofit.Builder()
            .baseUrl(normalized)
            .client(client)
            .addConverterFactory(discoveryJson.asConverterFactory("application/json".toMediaType()))
            .build()
        return retrofit.create(WorkflowApi::class.java)
    }
}

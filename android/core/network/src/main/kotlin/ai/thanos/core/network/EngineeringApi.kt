package ai.thanos.core.network

import java.time.Duration
import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.Json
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
data class SandboxStatusDto(
    val runtime: String = "",
    val available: Boolean = false,
    val reason: String? = null,
    val network: String = "",
)

@Serializable
data class EngineeringHealthDto(
    @SerialName("roots_configured") val rootsConfigured: Boolean = false,
    val projects: Int = 0,
    val sandbox: SandboxStatusDto = SandboxStatusDto(),
    @SerialName("model_caller") val modelCaller: String = "",
    val memory: String = "",
    val authenticated: Boolean = false,
)

@Serializable
data class EngineeringProjectDto(
    @SerialName("project_id") val projectId: String = "",
    val name: String = "",
    val root: String = "",
    val head: String? = null,
    val branch: String? = null,
    val dirty: Boolean = false,
    val uncommitted: Int = 0,
    val error: String? = null,
)

@Serializable
data class EngineeringProjectListDto(
    val projects: List<EngineeringProjectDto> = emptyList(),
)

@Serializable
data class StageDto(
    val kind: String = "",
    @SerialName("agent_id") val agentId: String? = null,
    val status: String = "",
)

@Serializable
data class EvidenceDto(
    val command: List<String> = emptyList(),
    val status: String = "",
    val scope: String = "",
    @SerialName("output_summary") val outputSummary: String = "",
    val reason: String? = null,
)

@Serializable
data class FindingDto(
    val severity: String = "",
    val path: String = "",
    val line: Int? = null,
    val message: String = "",
    val accepted: Boolean = false,
)

@Serializable
data class ReviewDto(
    val findings: List<FindingDto> = emptyList(),
    val blocking: Int = 0,
)

@Serializable
data class CheckpointDto(
    val commit: String = "",
    val verified: Boolean = false,
)

@Serializable
data class EngineeringRunDto(
    @SerialName("run_id") val runId: String = "",
    @SerialName("project_id") val projectId: String = "",
    val request: String = "",
    val status: String = "",
    @SerialName("status_reason") val statusReason: String? = null,
    @SerialName("workspace_id") val workspaceId: String? = null,
    val stages: List<StageDto> = emptyList(),
    val evidence: List<EvidenceDto> = emptyList(),
    val review: ReviewDto? = null,
    val checkpoint: CheckpointDto? = null,
    val diff: String = "",
)

@Serializable
data class EngineeringRunListDto(
    val runs: List<EngineeringRunDto> = emptyList(),
)

@Serializable
data class EngineeringApprovalDto(
    @SerialName("approval_id") val approvalId: String = "",
    @SerialName("run_id") val runId: String = "",
    val kind: String = "",
    val status: String = "",
)

@Serializable
data class EngineeringApprovalListDto(
    val approvals: List<EngineeringApprovalDto> = emptyList(),
)

@Serializable
data class EngineeringRunRequestDto(
    @SerialName("project_id") val projectId: String,
    val request: String,
)

@Serializable
data class EngineeringDecisionDto(
    val decision: String,
    val approver: String = "android-operator",
)

@Serializable
data class DebugRequestDto(
    @SerialName("project_id") val projectId: String? = null,
    val output: String,
)

@Serializable
data class FailureDto(
    val kind: String = "",
    @SerialName("error_type") val errorType: String? = null,
    val message: String = "",
)

@Serializable
data class HypothesisDto(
    val statement: String = "",
    val status: String = "",
    val score: Double = 0.0,
    val verification: String = "",
)

@Serializable
data class DebugResultDto(
    val failure: FailureDto = FailureDto(),
    val hypotheses: List<HypothesisDto> = emptyList(),
)

@Serializable
data class GitCommitDto(
    val commit: String = "",
    val subject: String = "",
)

@Serializable
data class GitViewDto(
    val head: String? = null,
    val branch: String? = null,
    val log: List<GitCommitDto> = emptyList(),
    val writes: String = "",
)

@Serializable
data class WorkspaceDto(
    @SerialName("workspace_id") val workspaceId: String = "",
    @SerialName("project_id") val projectId: String = "",
    val branch: String = "",
    val status: String = "",
    @SerialName("source_dirty") val sourceDirty: Boolean = false,
)

@Serializable
data class WorkspaceListDto(
    val workspaces: List<WorkspaceDto> = emptyList(),
)

interface EngineeringApi {
    @GET("engineering/health")
    suspend fun health(): EngineeringHealthDto

    @GET("engineering/projects")
    suspend fun projects(): EngineeringProjectListDto

    @GET("engineering/runs")
    suspend fun runs(): EngineeringRunListDto

    @GET("engineering/runs/{runId}")
    suspend fun run(@Path("runId") runId: String): EngineeringRunDto

    @POST("engineering/runs")
    suspend fun start(@Body body: EngineeringRunRequestDto): EngineeringRunDto

    @GET("engineering/approvals")
    suspend fun approvals(@Query("pending") pending: Boolean = true): EngineeringApprovalListDto

    @POST("engineering/approvals/{approvalId}")
    suspend fun decide(
        @Path("approvalId") approvalId: String,
        @Body body: EngineeringDecisionDto,
    ): EngineeringApprovalDto

    @POST("engineering/debug/analyze")
    suspend fun debug(@Body body: DebugRequestDto): DebugResultDto

    @GET("engineering/projects/{projectId}/git")
    suspend fun git(@Path("projectId") projectId: String): GitViewDto

    @GET("engineering/workspaces")
    suspend fun workspaces(): WorkspaceListDto
}

internal val engineeringJson = Json { ignoreUnknownKeys = true }

class RetrofitEngineeringApiFactory {
    fun create(baseUrl: String): EngineeringApi {
        val client = OkHttpClient.Builder()
            .callTimeout(Duration.ofSeconds(30))
            .build()
        val normalized = if (baseUrl.endsWith("/")) baseUrl else "$baseUrl/"
        validateBaseUrl(normalized)
        val retrofit = Retrofit.Builder()
            .baseUrl(normalized)
            .client(client)
            .addConverterFactory(engineeringJson.asConverterFactory("application/json".toMediaType()))
            .build()
        return retrofit.create(EngineeringApi::class.java)
    }
}

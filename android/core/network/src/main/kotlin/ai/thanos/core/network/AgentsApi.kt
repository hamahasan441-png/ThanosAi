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

@Serializable
data class AgentDto(
    val id: String,
    val name: String,
    val health: String,
    val role: String = "",
)

@Serializable
data class AgentCatalogDto(
    val agents: List<AgentDto> = emptyList(),
    val count: Int = 0,
    val langgraph: String = "",
)

@Serializable
data class AgentTaskDto(
    @SerialName("agent_id") val agentId: String = "",
    val status: String = "",
    val error: String? = null,
)

@Serializable
data class AgentRunDto(
    @SerialName("run_id") val runId: String = "",
    val status: String = "",
    val consensus: String = "",
    val tasks: List<AgentTaskDto> = emptyList(),
)

@Serializable
data class RunListDto(
    val runs: List<AgentRunDto> = emptyList(),
)

@Serializable
data class ApprovalDto(
    @SerialName("approval_id") val approvalId: String = "",
    val status: String = "",
    @SerialName("tool_id") val toolId: String = "",
    @SerialName("approver_authenticated") val approverAuthenticated: Boolean = false,
)

@Serializable
data class ApprovalListDto(
    val approvals: List<ApprovalDto> = emptyList(),
)

@Serializable
data class AgentHealthDto(
    val orchestrator: String = "",
    val langgraph: String = "",
    val mt5: String = "",
    @SerialName("live_trading") val liveTrading: Boolean = false,
)

@Serializable
data class RunRequestDto(
    val objective: String,
)

interface AgentsApi {
    @GET("agents")
    suspend fun catalog(): AgentCatalogDto

    @GET("agents/runs")
    suspend fun runs(): RunListDto

    @GET("agents/approvals")
    suspend fun approvals(): ApprovalListDto

    @GET("agents/health")
    suspend fun health(): AgentHealthDto

    @POST("agents/runs")
    suspend fun start(@Body body: RunRequestDto): AgentRunDto
}

class RetrofitAgentsApiFactory(
    private val client: OkHttpClient = OkHttpClient.Builder()
        .callTimeout(Duration.ofSeconds(20))
        .build(),
) {
    fun create(baseUrl: String): AgentsApi {
        val normalized = if (baseUrl.endsWith("/")) baseUrl else "$baseUrl/"
        validateBaseUrl(normalized)
        val json = Json { ignoreUnknownKeys = true }
        val retrofit = Retrofit.Builder()
            .baseUrl(normalized)
            .client(client)
            .addConverterFactory(json.asConverterFactory("application/json".toMediaType()))
            .build()
        return retrofit.create(AgentsApi::class.java)
    }
}

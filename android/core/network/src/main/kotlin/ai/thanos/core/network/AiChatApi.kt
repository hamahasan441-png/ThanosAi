package ai.thanos.core.network

import java.time.Duration
import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.Json
import okhttp3.MediaType.Companion.toMediaType
import retrofit2.Retrofit
import retrofit2.converter.kotlinx.serialization.asConverterFactory
import retrofit2.http.Body
import retrofit2.http.POST

// CP-057: the global command bar's natural-language path. It calls the real
// Phase 03 gateway route (POST /api/v1/ai/chat); with no provider configured
// the backend refuses and the screen shows that refusal, never a fake answer.

@Serializable
data class ChatMessageDto(val role: String, val content: String)

@Serializable
data class ChatRequestDto(
    val messages: List<ChatMessageDto>,
    val strategy: String = "automatic",
)

@Serializable
data class ChatReplyDto(
    val provider: String = "",
    val model: String = "",
    val content: String = "",
    @SerialName("finish_reason") val finishReason: String = "",
)

interface AiChatApi {
    @POST("ai/chat")
    suspend fun chat(@Body body: ChatRequestDto): ChatReplyDto
}

class RetrofitAiChatApiFactory {
    fun create(baseUrl: String, callTimeoutSeconds: Long = 90): AiChatApi {
        require(callTimeoutSeconds in 1..600) { "call timeout must be 1..600 seconds" }
        val client = secureClientBuilder()
            .callTimeout(Duration.ofSeconds(callTimeoutSeconds))
            .build()
        val normalized = if (baseUrl.endsWith("/")) baseUrl else "$baseUrl/"
        validateBaseUrl(normalized)
        val json = Json { ignoreUnknownKeys = true }
        return Retrofit.Builder()
            .baseUrl(normalized)
            .client(client)
            .addConverterFactory(json.asConverterFactory("application/json".toMediaType()))
            .build()
            .create(AiChatApi::class.java)
    }
}

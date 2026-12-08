package ai.thanos.core.network

import java.time.Duration
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.Json
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import retrofit2.Retrofit
import retrofit2.converter.kotlinx.serialization.asConverterFactory
import retrofit2.http.GET
import retrofit2.http.Query

@Serializable
data class MemoryHealthDto(
    val store: String = "",
    val qdrant: String = "",
    val graphiti: String = "",
    val embeddings: String = "",
    val authenticated: Boolean = false,
)

@Serializable
data class MemoryItemDto(
    val id: String = "",
    val kind: String = "",
    val summary: String = "",
    val verification: String = "",
    val trust: String = "",
)

@Serializable
data class MemoryListDto(
    val memories: List<MemoryItemDto> = emptyList(),
    val total: Int = 0,
)

interface MemoryApi {
    @GET("memory/health")
    suspend fun health(): MemoryHealthDto

    @GET("memory")
    suspend fun list(@Query("owner_id") ownerId: String): MemoryListDto
}

class RetrofitMemoryApiFactory(
    private val client: OkHttpClient = OkHttpClient.Builder()
        .callTimeout(Duration.ofSeconds(20))
        .build(),
) {
    fun create(baseUrl: String): MemoryApi {
        val normalized = if (baseUrl.endsWith("/")) baseUrl else "$baseUrl/"
        validateBaseUrl(normalized)
        val json = Json { ignoreUnknownKeys = true }
        val retrofit = Retrofit.Builder()
            .baseUrl(normalized)
            .client(client)
            .addConverterFactory(json.asConverterFactory("application/json".toMediaType()))
            .build()
        return retrofit.create(MemoryApi::class.java)
    }
}

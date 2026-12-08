package ai.thanos.core.network

import java.time.Duration
import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.Json
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import retrofit2.Retrofit
import retrofit2.converter.kotlinx.serialization.asConverterFactory
import retrofit2.http.GET

@Serializable
data class WebHealthDto(
    val search: String = "",
    val browser: String = "",
    val playwright: String = "",
    val crawl4ai: String = "",
    @SerialName("live_search_tested") val liveSearchTested: Boolean = false,
)

interface ResearchApi {
    @GET("web/health")
    suspend fun health(): WebHealthDto
}

internal val researchJson = Json { ignoreUnknownKeys = true }

class RetrofitResearchApiFactory {
    fun create(baseUrl: String): ResearchApi {
        val client = OkHttpClient.Builder()
            .callTimeout(Duration.ofSeconds(20))
            .build()
        val normalized = if (baseUrl.endsWith("/")) baseUrl else "$baseUrl/"
        validateBaseUrl(normalized)
        val retrofit = Retrofit.Builder()
            .baseUrl(normalized)
            .client(client)
            .addConverterFactory(researchJson.asConverterFactory("application/json".toMediaType()))
            .build()
        return retrofit.create(ResearchApi::class.java)
    }
}

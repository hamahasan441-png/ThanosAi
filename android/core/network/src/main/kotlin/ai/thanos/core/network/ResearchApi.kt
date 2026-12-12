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
data class SearchProviderStatusDto(
    val provider: String = "",
    @SerialName("cooldown_s") val cooldownS: Int = 0,
)

@Serializable
data class WebHealthDto(
    val search: String = "",
    @SerialName("search_providers") val searchProviders: List<SearchProviderStatusDto> = emptyList(),
    @SerialName("searches_per_hour") val searchesPerHour: Int = 0,
    val browser: String = "",
    val playwright: String = "",
    val crawl4ai: String = "",
    @SerialName("live_search_tested") val liveSearchTested: Boolean = false,
)

/** "duckduckgo (cooling down 45s), wikipedia" or "not_configured". */
fun WebHealthDto.searchLine(): String {
    if (searchProviders.isEmpty()) return search.ifBlank { "not_configured" }
    val names = searchProviders.joinToString(", ") {
        if (it.cooldownS > 0) "${it.provider} (cooling down ${it.cooldownS}s)" else it.provider
    }
    return if (searchesPerHour > 0) "$names; $searchesPerHour searches an hour" else names
}

interface ResearchApi {
    @GET("web/health")
    suspend fun health(): WebHealthDto
}

internal val researchJson = Json { ignoreUnknownKeys = true }

class RetrofitResearchApiFactory {
    fun create(baseUrl: String): ResearchApi {
        val client = secureClientBuilder()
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

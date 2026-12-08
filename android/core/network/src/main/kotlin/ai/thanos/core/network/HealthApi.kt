package ai.thanos.core.network

import java.net.URI
import java.time.Duration
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.Json
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import retrofit2.Retrofit
import retrofit2.converter.kotlinx.serialization.asConverterFactory
import retrofit2.http.GET

@Serializable
data class HealthDto(
    val status: String,
    val service: String,
    val version: String,
)

interface HealthApi {
    @GET("health")
    suspend fun health(): HealthDto
}

internal fun validateBaseUrl(baseUrl: String) {
    val uri = URI(baseUrl)
    if (uri.userInfo != null) {
        throw IllegalArgumentException("Base URL must not contain credentials")
    }
    val host = uri.host ?: throw IllegalArgumentException("Base URL host is required")
    val local = host == "localhost" || host == "127.0.0.1" || host == "10.0.2.2"
    if (uri.scheme == "https" || (uri.scheme == "http" && local)) {
        return
    }
    throw IllegalArgumentException("Refusing non-local HTTP base URL")
}

class RetrofitHealthApiFactory(
    private val client: OkHttpClient = OkHttpClient.Builder()
        .callTimeout(Duration.ofSeconds(10))
        .build(),
) {
    fun create(baseUrl: String): HealthApi {
        val normalized = if (baseUrl.endsWith("/")) baseUrl else "$baseUrl/"
        validateBaseUrl(normalized)
        val json = Json { ignoreUnknownKeys = true }
        val retrofit = Retrofit.Builder()
            .baseUrl(normalized)
            .client(client)
            .addConverterFactory(json.asConverterFactory("application/json".toMediaType()))
            .build()
        return retrofit.create(HealthApi::class.java)
    }
}

package ai.thanos.core.network

import kotlinx.serialization.Serializable
import retrofit2.http.GET

@Serializable
data class ModelListDto(
    val models: List<ModelDto> = emptyList(),
)

@Serializable
data class ModelDto(
    val model_id: String,
    val provider: String,
    val capability_source: String,
    val supports_streaming: Boolean = false,
)

@Serializable
data class ProviderListDto(
    val providers: List<ProviderDto> = emptyList(),
)

@Serializable
data class ProviderDto(
    val id: String,
    val configured: Boolean,
    val live_tested: Boolean = false,
)

interface AiCatalogApi {
    @GET("ai/models")
    suspend fun models(): ModelListDto

    @GET("ai/providers")
    suspend fun providers(): ProviderListDto
}

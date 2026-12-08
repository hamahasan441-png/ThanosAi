package ai.thanos.core.network

import java.time.Duration
import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import retrofit2.Retrofit
import retrofit2.converter.kotlinx.serialization.asConverterFactory
import retrofit2.http.Body
import retrofit2.http.GET
import retrofit2.http.POST
import retrofit2.http.Path

@Serializable
data class DiscoveryStatusDto(
    val status: String = "",
    @SerialName("data_mode") val dataMode: String = "",
    @SerialName("live_trading") val liveTrading: Boolean = false,
    val agents: Int = 0,
    val steps: Int = 0,
    val datasets: Int = 0,
)

@Serializable
data class DatasetSummaryDto(
    @SerialName("dataset_id") val datasetId: String = "",
    val version: String = "",
    val instrument: String = "",
    val timeframe: String = "",
    val rows: Int = 0,
    val series: String = "",
    val accepted: Boolean = false,
    val score: Double = 0.0,
)

@Serializable
data class DatasetListDto(val datasets: List<DatasetSummaryDto> = emptyList())

@Serializable
data class SyntheticDatasetRequestDto(
    @SerialName("dataset_id") val datasetId: String,
    val bars: Int = 2000,
    val seed: Int = 0,
    val timeframe: String = "H1",
)

@Serializable
data class DatasetCreatedDto(
    @SerialName("dataset_id") val datasetId: String = "",
    val version: String = "",
    val accepted: Boolean = false,
)

@Serializable
data class CandleDto(
    val i: Int = 0,
    val t: Long = 0,
    val o: Double = 0.0,
    val h: Double = 0.0,
    val l: Double = 0.0,
    val c: Double = 0.0,
)

@Serializable
data class TradeMarkerDto(
    @SerialName("trade_id") val tradeId: String = "",
    val direction: String = "",
    @SerialName("signal_index") val signalIndex: Int = 0,
    @SerialName("entry_index") val entryIndex: Int = 0,
    @SerialName("entry_price") val entryPrice: Double = 0.0,
    @SerialName("exit_index") val exitIndex: Int = 0,
    @SerialName("exit_price") val exitPrice: Double = 0.0,
    @SerialName("exit_reason") val exitReason: String = "",
    val stop: Double = 0.0,
    val target: Double = 0.0,
    val size: Double = 0.0,
    val pnl: Double = 0.0,
    @SerialName("r_multiple") val rMultiple: Double = 0.0,
)

@Serializable
data class EquityPointDto(val i: Int = 0, val equity: Double = 0.0)

@Serializable
data class DrawdownPointDto(val i: Int = 0, val drawdown: Double = 0.0)

@Serializable
data class ChartPayloadDto(
    val instrument: String = "",
    val timeframe: String = "",
    val series: String = "",
    val dataset: String = "",
    @SerialName("result_hash") val resultHash: String = "",
    val candles: List<CandleDto> = emptyList(),
    val trades: List<TradeMarkerDto> = emptyList(),
    val equity: List<EquityPointDto> = emptyList(),
    val drawdown: List<DrawdownPointDto> = emptyList(),
    // Values can be null when the backend reports a non-finite number.
    val metrics: Map<String, Double?> = emptyMap(),
)

@Serializable
data class StrategyRefDto(
    @SerialName("version_id") val versionId: String = "",
    @SerialName("strategy_id") val strategyId: String = "",
    val status: String = "",
)

@Serializable
data class BacktestRequestDto(
    @SerialName("dataset_id") val datasetId: String,
    val version: String,
    val spec: JsonObject,
    @SerialName("max_candles") val maxCandles: Int = 1500,
)

@Serializable
data class BacktestResponseDto(
    val strategy: StrategyRefDto = StrategyRefDto(),
    val chart: ChartPayloadDto = ChartPayloadDto(),
    @SerialName("chart_matches_records") val chartMatchesRecords: Boolean = false,
    @SerialName("chart_problems") val chartProblems: List<String> = emptyList(),
)

@Serializable
data class CycleRequestDto(
    @SerialName("dataset_id") val datasetId: String,
    val version: String,
    val seed: Int = 0,
)

@Serializable
data class CycleStartedDto(
    @SerialName("cycle_id") val cycleId: String = "",
    val status: String = "",
)

@Serializable
data class CycleDto(
    @SerialName("cycle_id") val cycleId: String = "",
    val status: String = "",
    val step: Int = 0,
    val state: JsonObject = JsonObject(emptyMap()),
)

@Serializable
data class PromoteRequestDto(val target: String, val approver: String = "android-operator")

@Serializable
data class PromoteResponseDto(
    @SerialName("version_id") val versionId: String = "",
    val status: String = "",
)

interface DiscoveryApi {
    @GET("api/v1/discovery/status")
    suspend fun status(): DiscoveryStatusDto

    @GET("api/v1/discovery/datasets")
    suspend fun datasets(): DatasetListDto

    @POST("api/v1/discovery/datasets/synthetic")
    suspend fun synthetic(@Body body: SyntheticDatasetRequestDto): DatasetCreatedDto

    @POST("api/v1/discovery/backtests")
    suspend fun backtest(@Body body: BacktestRequestDto): BacktestResponseDto

    @POST("api/v1/discovery/cycles")
    suspend fun startCycle(@Body body: CycleRequestDto): CycleStartedDto

    @GET("api/v1/discovery/cycles/{cycleId}")
    suspend fun cycle(@Path("cycleId") cycleId: String): CycleDto

    @POST("api/v1/discovery/strategies/{versionId}/promote")
    suspend fun promote(
        @Path("versionId") versionId: String,
        @Body body: PromoteRequestDto,
    ): PromoteResponseDto
}

internal val discoveryJson = Json { ignoreUnknownKeys = true }

fun parseSpec(text: String): JsonObject =
    discoveryJson.parseToJsonElement(text) as? JsonObject
        ?: throw IllegalArgumentException("strategy spec must be a JSON object")

/** A cycle reduced to plain strings so callers need no JSON types. */
data class CycleView(val cycleId: String, val status: String, val step: Int, val lines: List<String>) {
    val finished: Boolean get() = status !in setOf("queued", "running")
}

fun cycleView(cycle: CycleDto): CycleView {
    val lines = mutableListOf("${cycle.cycleId}: ${cycle.status}, step ${cycle.step}/16")
    val summary = (cycle.state["results"] as? JsonObject)?.get("16") as? JsonObject
    summary?.forEach { (key, value) ->
        when (value) {
            is JsonPrimitive -> lines += "$key: ${value.content}"
            is JsonArray -> lines += "$key: ${value.size}"
            else -> Unit
        }
    }
    return CycleView(cycle.cycleId, cycle.status, cycle.step, lines)
}

/** Calls that take raw spec text, so the app module never touches JSON types. */
suspend fun DiscoveryApi.backtestSpec(datasetId: String, version: String, specText: String): BacktestResponseDto =
    backtest(BacktestRequestDto(datasetId, version, parseSpec(specText)))

suspend fun DiscoveryApi.cycleStatus(cycleId: String): CycleView = cycleView(cycle(cycleId))

class RetrofitDiscoveryApiFactory {
    fun create(baseUrl: String): DiscoveryApi {
        // Backtests and adversarial runs are CPU work on the server; allow a minute.
        val client = OkHttpClient.Builder()
            .callTimeout(Duration.ofSeconds(60))
            .build()
        val normalized = if (baseUrl.endsWith("/")) baseUrl else "$baseUrl/"
        validateBaseUrl(normalized)
        val retrofit = Retrofit.Builder()
            .baseUrl(normalized)
            .client(client)
            .addConverterFactory(discoveryJson.asConverterFactory("application/json".toMediaType()))
            .build()
        return retrofit.create(DiscoveryApi::class.java)
    }
}

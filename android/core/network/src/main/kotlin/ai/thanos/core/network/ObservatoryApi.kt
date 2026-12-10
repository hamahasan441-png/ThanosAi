package ai.thanos.core.network

import java.io.IOException
import java.time.Duration
import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.jsonObject
import okhttp3.HttpUrl.Companion.toHttpUrl
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okio.BufferedSource
import retrofit2.Retrofit
import retrofit2.converter.kotlinx.serialization.asConverterFactory
import retrofit2.http.GET
import retrofit2.http.Query

// ------------------------------------------------------------------ DTOs
/** One thing the backend did: a workflow event or transition, or a knowledge record (no payload). */
@Serializable
data class ObservationDto(
    val id: String,
    val source: String,
    val lane: String,
    val at: Double,
    val title: String,
    val status: String? = null,
    val ref: JsonObject = JsonObject(emptyMap()),
    val detail: JsonElement? = null,
    @SerialName("detail_withheld") val detailWithheld: Boolean = false,
    val cursor: String,
)

@Serializable
data class ObservatoryFeedDto(
    val items: List<ObservationDto> = emptyList(),
    val cursor: String,
    @SerialName("server_time") val serverTime: Double,
    @SerialName("settle_s") val settleS: Double = 0.0,
    val sources: Map<String, String> = emptyMap(),
    val more: Boolean = false,
)

@Serializable
data class LiveWorkerDto(
    val id: String,
    val hostname: String = "",
    val status: String,
    @SerialName("queue_mode") val queueMode: String = "",
    val concurrency: Int = 0,
    @SerialName("heartbeat_age_s") val heartbeatAgeS: Double,
    val alive: Boolean,
)

@Serializable
data class LiveRunDto(
    @SerialName("execution_id") val executionId: String,
    @SerialName("workflow_id") val workflowId: String,
    val status: String,
    @SerialName("started_at") val startedAt: Double? = null,
    @SerialName("updated_at") val updatedAt: Double,
    @SerialName("age_s") val ageS: Double,
)

@Serializable
data class KnowledgeActivityDto(
    @SerialName("records_last_hour") val recordsLastHour: Int,
    @SerialName("by_lane_last_hour") val byLaneLastHour: Map<String, Int> = emptyMap(),
    @SerialName("latest_record_age_s") val latestRecordAgeS: Double? = null,
)

@Serializable
data class ObservatorySnapshotDto(
    @SerialName("server_time") val serverTime: Double,
    val sources: Map<String, String> = emptyMap(),
    @SerialName("live_trading") val liveTrading: String = "disabled",
    val workers: List<LiveWorkerDto> = emptyList(),
    @SerialName("alive_workers") val aliveWorkers: Int = 0,
    @SerialName("executions_by_status") val executionsByStatus: Map<String, Int> = emptyMap(),
    @SerialName("active_runs") val activeRuns: List<LiveRunDto> = emptyList(),
    val knowledge: KnowledgeActivityDto? = null,
    @SerialName("streams_open") val streamsOpen: Int? = null,
)

@Serializable
data class StreamHelloDto(
    @SerialName("server_time") val serverTime: Double,
    val cursor: String,
    val sources: Map<String, String> = emptyMap(),
    @SerialName("settle_s") val settleS: Double = 0.0,
    val lanes: List<String> = emptyList(),
    @SerialName("max_seconds") val maxSeconds: Int = 0,
)

@Serializable
data class StreamHeartbeatDto(@SerialName("server_time") val serverTime: Double, val cursor: String)

@Serializable
data class StreamEndDto(val reason: String, val cursor: String, @SerialName("server_time") val serverTime: Double)

@Serializable
data class StreamErrorDto(val code: String, val message: String = "")

// ------------------------------------------------------------------ REST
interface ObservatoryApi {
    /** M17: the state now: workers with heartbeat age, active runs, knowledge activity. */
    @GET("observatory/snapshot")
    suspend fun snapshot(): ObservatorySnapshotDto

    /** M17: items after a cursor (none: the newest [backfill] and a head cursor). */
    @GET("observatory/feed")
    suspend fun feed(
        @Query("cursor") cursor: String? = null,
        @Query("limit") limit: Int = 100,
        @Query("backfill") backfill: Int = 50,
        @Query("lanes") lanes: String? = null,
    ): ObservatoryFeedDto
}

class RetrofitObservatoryApiFactory {
    fun create(baseUrl: String): ObservatoryApi {
        val client = secureClientBuilder().callTimeout(Duration.ofSeconds(30)).build()
        val normalized = if (baseUrl.endsWith("/")) baseUrl else "$baseUrl/"
        validateBaseUrl(normalized)
        return Retrofit.Builder()
            .baseUrl(normalized)
            .client(client)
            .addConverterFactory(infinityJson.asConverterFactory("application/json".toMediaType()))
            .build()
            .create(ObservatoryApi::class.java)
    }
}

// ------------------------------------------------------------------ Server-Sent Events
/** One raw SSE frame: the event name, the id that resumes after it, and its data. */
data class SseFrame(val event: String, val id: String?, val data: String)

/**
 * Incremental SSE parser (the subset the backend sends): `event:`, `id:`,
 * `data:` (several lines are joined with a newline), `retry:` and comments
 * are accepted; a blank line ends a frame. Pure, so it is unit-tested.
 */
class SseParser {
    private var event: String? = null
    private var id: String? = null
    private val data = StringBuilder()
    private var hasData = false

    /** Feed one line without its line break; returns a frame when one ends. */
    fun line(raw: String): SseFrame? {
        val line = raw.removeSuffix("\r")
        if (line.isEmpty()) {
            val out = if (hasData || event != null) SseFrame(event ?: "message", id, data.toString()) else null
            event = null; id = null; data.setLength(0); hasData = false
            return out
        }
        if (line.startsWith(":")) return null
        val colon = line.indexOf(':')
        val field = if (colon < 0) line else line.substring(0, colon)
        var value = if (colon < 0) "" else line.substring(colon + 1)
        if (value.startsWith(" ")) value = value.substring(1)
        when (field) {
            "event" -> event = value
            "id" -> id = value
            "data" -> {
                if (hasData) data.append('\n')
                data.append(value)
                hasData = true
            }
        }
        return null
    }
}

/** What the stream said, decoded. Unknown event names are kept, not guessed at. */
sealed interface StreamEvent {
    data class Hello(val value: StreamHelloDto) : StreamEvent
    data class Observation(val value: ObservationDto) : StreamEvent
    data class Snapshot(val value: ObservatorySnapshotDto) : StreamEvent
    data class Heartbeat(val value: StreamHeartbeatDto) : StreamEvent
    data class End(val value: StreamEndDto) : StreamEvent
    data class Error(val value: StreamErrorDto) : StreamEvent
    data class Unknown(val name: String) : StreamEvent
}

fun decodeStreamEvent(frame: SseFrame): StreamEvent = when (frame.event) {
    "hello" -> StreamEvent.Hello(infinityJson.decodeFromString(StreamHelloDto.serializer(), frame.data))
    "observation" -> StreamEvent.Observation(infinityJson.decodeFromString(ObservationDto.serializer(), frame.data))
    "snapshot" -> StreamEvent.Snapshot(infinityJson.decodeFromString(ObservatorySnapshotDto.serializer(), frame.data))
    "heartbeat" -> StreamEvent.Heartbeat(infinityJson.decodeFromString(StreamHeartbeatDto.serializer(), frame.data))
    "end" -> StreamEvent.End(infinityJson.decodeFromString(StreamEndDto.serializer(), frame.data))
    "error" -> StreamEvent.Error(infinityJson.decodeFromString(StreamErrorDto.serializer(), frame.data))
    else -> StreamEvent.Unknown(frame.event)
}

/** The stream answered with an HTTP error before any frame; code and message are the backend's. */
class StreamRefused(val failure: ApiFailure) : IOException("${failure.httpStatus} ${failure.code}")

/** Reads every frame of [source] until it ends, handing each decoded event to [onEvent]. */
fun readStream(source: BufferedSource, onEvent: (StreamEvent) -> Unit) {
    val parser = SseParser()
    while (true) {
        val line = source.readUtf8Line() ?: break
        parser.line(line)?.let { onEvent(decodeStreamEvent(it)) }
    }
    parser.line("")?.let { onEvent(decodeStreamEvent(it)) }
}

/**
 * The live stream over the shared secure client (token, no cookies). One
 * call reads until the backend ends the stream, the connection drops or the
 * caller cancels through the returned handle. A read timeout three times the
 * backend's heartbeat interval turns a silent connection into an error
 * instead of a stream that looks alive and is not.
 */
class ObservatoryStreamClient(baseUrl: String, client: OkHttpClient? = null) {
    private val base = (if (baseUrl.endsWith("/")) baseUrl else "$baseUrl/").also(::validateBaseUrl)
    private val http = client ?: secureClientBuilder()
        .readTimeout(Duration.ofSeconds(45))
        .callTimeout(Duration.ZERO)
        .build()

    fun interface Cancel { fun cancel() }

    /** Blocking: returns when the stream ends; throws [StreamRefused] or [IOException]. */
    fun open(cursor: String?, lanes: String?, backfill: Int, onOpen: (Cancel) -> Unit, onEvent: (StreamEvent) -> Unit) {
        val url = (base + "observatory/stream").toHttpUrl().newBuilder()
            .addQueryParameter("backfill", backfill.toString())
            .apply { if (!lanes.isNullOrBlank()) addQueryParameter("lanes", lanes) }
            .build()
        val request = Request.Builder().url(url).get()
            .header("Accept", "text/event-stream")
            .apply { if (!cursor.isNullOrBlank()) header("Last-Event-ID", cursor) }
            .build()
        val call = http.newCall(request)
        onOpen { call.cancel() }
        call.execute().use { response ->
            if (!response.isSuccessful) {
                val raw = runCatching { response.body?.string() }.getOrNull().orEmpty()
                val err = runCatching { infinityJson.parseToJsonElement(raw).jsonObject["error"]?.jsonObject }.getOrNull()
                val code = (err?.get("code") as? JsonPrimitive)?.content.orEmpty()
                val message = (err?.get("message") as? JsonPrimitive)?.content.orEmpty()
                throw StreamRefused(ApiFailure(response.code, code.ifEmpty { "http_${response.code}" }, message.ifEmpty { raw.take(300) }))
            }
            val body = response.body ?: throw IOException("the stream had no body")
            readStream(body.source(), onEvent)
        }
    }
}

/** The stream client over the shared secure client; callers need no OkHttp types on their classpath. */
fun observatoryStreamClient(baseUrl: String): ObservatoryStreamClient = ObservatoryStreamClient(baseUrl)

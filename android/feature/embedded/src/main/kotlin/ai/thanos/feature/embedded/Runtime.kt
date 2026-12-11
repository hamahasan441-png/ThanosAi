package ai.thanos.feature.embedded

import kotlinx.serialization.Serializable
import kotlinx.serialization.json.Json

/**
 * The Python side, as `app.embedded.Bridge` defines it: plain arguments in,
 * JSON text out, no exceptions. :embedded implements it with Chaquopy; tests
 * use a fake. Provider keys go in as JSON and never come back out.
 */
interface PythonBridge {
    fun start(home: String, port: Int, providerKeysJson: String): String
    fun stop(): String
    fun status(): String
    fun hasOwner(home: String): String
    fun createOwner(home: String, username: String, password: String): String
}

@Serializable
data class RuntimeStatus(
    val state: String,
    val host: String = "127.0.0.1",
    val port: Int = 0,
    val error: String = "",
    val threads: List<String> = emptyList(),
    val providers: List<String> = emptyList(),
) {
    val running: Boolean get() = state == "running"
}

@Serializable
data class OwnerReply(
    val ok: Boolean,
    val owner: Boolean? = null,
    val username: String? = null,
    val code: String? = null,
    val message: String? = null,
)

private val json = Json { ignoreUnknownKeys = true }

/** A reply that cannot be read is a failure with that reason, never a success. */
fun decodeStatus(raw: String): RuntimeStatus = runCatching { json.decodeFromString<RuntimeStatus>(raw) }
    .getOrElse { RuntimeStatus(state = "failed", error = "unreadable runtime reply") }

fun decodeOwner(raw: String): OwnerReply = runCatching { json.decodeFromString<OwnerReply>(raw) }
    .getOrElse { OwnerReply(ok = false, code = "error", message = "unreadable runtime reply") }

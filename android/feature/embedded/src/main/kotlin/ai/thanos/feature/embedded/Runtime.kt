package ai.thanos.feature.embedded

import kotlinx.serialization.SerialName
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

    /**
     * WP0: mint the embedded owner's session without a typed password. On first
     * use the backend bootstraps the sole owner. The one-time token is returned
     * in the reply; it is never logged. A failure (e.g. an MFA-protected owner)
     * comes back as `ok: false` with a code.
     */
    fun localSession(home: String): String

    /** Pillar 1: the whole data directory to one passphrase-encrypted file, backend stopped. */
    fun exportData(home: String, dest: String, passphrase: String): String

    /** Pillar 1: replace the data directory with a verified export, backend stopped. */
    fun importData(home: String, src: String, passphrase: String): String
}

/** What the first start of a new process found left by a process Android killed. */
@Serializable
data class Recovered(
    val released: Int = 0,
    val retrying: Int = 0,
    @SerialName("needs_review") val needsReview: Int = 0,
)

@Serializable
data class RuntimeStatus(
    val state: String,
    val host: String = "127.0.0.1",
    val port: Int = 0,
    val error: String = "",
    val threads: List<String> = emptyList(),
    val providers: List<String> = emptyList(),
    val recovered: Recovered? = null,
    val resources: Resources? = null,
) {
    val running: Boolean get() = state == "running"
}

/** Pillar 1: measured by the backend; a value the phone does not expose is null. */
@Serializable
data class Resources(
    @SerialName("memory_bytes") val memoryBytes: Long? = null,
    @SerialName("cpu_seconds") val cpuSeconds: Double? = null,
    val threads: Int? = null,
    @SerialName("data_bytes") val dataBytes: Long? = null,
    @SerialName("disk_free_bytes") val diskFreeBytes: Long? = null,
)

/** One line for the Backend panel; unknown values are left out, never shown as zero. */
fun Resources.summary(): String = listOfNotNull(
    memoryBytes?.let { "memory ${megabytes(it)}" },
    cpuSeconds?.let { "CPU ${"%.1f".format(java.util.Locale.ROOT, it)} s" },
    dataBytes?.let { "data ${megabytes(it)}" },
    diskFreeBytes?.let { "free ${megabytes(it)}" },
).joinToString(" · ")

@Serializable
data class OwnerReply(
    val ok: Boolean,
    val owner: Boolean? = null,
    val username: String? = null,
    val code: String? = null,
    val message: String? = null,
)

@Serializable
data class DataReply(
    val ok: Boolean,
    val files: Int = 0,
    val bytes: Long = 0,
    val code: String? = null,
    val message: String? = null,
    @SerialName("previous_kept_at") val previousKeptAt: String? = null,
)

@Serializable
data class LocalSessionReply(
    val ok: Boolean,
    val token: String? = null,
    val username: String? = null,
    @SerialName("session_id") val sessionId: String? = null,
    @SerialName("expires_at") val expiresAt: Double? = null,
    val code: String? = null,
    val message: String? = null,
) {
    // The bearer token must never reach a log through a generated toString().
    override fun toString(): String =
        "LocalSessionReply(ok=$ok, username=$username, sessionId=$sessionId, " +
            "code=$code, message=$message, hasToken=${token != null})"
}

private val json = Json { ignoreUnknownKeys = true }

/** A reply that cannot be read is a failure with that reason, never a success. */
fun decodeStatus(raw: String): RuntimeStatus = runCatching { json.decodeFromString<RuntimeStatus>(raw) }
    .getOrElse { RuntimeStatus(state = "failed", error = "unreadable runtime reply") }

fun decodeData(raw: String): DataReply = runCatching { json.decodeFromString<DataReply>(raw) }
    .getOrElse { DataReply(ok = false, code = "error", message = "unreadable runtime reply") }

fun decodeOwner(raw: String): OwnerReply = runCatching { json.decodeFromString<OwnerReply>(raw) }
    .getOrElse { OwnerReply(ok = false, code = "error", message = "unreadable runtime reply") }

fun decodeLocalSession(raw: String): LocalSessionReply =
    runCatching { json.decodeFromString<LocalSessionReply>(raw) }
        .getOrElse { LocalSessionReply(ok = false, code = "error", message = "unreadable runtime reply") }

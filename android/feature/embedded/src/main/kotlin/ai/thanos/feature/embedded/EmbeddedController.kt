package ai.thanos.feature.embedded

import kotlinx.coroutines.CoroutineDispatcher
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withContext

enum class OwnerState { Unknown, Missing, Present }

/** The same minimum the Python side enforces, checked here to answer at once. */
const val MIN_PASSPHRASE = 12

fun checkPassphrase(passphrase: CharArray, repeat: CharArray): String? = when {
    passphrase.size < MIN_PASSPHRASE -> "The passphrase needs at least $MIN_PASSPHRASE characters"
    !passphrase.contentEquals(repeat) -> "The passphrases differ"
    else -> null
}

internal fun megabytes(bytes: Long): String = "%.1f MB".format(java.util.Locale.ROOT, bytes / 1_000_000.0)

data class EmbeddedUiState(
    val runtime: RuntimeStatus = RuntimeStatus(state = "stopped"),
    val owner: OwnerState = OwnerState.Unknown,
    val providers: Set<ProviderKey> = emptySet(),
    val busy: Boolean = false,
    val notice: String? = null,
) {
    /** The app may go on to THANOS only when its own backend answers and has an owner to sign in as. */
    val ready: Boolean get() = runtime.running && owner == OwnerState.Present
}

/**
 * Runs THANOS inside the app (Infinity M18). Every bridge call happens on
 * [io], one at a time. The state shows what the Python side reported, not
 * what was hoped for: "running" appears only after the API listens.
 */
class EmbeddedController(
    private val bridge: PythonBridge,
    private val vault: ProviderKeyVault,
    private val home: String,
    private val port: Int,
    private val io: CoroutineDispatcher,
    private val onRunningChanged: (Boolean) -> Unit = {},
) {
    private val lock = Mutex()
    private val _state = MutableStateFlow(EmbeddedUiState(providers = vault.configured()))
    val state: StateFlow<EmbeddedUiState> = _state.asStateFlow()

    suspend fun start() = op { startLocked() }

    private fun startLocked(extra: String? = null) {
        val owner = readOwner()
        val (keys, dropped) = vault.forRuntime()
        val status = decodeStatus(bridge.start(home, port, keys))
        publish(status)
        _state.update {
            it.copy(
                owner = owner,
                providers = vault.configured(),
                notice = listOfNotNull(
                    extra,
                    when {
                        dropped.isNotEmpty() -> "Enter again: ${dropped.joinToString { k -> k.label }} (the stored key could not be opened)"
                        !status.running -> "THANOS did not start: ${status.error.ifBlank { status.state }}"
                        else -> recoveryNotice(status.recovered)
                    },
                ).joinToString(" ").ifBlank { null },
            )
        }
    }

    /**
     * Pillar 1: writes all of THANOS's data on this phone to [dest], encrypted with
     * [passphrase]. A running backend is stopped for the copy and started again.
     * The passphrase array is wiped whatever happens.
     */
    suspend fun exportTo(dest: String, passphrase: CharArray, repeat: CharArray): Boolean {
        try {
            checkPassphrase(passphrase, repeat)?.let { note(it); return false }
            var ok = false
            op {
                val wasRunning = _state.value.runtime.running
                if (wasRunning) publish(decodeStatus(bridge.stop()))
                val reply = decodeData(bridge.exportData(home, dest, String(passphrase)))
                ok = reply.ok
                val text = if (reply.ok) {
                    "Exported ${reply.files} files (${megabytes(reply.bytes)}). Keep the file and the passphrase: " +
                        "without the passphrase nobody can open it, including you."
                } else {
                    "Export failed: ${reply.message ?: reply.code}"
                }
                if (wasRunning) startLocked(text) else note(text)
            }
            return ok
        } finally {
            passphrase.fill('\u0000')
            repeat.fill('\u0000')
        }
    }

    /**
     * Pillar 1: replaces THANOS's data on this phone with a verified export. The
     * replaced data is kept by the Python side, never deleted. The backend is
     * started on the restored data.
     */
    suspend fun importFrom(src: String, passphrase: CharArray): Boolean {
        try {
            if (passphrase.isEmpty()) { note("Enter the export's passphrase"); return false }
            var ok = false
            op {
                if (_state.value.runtime.running) publish(decodeStatus(bridge.stop()))
                val reply = decodeData(bridge.importData(home, src, String(passphrase)))
                ok = reply.ok
                val text = if (reply.ok) {
                    "Imported ${reply.files} files. " +
                        (reply.previousKeptAt?.let { "The data it replaced is kept in the app's storage. " } ?: "") +
                        "Provider keys are not in an export: enter them again."
                } else {
                    "Import failed, nothing was changed: ${reply.message ?: reply.code}"
                }
                startLocked(text)
            }
            return ok
        } finally {
            passphrase.fill('\u0000')
        }
    }

    suspend fun stop() = op {
        publish(decodeStatus(bridge.stop()))
    }

    suspend fun refresh() = op {
        publish(decodeStatus(bridge.status()))
    }

    /**
     * Pillar 1: updates only the measured resources, without the busy state,
     * so the setup screen can poll it. Skipped while another call holds the bridge.
     */
    suspend fun measure() {
        if (!lock.tryLock()) return
        try {
            val now = withContext(io) { decodeStatus(bridge.status()) }
            _state.update { s -> if (s.runtime.running && now.running) s.copy(runtime = s.runtime.copy(resources = now.resources)) else s }
        } finally {
            lock.unlock()
        }
    }

    /** The passwords are wiped from the arrays whatever happens. */
    suspend fun createOwner(username: String, password: CharArray, repeat: CharArray) {
        try {
            val name = username.trim()
            when {
                name.isEmpty() -> return note("Enter a username")
                !password.contentEquals(repeat) -> return note("The passwords differ")
                password.isEmpty() -> return note("Enter a password")
            }
            op {
                val reply = decodeOwner(bridge.createOwner(home, name, String(password)))
                if (reply.ok) {
                    _state.update { it.copy(owner = OwnerState.Present, notice = "Owner ${reply.username} created. Sign in with it.") }
                } else {
                    val owner = if (reply.code == "already_bootstrapped") OwnerState.Present else _state.value.owner
                    _state.update { it.copy(owner = owner, notice = reply.message ?: "The owner was not created") }
                }
            }
        } finally {
            password.fill('\u0000')
            repeat.fill('\u0000')
        }
    }

    /** A changed key takes effect on the next start; a running backend is restarted for it. */
    suspend fun saveKey(key: ProviderKey, value: String) {
        try {
            vault.set(key, value)
        } catch (e: KeyRefused) {
            return note("${key.label}: ${e.message}")
        }
        _state.update { it.copy(providers = vault.configured(), notice = "${key.label} key saved") }
        if (_state.value.runtime.running) start()
    }

    suspend fun clearKey(key: ProviderKey) {
        vault.clear(key)
        _state.update { it.copy(providers = vault.configured(), notice = "${key.label} key removed") }
        if (_state.value.runtime.running) start()
    }

    fun dismissNotice() = _state.update { it.copy(notice = null) }

    /** A message from the app around a bridge call, e.g. a file the system could not write. */
    fun showNotice(text: String) = note(text)

    private fun recoveryNotice(r: Recovered?): String? {
        if (r == null || r.released == 0) return null
        val parts = mutableListOf("Android stopped THANOS while it worked; it has resumed.")
        if (r.retrying > 0) parts += "${r.retrying} step(s) are running again."
        if (r.needsReview > 0) parts += "${r.needsReview} step(s) may already have acted and wait for your review in Workflows."
        return parts.joinToString(" ")
    }

    private fun note(text: String) = _state.update { it.copy(notice = text) }

    private fun readOwner(): OwnerState {
        val reply = decodeOwner(bridge.hasOwner(home))
        return when {
            !reply.ok -> OwnerState.Unknown
            reply.owner == true -> OwnerState.Present
            else -> OwnerState.Missing
        }
    }

    private fun publish(status: RuntimeStatus) {
        val was = _state.value.runtime.running
        _state.update { it.copy(runtime = status) }
        if (was != status.running) onRunningChanged(status.running)
    }

    private suspend fun op(block: () -> Unit) = lock.withLock {
        _state.update { it.copy(busy = true) }
        try {
            withContext(io) { block() }
        } finally {
            _state.update { it.copy(busy = false) }
        }
    }
}

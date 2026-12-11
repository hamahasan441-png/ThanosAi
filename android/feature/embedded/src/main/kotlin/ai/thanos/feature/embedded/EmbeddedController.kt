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

    suspend fun start() = op {
        val owner = readOwner()
        val (keys, dropped) = vault.forRuntime()
        val status = decodeStatus(bridge.start(home, port, keys))
        publish(status)
        _state.update {
            it.copy(
                owner = owner,
                providers = vault.configured(),
                notice = when {
                    dropped.isNotEmpty() -> "Enter again: ${dropped.joinToString { k -> k.label }} (the stored key could not be opened)"
                    !status.running -> "THANOS did not start: ${status.error.ifBlank { status.state }}"
                    else -> null
                },
            )
        }
    }

    suspend fun stop() = op {
        publish(decodeStatus(bridge.stop()))
    }

    suspend fun refresh() = op {
        publish(decodeStatus(bridge.status()))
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

package ai.thanos.app

import ai.thanos.feature.command.CommandHomeState
import ai.thanos.feature.command.rateLimitText
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow

/**
 * CP-057: last real state reported by the Command summary. The shell uses it
 * for the AI core badge, the connection chip, freshness and the alerts list.
 * It never invents a status: before the first response the backend is
 * "starting" and the core is Idle.
 */
data class ShellSnapshot(
    val backend: String = "starting",
    val running: Int = 0,
    val offline: Boolean = false,
    val rateLimited: Boolean = false,
    val message: String = "",
    val updatedAt: Long? = null,
)

object ShellStatus {
    private val _state = MutableStateFlow(ShellSnapshot())
    val state: StateFlow<ShellSnapshot> = _state.asStateFlow()

    fun sync(home: CommandHomeState) {
        val previous = _state.value
        val now = System.currentTimeMillis()
        val fresh = home.backend == "running" && home.loaded &&
            (previous.backend != "running" || previous.updatedAt == null)
        _state.value = ShellSnapshot(
            backend = home.backend,
            running = home.running,
            offline = home.offline,
            rateLimited = home.rateLimited != null,
            message = home.rateLimited?.let { rateLimitText(it.first, it.second) } ?: home.message,
            updatedAt = if (fresh) now else previous.updatedAt,
        )
    }
}

/** Real alerts for the shell alerts sheet; an empty list means no alert was reported. */
fun shellAlerts(shell: ShellSnapshot): List<String> = buildList {
    if (shell.offline || shell.backend == "failed") {
        add("Backend not answering. Screens show nothing rather than a guess.")
    } else if (shell.backend == "starting") {
        add("Backend connection is starting.")
    }
    if (shell.rateLimited) add("A model provider is rate limited. The wait is shown on the Command screen.")
    if (shell.message.isNotBlank()) add(shell.message)
}

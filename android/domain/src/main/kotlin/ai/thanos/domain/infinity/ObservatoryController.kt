package ai.thanos.domain.infinity

import kotlin.coroutines.cancellation.CancellationException
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch

/**
 * M17: the Live Cognition Observatory, independent of Android so it is
 * tested on the JVM. [watch] keeps one live stream open while the screen is
 * visible: it resumes from its cursor when the backend ends a stream, backs
 * off after a failure, and polls the feed once per failure so the screen
 * still moves. It never shows the connection as live unless a stream is
 * open, and it stops on problems that retrying cannot fix.
 */
class ObservatoryController(
    private val repo: ObservatoryRepository,
    private val scope: CoroutineScope,
    private val now: () -> Long = System::currentTimeMillis,
    private val sleep: suspend (Long) -> Unit = { delay(it) },
) {
    private val _state = MutableStateFlow(ObservatoryState())
    val state: StateFlow<ObservatoryState> = _state.asStateFlow()

    private fun problemOf(e: Throwable): Problem =
        (e as? InfinityException)?.problem ?: Problem(ProblemKind.Client, "Client error", e.message ?: e.javaClass.simpleName)

    /** Runs until cancelled (leave the screen) or a problem that retrying cannot fix. */
    suspend fun watch() {
        var failures = 0
        try {
            while (true) {
                _state.update { it.copy(connection = Connection.Connecting(failures)) }
                try {
                    val cursor = _state.value.cursor
                    repo.stream(cursor, if (cursor == null) Backfill else 0, ::onSignal)
                    failures = 0
                    // The backend ended the stream (bounded duration): resume from the cursor.
                    // The short pause keeps a stream that ends at once from becoming a busy loop.
                    _state.update { it.copy(connection = Connection.Connecting(0)) }
                    sleep(ReconnectMs)
                } catch (e: CancellationException) {
                    throw e
                } catch (e: Exception) {
                    val problem = problemOf(e)
                    if (problem.kind in StopOn) {
                        _state.update { it.copy(connection = Connection.Stopped(problem)) }
                        return
                    }
                    failures += 1
                    val polled = pollOnce()
                    val waitS = (1 shl (failures - 1).coerceAtMost(5)).coerceAtMost(MaxWaitS)
                    _state.update { it.copy(connection = Connection.Retrying(failures, problem, waitS, polled)) }
                    sleep(waitS * 1000L)
                }
            }
        } finally {
            _state.update { s -> if (s.connection is Connection.Stopped) s else s.copy(connection = Connection.Idle) }
        }
    }

    /** One feed and snapshot request while the stream is down. */
    private suspend fun pollOnce(): Boolean = try {
        val page = repo.feed(_state.value.cursor, Backfill)
        _state.update { s -> add(s.copy(cursor = page.cursor, sources = page.sources, serverTime = page.serverTime), page.items) }
        val snap = repo.snapshot()
        _state.update { it.copy(snapshot = Section(snap, false, null, now()), serverTime = snap.serverTime) }
        true
    } catch (e: CancellationException) {
        throw e
    } catch (e: Exception) {
        _state.update { it.copy(snapshot = it.snapshot.copy(problem = problemOf(e))) }
        false
    }

    internal fun onSignal(signal: LiveSignal) {
        val t = now()
        _state.update { s ->
            when (signal) {
                is LiveSignal.Hello -> s.copy(connection = Connection.Live(t), cursor = signal.cursor,
                    sources = signal.sources, serverTime = signal.serverTime, lastSignalMs = t)
                is LiveSignal.Item -> add(s.copy(cursor = signal.observation.cursor, lastSignalMs = t), listOf(signal.observation))
                is LiveSignal.Snapshot -> s.copy(snapshot = Section(signal.snapshot, false, null, t),
                    serverTime = signal.snapshot.serverTime, sources = signal.snapshot.sources, lastSignalMs = t)
                is LiveSignal.Heartbeat -> s.copy(cursor = signal.cursor, serverTime = signal.serverTime, lastSignalMs = t)
                is LiveSignal.End -> s.copy(cursor = signal.cursor, lastSignalMs = t)
            }
        }
    }

    private fun add(s: ObservatoryState, incoming: List<Observation>): ObservatoryState {
        if (incoming.isEmpty()) return s
        val known = (s.items.asSequence() + s.pending.asSequence()).map { it.id }.toHashSet()
        val fresh = incoming.filter { known.add(it.id) }.reversed()
        if (fresh.isEmpty()) return s
        return if (s.paused) {
            s.copy(pending = (fresh + s.pending).take(MaxItems), received = s.received + fresh.size)
        } else {
            s.copy(items = (fresh + s.items).take(MaxItems), received = s.received + fresh.size)
        }
    }

    fun toggleLane(lane: Lane) = _state.update { s ->
        val next = if (lane in s.lanes) s.lanes - lane else s.lanes + lane
        s.copy(lanes = next.ifEmpty { Lane.entries.toSet() })
    }

    fun showAllLanes() = _state.update { it.copy(lanes = Lane.entries.toSet()) }

    fun setPaused(paused: Boolean) = _state.update { s ->
        if (paused) s.copy(paused = true)
        else s.copy(paused = false, items = (s.pending + s.items).take(MaxItems), pending = emptyList())
    }

    /** A one-off snapshot, e.g. when the screen opens before the stream answers. */
    fun refreshSnapshot() {
        if (_state.value.snapshot.loading) return
        _state.update { it.copy(snapshot = it.snapshot.copy(loading = true)) }
        scope.launch {
            try {
                val snap = repo.snapshot()
                _state.update { it.copy(snapshot = Section(snap, false, null, now()), serverTime = snap.serverTime) }
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                _state.update { it.copy(snapshot = it.snapshot.copy(loading = false, problem = problemOf(e))) }
            }
        }
    }

    companion object {
        const val MaxItems = 300
        const val Backfill = 50
        const val MaxWaitS = 30
        const val ReconnectMs = 500L
        /** A live indicator older than this is not shown as live. */
        const val StaleAfterMs = 45_000L
        private val StopOn = setOf(ProblemKind.SignedOut, ProblemKind.Forbidden, ProblemKind.NotConfigured)

        /** True only while a stream is open and the backend spoke recently. */
        fun isLive(s: ObservatoryState, nowMs: Long): Boolean =
            s.connection is Connection.Live && s.lastSignalMs != null && nowMs - s.lastSignalMs <= StaleAfterMs
    }
}

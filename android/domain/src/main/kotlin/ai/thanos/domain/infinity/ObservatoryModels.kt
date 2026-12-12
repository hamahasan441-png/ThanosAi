package ai.thanos.domain.infinity

/** M17: the five lanes of the Live Cognition Observatory, as the backend names them. */
enum class Lane(val wire: String, val label: String) {
    Work("work", "Work"),
    Agents("agents", "Agents"),
    Experiments("experiments", "Experiments"),
    Evidence("evidence", "Evidence"),
    Decisions("decisions", "Decisions"),

    // M25: market-data feeds and datasets, and autonomous research programmes.
    Data("data", "Data"),
    Programs("programs", "Programmes");

    companion object {
        fun of(wire: String): Lane? = entries.firstOrNull { it.wire == wire }
    }
}

/** One thing the backend recorded, as the feed gave it. Records carry no payload. */
data class Observation(
    val id: String,
    val source: String,
    val lane: Lane?,
    val laneWire: String,
    val at: Double,
    val title: String,
    val status: String?,
    val executionId: String?,
    val workflowId: String?,
    val recordId: String?,
    val recordKind: String?,
    val details: List<Fact>,
    val detailWithheld: Boolean,
    val cursor: String,
)

data class LiveWorker(val id: String, val hostname: String, val status: String, val heartbeatAgeS: Double, val alive: Boolean)

data class LiveRun(val executionId: String, val workflowId: String, val status: String, val ageS: Double)

data class LiveSnapshot(
    val serverTime: Double,
    val sources: Map<String, String>,
    val workers: List<LiveWorker>,
    val aliveWorkers: Int,
    val executionsByStatus: Map<String, Int>,
    val activeRuns: List<LiveRun>,
    /** Null when the knowledge store is not configured on the backend. */
    val recordsLastHour: Int?,
    val byLaneLastHour: Map<Lane, Int>,
    val latestRecordAgeS: Double?,
    val liveTrading: String,
    val streamsOpen: Int?,
)

data class FeedPage(
    val items: List<Observation>,
    val cursor: String,
    val serverTime: Double,
    val sources: Map<String, String>,
    val more: Boolean,
)

/** What the live stream said, in domain terms. */
sealed interface LiveSignal {
    data class Hello(val serverTime: Double, val cursor: String, val sources: Map<String, String>, val maxSeconds: Int) : LiveSignal
    data class Item(val observation: Observation) : LiveSignal
    data class Snapshot(val snapshot: LiveSnapshot) : LiveSignal
    data class Heartbeat(val serverTime: Double, val cursor: String) : LiveSignal
    data class End(val reason: String, val cursor: String) : LiveSignal
}

interface ObservatoryRepository {
    suspend fun snapshot(): LiveSnapshot

    suspend fun feed(cursor: String?, backfill: Int): FeedPage

    /**
     * Reads the live stream until the backend ends it or the connection
     * drops; cancellation closes it. Throws [InfinityException] when the
     * backend refuses the stream or the connection fails.
     */
    suspend fun stream(cursor: String?, backfill: Int, onSignal: (LiveSignal) -> Unit)
}

/** How the screen is connected. Only [Live] may be drawn as live. */
sealed interface Connection {
    data object Idle : Connection
    data class Connecting(val attempt: Int) : Connection
    /** The stream is open; [sinceMs] is the device time it opened. */
    data class Live(val sinceMs: Long) : Connection
    /** The stream failed; [polled] says whether one feed request still succeeded meanwhile. */
    data class Retrying(val attempt: Int, val problem: Problem, val waitS: Int, val polled: Boolean) : Connection
    /** Retrying would not help (signed out, not permitted, not configured). */
    data class Stopped(val problem: Problem) : Connection
}

data class ObservatoryState(
    val connection: Connection = Connection.Idle,
    val snapshot: Section<LiveSnapshot> = Section(),
    /** Newest first, at most [ObservatoryController.MaxItems]. */
    val items: List<Observation> = emptyList(),
    val lanes: Set<Lane> = Lane.entries.toSet(),
    val paused: Boolean = false,
    /** Items received while paused, shown when the feed resumes. */
    val pending: List<Observation> = emptyList(),
    val cursor: String? = null,
    val sources: Map<String, String> = emptyMap(),
    /** Device time of the last frame from the backend (item, snapshot or heartbeat). */
    val lastSignalMs: Long? = null,
    val serverTime: Double? = null,
    val received: Int = 0,
) {
    val visible: List<Observation> get() = items.filter { it.lane == null || it.lane in lanes }

    fun countIn(lane: Lane): Int = items.count { it.lane == lane }
}

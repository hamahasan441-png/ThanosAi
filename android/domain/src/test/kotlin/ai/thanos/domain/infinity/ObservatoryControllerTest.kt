package ai.thanos.domain.infinity

import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.launch
import kotlinx.coroutines.runBlocking
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

// Explicit test data built in this file, not backend output.
private fun obs(n: Int, lane: Lane? = Lane.Work, exec: String? = "wfx_1") = Observation(
    id = "transition:$n", source = "transition", lane = lane, laneWire = lane?.wire ?: "future_lane", at = 1_000.0 + n,
    title = "demo · run: $n", status = "running", executionId = exec, workflowId = "demo", recordId = null, recordKind = null,
    details = emptyList(), detailWithheld = false, cursor = "c$n",
)

private fun snap(workers: Int = 1) = LiveSnapshot(
    serverTime = 2_000.0, sources = mapOf("workflows" to "ok", "knowledge" to "ok"),
    workers = List(workers) { LiveWorker("w$it", "host", "active", 3.0, true) }, aliveWorkers = workers,
    executionsByStatus = mapOf("running" to 1), activeRuns = emptyList(), recordsLastHour = 0, byLaneLastHour = emptyMap(),
    latestRecordAgeS = null, liveTrading = "disabled", streamsOpen = 1,
)

private val offline = Problem(ProblemKind.Offline, "Backend unreachable", "no answer")
private val forbidden = Problem(ProblemKind.Forbidden, "Not permitted", "insufficient_permission")

/** A scripted backend: each stream call runs the next script; the list ending stops the watcher. */
private class ScriptRepo(vararg scripts: (onSignal: (LiveSignal) -> Unit) -> Unit) : ObservatoryRepository {
    val scripts = ArrayDeque(scripts.toList())
    val cursors = mutableListOf<String?>()
    val backfills = mutableListOf<Int>()
    var feedCalls = 0
    var feedFails = false
    var page = FeedPage(emptyList(), "feed-cursor", 2_000.0, mapOf("workflows" to "ok"), false)

    override suspend fun snapshot() = snap()
    override suspend fun feed(cursor: String?, backfill: Int): FeedPage {
        feedCalls++
        if (feedFails) throw InfinityException(offline)
        return page
    }
    override suspend fun stream(cursor: String?, backfill: Int, onSignal: (LiveSignal) -> Unit) {
        cursors += cursor
        backfills += backfill
        val next = scripts.removeFirstOrNull() ?: throw CancellationException("script finished")
        next(onSignal)
    }
}

class ObservatoryControllerTest {
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Unconfined)
    private var clock = 100_000L
    private val sleeps = mutableListOf<Long>()

    private fun controller(repo: ObservatoryRepository) =
        ObservatoryController(repo, scope, now = { clock }, sleep = { sleeps += it })

    private fun runWatch(c: ObservatoryController) = runBlocking {
        try { c.watch() } catch (_: CancellationException) { }
    }

    @Test
    fun streamGoesLiveAddsItemsNewestFirstAndResumesFromTheCursorAfterAnEnd() {
        val repo = ScriptRepo(
            { s ->
                s(LiveSignal.Hello(2_000.0, "h0", mapOf("workflows" to "ok"), 300))
                s(LiveSignal.Item(obs(1)))
                s(LiveSignal.Item(obs(2)))
                s(LiveSignal.Snapshot(snap()))
                s(LiveSignal.End("max_duration", "c2"))
            },
            { s -> s(LiveSignal.Hello(2_300.0, "c2", emptyMap(), 300)) },
        )
        val c = controller(repo)
        runWatch(c)
        // The third call is the one that ends the script (leaving the screen).
        assertEquals(listOf(null, "c2", "c2"), repo.cursors)
        // The first stream asks for a backfill; a resume asks for none.
        assertEquals(listOf(ObservatoryController.Backfill, 0, 0), repo.backfills)
        val s = c.state.value
        assertEquals(listOf("transition:2", "transition:1"), s.items.map { it.id })
        assertEquals(2, s.received)
        assertEquals(1, s.snapshot.data?.aliveWorkers)
        assertEquals(listOf(ObservatoryController.ReconnectMs, ObservatoryController.ReconnectMs), sleeps)
        // Leaving the screen (cancellation) never leaves a live mark behind.
        assertEquals(Connection.Idle, s.connection)
    }

    @Test
    fun failureRetriesWithBackoffPollsTheFeedAndNeverClaimsLive() {
        val down: (onSignal: (LiveSignal) -> Unit) -> Unit = { throw InfinityException(offline) }
        val repo = ScriptRepo(down, down, down, down, down, down, down)
        repo.page = repo.page.copy(items = listOf(obs(5)))
        val seen = mutableListOf<Connection>()
        val c = controller(repo)
        scope.launchCollect(c, seen)
        runWatch(c)
        assertEquals(listOf(1_000L, 2_000L, 4_000L, 8_000L, 16_000L, 30_000L, 30_000L), sleeps)
        assertEquals(7, repo.feedCalls)
        val retrying = seen.filterIsInstance<Connection.Retrying>()
        assertTrue(retrying.isNotEmpty() && retrying.all { it.polled && it.problem == offline })
        assertTrue(seen.none { it is Connection.Live })
        // The polled item is shown once, though every poll returned it.
        assertEquals(listOf("transition:5"), c.state.value.items.map { it.id })
    }

    @Test
    fun aFailedPollIsReportedAsNotPolled() {
        val repo = ScriptRepo({ throw InfinityException(offline) })
        repo.feedFails = true
        val seen = mutableListOf<Connection>()
        val c = controller(repo)
        scope.launchCollect(c, seen)
        runWatch(c)
        assertFalse(seen.filterIsInstance<Connection.Retrying>().single().polled)
    }

    @Test
    fun notPermittedStopsWithoutRetrying() {
        val repo = ScriptRepo({ throw InfinityException(forbidden) }, { error("must not reconnect") })
        val c = controller(repo)
        runBlocking { c.watch() }
        assertEquals(Connection.Stopped(forbidden), c.state.value.connection)
        assertEquals(0, repo.feedCalls)
        assertTrue(sleeps.isEmpty())
    }

    @Test
    fun pauseKeepsNewItemsAsideAndResumeShowsThem() {
        val c = controller(ScriptRepo())
        c.onSignal(LiveSignal.Item(obs(1)))
        c.setPaused(true)
        c.onSignal(LiveSignal.Item(obs(2)))
        c.onSignal(LiveSignal.Item(obs(3)))
        assertEquals(listOf("transition:1"), c.state.value.items.map { it.id })
        assertEquals(2, c.state.value.pending.size)
        c.setPaused(false)
        assertEquals(listOf("transition:3", "transition:2", "transition:1"), c.state.value.items.map { it.id })
        assertTrue(c.state.value.pending.isEmpty())
    }

    @Test
    fun duplicatesAreDroppedAndTheFeedIsCapped() {
        val c = controller(ScriptRepo())
        c.onSignal(LiveSignal.Item(obs(1)))
        c.onSignal(LiveSignal.Item(obs(1)))
        assertEquals(1, c.state.value.items.size)
        repeat(ObservatoryController.MaxItems + 20) { c.onSignal(LiveSignal.Item(obs(it + 10))) }
        val s = c.state.value
        assertEquals(ObservatoryController.MaxItems, s.items.size)
        assertEquals("transition:${ObservatoryController.MaxItems + 29}", s.items.first().id)
        assertEquals("c${ObservatoryController.MaxItems + 29}", s.cursor)
    }

    @Test
    fun lanesFilterTheVisibleItemsAndAnUnknownLaneStaysVisible() {
        val c = controller(ScriptRepo())
        c.onSignal(LiveSignal.Item(obs(1, Lane.Work)))
        c.onSignal(LiveSignal.Item(obs(2, Lane.Agents)))
        c.onSignal(LiveSignal.Item(obs(3, null)))
        c.toggleLane(Lane.Work)
        assertEquals(listOf("transition:3", "transition:2"), c.state.value.visible.map { it.id })
        assertEquals(1, c.state.value.countIn(Lane.Work))
        // Turning every lane off shows all of them again rather than an empty feed that looks idle.
        Lane.entries.filter { it in c.state.value.lanes }.forEach(c::toggleLane)
        assertEquals(Lane.entries.toSet(), c.state.value.lanes)
    }

    @Test
    fun liveOnlyWhileTheStreamIsOpenAndSpeaking() {
        val c = controller(ScriptRepo())
        assertFalse(ObservatoryController.isLive(c.state.value, clock))
        c.onSignal(LiveSignal.Hello(2_000.0, "h", emptyMap(), 300))
        assertTrue(ObservatoryController.isLive(c.state.value, clock))
        assertTrue(ObservatoryController.isLive(c.state.value, clock + ObservatoryController.StaleAfterMs))
        assertFalse(ObservatoryController.isLive(c.state.value, clock + ObservatoryController.StaleAfterMs + 1))
        clock += 40_000
        c.onSignal(LiveSignal.Heartbeat(2_040.0, "h"))
        assertTrue(ObservatoryController.isLive(c.state.value, clock + 30_000))
        assertNull(controller(ScriptRepo()).state.value.lastSignalMs)
    }
}

/** Records every connection state the controller passes through. */
private fun CoroutineScope.launchCollect(c: ObservatoryController, into: MutableList<Connection>) {
    launch { c.state.collect { into += it.connection } }
}

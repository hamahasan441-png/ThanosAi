package ai.thanos.data.infinity

import ai.thanos.core.network.ObservatoryApi
import ai.thanos.core.network.ObservatoryFeedDto
import ai.thanos.core.network.ObservatorySnapshotDto
import ai.thanos.core.network.StreamErrorDto
import ai.thanos.core.network.StreamEvent
import ai.thanos.core.network.infinityJson
import ai.thanos.core.network.SseParser
import ai.thanos.core.network.decodeStreamEvent
import ai.thanos.domain.infinity.InfinityException
import ai.thanos.domain.infinity.Lane
import ai.thanos.domain.infinity.LiveSignal
import ai.thanos.domain.infinity.ProblemKind
import java.io.IOException
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.async
import kotlinx.coroutines.runBlocking
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Assert.fail
import org.junit.Test

// Inputs are the unedited M17 captures in core/network/src/test/resources/infinity.
class ObservatoryMappingTest {
    private fun text(name: String) = requireNotNull(javaClass.classLoader.getResource("infinity/$name")).readText()

    private val feedDto get() = infinityJson.decodeFromString(ObservatoryFeedDto.serializer(), text("observatory_feed.json"))
    private val snapDto get() = infinityJson.decodeFromString(ObservatorySnapshotDto.serializer(), text("observatory_snapshot.json"))

    private fun capturedEvents(): List<StreamEvent> =
        SseParser().let { p -> (text("observatory_stream.txt").lines() + "").mapNotNull(p::line).map(::decodeStreamEvent) }

    @Test
    fun observationsKeepTheirReferencesAndShowNoPayload() {
        val page = feedDto.toFeedPage()
        val failed = page.items.single { it.title == "demo · a: queued → failed" }
        assertEquals(Lane.Work, failed.lane)
        assertEquals("demo", failed.workflowId)
        assertTrue(failed.executionId!!.startsWith("wfx_"))
        assertTrue(failed.details.single { it.label == "reason" }.value.startsWith("permission_denied: governance"))
        // A null worker id or step is left out rather than shown as a value.
        assertTrue(page.items.flatMap { it.details }.none { it.value == "—" })
        val debate = page.items.single { it.source == "record" && it.lane == Lane.Agents }
        assertEquals("debate_round", debate.recordKind)
        assertNull(debate.executionId)
        assertTrue(debate.recordId!!.startsWith("kr_"))
        assertEquals(setOf("kind", "instrument", "timeframe", "series"), debate.details.map { it.label }.toSet())
    }

    @Test
    fun snapshotSaysWhatIsAndIsNotThere() {
        val s = snapDto.toSnapshot()
        assertTrue(s.workers.isEmpty())
        assertEquals(0, s.aliveWorkers)
        assertEquals(3, s.recordsLastHour)
        assertEquals(mapOf(Lane.Work to 0, Lane.Agents to 1, Lane.Experiments to 0, Lane.Evidence to 1, Lane.Decisions to 1), s.byLaneLastHour)
        assertEquals("disabled", s.liveTrading)
        // No knowledge block means "not configured", never zero records.
        assertNull(snapDto.copy(knowledge = null).toSnapshot().recordsLastHour)
    }

    @Test
    fun streamEventsBecomeSignalsAndUnknownOnesAreDropped() {
        val signals = capturedEvents().mapNotNull { it.toSignal() }
        assertTrue(signals.first() is LiveSignal.Hello)
        assertTrue(signals.last() is LiveSignal.End)
        assertEquals(13, signals.count { it is LiveSignal.Item })
        assertNull(StreamEvent.Unknown("future").toSignal())
    }

    private val api = object : ObservatoryApi {
        override suspend fun snapshot() = snapDto
        override suspend fun feed(cursor: String?, limit: Int, backfill: Int, lanes: String?) = feedDto
    }

    @Test
    fun repositoryStreamsEveryCapturedSignal() = runBlocking {
        val events = capturedEvents()
        var asked: Pair<String?, Int>? = null
        val repo = ObservatoryRemoteRepository(api, StreamSource { cursor, backfill, onOpen, onEvent ->
            asked = cursor to backfill
            onOpen {}
            events.forEach(onEvent)
        }, Dispatchers.Unconfined)
        val got = mutableListOf<LiveSignal>()
        repo.stream("c0", 0) { got += it }
        assertEquals("c0" to 0, asked)
        assertEquals(16, got.size)
    }

    @Test
    fun anErrorFrameOrADroppedConnectionBecomesAProblem() = runBlocking {
        val framed = ObservatoryRemoteRepository(api, StreamSource { _, _, _, onEvent ->
            onEvent(StreamEvent.Error(StreamErrorDto("stream_failed", "the feed could not be read")))
        }, Dispatchers.Unconfined)
        try {
            framed.stream(null, 50) {}
            fail("expected a problem")
        } catch (e: InfinityException) {
            assertEquals(ProblemKind.Server, e.problem.kind)
            assertTrue(e.problem.detail.contains("stream_failed"))
        }
        val dropped = ObservatoryRemoteRepository(api, StreamSource { _, _, _, _ -> throw IOException("reset") }, Dispatchers.Unconfined)
        try {
            dropped.stream(null, 50) {}
            fail("expected a problem")
        } catch (e: InfinityException) {
            assertEquals(ProblemKind.Offline, e.problem.kind)
        }
    }

    @Test
    fun cancellingTheCallerClosesTheBlockingStream() = runBlocking {
        val opened = java.util.concurrent.CountDownLatch(1)
        val closed = java.util.concurrent.CountDownLatch(1)
        val repo = ObservatoryRemoteRepository(api, StreamSource { _, _, onOpen, _ ->
            onOpen { closed.countDown() }
            opened.countDown()
            // Blocks like a socket read until the handle is cancelled.
            if (!closed.await(5, java.util.concurrent.TimeUnit.SECONDS)) error("never cancelled")
            throw IOException("Canceled")
        }, Dispatchers.IO)
        val job = async(Dispatchers.Default) { repo.stream(null, 50) {} }
        assertTrue(opened.await(5, java.util.concurrent.TimeUnit.SECONDS))
        job.cancel()
        try {
            job.await()
            fail("expected cancellation")
        } catch (_: CancellationException) {
        }
        assertEquals(0L, closed.count)
        assertFalse(job.isActive)
    }
}

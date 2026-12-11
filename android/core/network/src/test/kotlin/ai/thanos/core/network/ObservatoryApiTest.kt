package ai.thanos.core.network

import java.io.IOException
import okhttp3.Interceptor
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Protocol
import okhttp3.Request
import okhttp3.Response
import okhttp3.ResponseBody.Companion.toResponseBody
import okio.Buffer
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Assert.fail
import org.junit.Test

// observatory_*.json and observatory_stream.txt were captured unedited from the
// local backend (M17 routes over the real app with a SQLite workflow store and
// knowledge store): one demo workflow run, which the Phase 14 governance
// refused because its task has no declared policy, and three knowledge records.
class ObservatoryApiTest {
    private fun body(name: String): String =
        requireNotNull(javaClass.classLoader.getResource("infinity/$name")) { name }.readText()

    private fun events(text: String): List<StreamEvent> {
        val out = mutableListOf<StreamEvent>()
        readStream(Buffer().writeUtf8(text)) { out += it }
        return out
    }

    @Test
    fun parserJoinsDataLinesIgnoresCommentsAndAcceptsCrlf() {
        val p = SseParser()
        assertNull(p.line(": keep-alive"))
        assertNull(p.line("retry: 3000"))
        assertNull(p.line(""))
        assertNull(p.line("event: observation\r"))
        assertNull(p.line("id: abc"))
        assertNull(p.line("data: {\"a\":"))
        assertNull(p.line("data:1}"))
        assertEquals(SseFrame("observation", "abc", "{\"a\":\n1}"), p.line("\r"))
        // The next frame starts clean: no id or event carried over.
        assertNull(p.line("data: x"))
        assertEquals(SseFrame("message", null, "x"), p.line(""))
    }

    @Test
    fun capturedStreamDecodesInOrderWithEveryIdEqualToItsCursor() {
        val text = body("observatory_stream.txt")
        val ev = events(text)
        assertTrue(ev.first() is StreamEvent.Hello)
        assertTrue(ev.last() is StreamEvent.End)
        val obs = ev.filterIsInstance<StreamEvent.Observation>().map { it.value }
        assertEquals(13, obs.size)
        assertEquals(setOf("work", "agents", "evidence", "decisions"), obs.map { it.lane }.toSet())
        assertTrue(obs.zipWithNext().all { (a, b) -> a.at <= b.at })
        // The SSE id of each observation frame is the cursor that resumes after it.
        val p = SseParser()
        val frames = text.lines().mapNotNull(p::line).filter { it.event == "observation" }
        assertEquals(obs.map { it.cursor }, frames.map { it.id })
        val refused = obs.single { it.title == "demo · a: queued → failed" }
        assertEquals("transition", refused.source)
        assertTrue(jsonText(refused.detail).contains("permission_denied: governance"))
        val record = obs.single { it.source == "record" && it.lane == "evidence" }
        assertEquals("Verification: regime.vol -> absret_next", record.title)
        assertEquals("verification_report", jsonString(record.ref, "kind"))
        assertEquals("max_duration", (ev.last() as StreamEvent.End).value.reason)
        val hello = (ev.first() as StreamEvent.Hello).value
        assertEquals(listOf("work", "agents", "experiments", "evidence", "decisions"), hello.lanes)
        assertEquals(mapOf("workflows" to "ok", "knowledge" to "ok"), hello.sources)
        assertTrue(ev.any { it is StreamEvent.Snapshot })
    }

    @Test
    fun feedAndSnapshotDecode() {
        val feed = infinityJson.decodeFromString(ObservatoryFeedDto.serializer(), body("observatory_feed.json"))
        assertEquals(13, feed.items.size)
        assertFalse(feed.more)
        assertEquals(2.0, feed.settleS, 0.0)
        assertTrue(feed.items.none { it.detailWithheld })
        val snap = infinityJson.decodeFromString(ObservatorySnapshotDto.serializer(), body("observatory_snapshot.json"))
        assertEquals("disabled", snap.liveTrading)
        assertTrue(snap.workers.isEmpty())
        assertEquals(0, snap.aliveWorkers)
        assertEquals(mapOf("failed" to 1), snap.executionsByStatus)
        assertEquals(3, snap.knowledge?.recordsLastHour)
        assertEquals(0, snap.streamsOpen)
    }

    @Test
    fun unknownEventsAreKeptNotGuessed() {
        assertEquals(StreamEvent.Unknown("future"), decodeStreamEvent(SseFrame("future", null, "{}")))
        val err = decodeStreamEvent(SseFrame("error", null, "{\"code\":\"stream_failed\",\"message\":\"m\"}"))
        assertEquals(StreamErrorDto("stream_failed", "m"), (err as StreamEvent.Error).value)
    }

    private fun clientAnswering(code: Int, body: String, seen: MutableList<Request>) = OkHttpClient.Builder()
        .addInterceptor(Interceptor { chain ->
            seen += chain.request()
            Response.Builder().request(chain.request()).protocol(Protocol.HTTP_1_1).code(code).message("x")
                .body(body.toResponseBody("text/event-stream".toMediaType())).build()
        })
        .build()

    @Test
    fun streamClientSendsTheResumeCursorAndReadsEveryFrame() {
        val seen = mutableListOf<Request>()
        val client = ObservatoryStreamClient("http://10.0.2.2:8000/api/v1", clientAnswering(200, body("observatory_stream.txt"), seen))
        val got = mutableListOf<StreamEvent>()
        var cancel: ObservatoryStreamClient.Cancel? = null
        client.open("cur-1", "work,agents", 0, { cancel = it }) { got += it }
        val r = seen.single()
        assertEquals("/api/v1/observatory/stream", r.url.encodedPath)
        assertEquals("0", r.url.queryParameter("backfill"))
        assertEquals("work,agents", r.url.queryParameter("lanes"))
        assertEquals("cur-1", r.header("Last-Event-ID"))
        assertEquals("text/event-stream", r.header("Accept"))
        assertTrue(cancel != null)
        assertEquals(16, got.size)
    }

    @Test
    fun aRefusedStreamCarriesTheBackendCode() {
        val seen = mutableListOf<Request>()
        val refusal = "{\"error\":{\"code\":\"stream_limit\",\"message\":\"too many open streams\"}}"
        val client = ObservatoryStreamClient("http://10.0.2.2:8000/api/v1", clientAnswering(429, refusal, seen))
        try {
            client.open(null, null, 50, {}) { fail("no frame on a refusal") }
            fail("expected StreamRefused")
        } catch (e: StreamRefused) {
            assertEquals(ApiFailure(429, "stream_limit", "too many open streams"), e.failure)
            assertTrue(e is IOException)
        }
        assertNull(seen.single().header("Last-Event-ID"))
    }

    @Test
    fun badCursorRefusalDecodesThroughTheSharedFailurePath() {
        val raw = body("observatory_bad_cursor.json")
        val e = retrofit2.HttpException(retrofit2.Response.error<Any>(400, raw.toResponseBody("application/json".toMediaType())))
        val f = apiFailure(e)
        assertEquals(400, f.httpStatus)
        assertEquals("bad_cursor", f.code)
    }
}

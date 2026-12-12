package ai.thanos.core.network

import okhttp3.MediaType.Companion.toMediaType
import okhttp3.ResponseBody.Companion.toResponseBody
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import retrofit2.HttpException
import retrofit2.Response

/**
 * M24 bodies captured unedited from the real EURUSD M1 replay on the stored
 * Dukascopy quotes (2024-03-04 to 2024-03-08). The rule is the illustrative
 * RSI fade; the replay describes execution, not an edge.
 */
class ReplayTest {
    private fun fixture(name: String): String =
        requireNotNull(javaClass.classLoader.getResource("quant/$name")) { name }.readText()

    @Test
    fun aReplayDecodesAndSaysHowItWasFilled() {
        val r = discoveryJson.decodeFromString(ReplayDto.serializer(), fixture("m24_replay_eurusd_m1.json"))
        assertEquals("EURUSD", r.instrument)
        assertEquals(7053, r.data.rows)
        assertEquals(358169, r.data.quotes)
        assertTrue(r.rebuild!!.matched)
        assertEquals(65, r.summary.trades)
        assertEquals(mapOf("target" to 38, "stop" to 26, "time" to 1), r.summary.exitReasons)
        assertEquals(65, r.trades.size)
        assertEquals(72, r.comparison!!.barTrades)
        assertEquals(57, r.comparison!!.matchedBySignal)
        assertTrue(r.limitations.any { it.contains("live trading is disabled") })

        val lines = replayLines(r)
        assertTrue(lines[0], lines[0].startsWith("EURUSD M1: 7053 bars 2024-03-04 00:00 UTC"))
        assertTrue(lines[0].endsWith("replayed on 358169 stored quotes (118 hourly files)"))
        assertEquals("The quotes rebuild all 7053 stored bars exactly.", lines[1])
        assertEquals("65 trades, 38 wins (58%), mean R 0.153; exits target 38, stop 26, time 1", lines[2])
        assertEquals("Orders: 65 filled, 14 expired, 0 rejected; latency 250 ms, slippage 0.0 points", lines[3])
        assertTrue(lines.any { it.startsWith("Median entry spread 2.0 points, latency drift -0.5 points") })
        assertTrue(lines.any { it.startsWith("Bar backtester on the same bars: 72 trades, 57 matched by signal") })
        assertTrue(lines.any { it.startsWith("Limit: ") })
    }

    @Test
    fun framesBecomeAChartWhoseMarksFollowTheCursor() {
        val page = discoveryJson.decodeFromString(ReplayFramesDto.serializer(), fixture("m24_frames_eurusd_m1.json"))
        assertEquals(218, page.frames.size)
        assertEquals(1709514000000L, page.nextFromMs)
        assertNull(page.prevFromMs)
        val all = replayChart(page, page.frames.size - 1)
        assertEquals(218, all.bid.size)
        assertEquals(2, all.marks.size)
        (all.bid + all.ask).forEach { (x, y) -> assertTrue(x in 0f..1f && y in 0f..1f) }
        assertTrue(all.bid.zipWithNext().all { (a, b) -> a.first <= b.first })
        assertTrue(all.low < all.high)
        assertTrue(all.marks[0].entry && all.marks[0].direction == -1)
        assertEquals("target", all.marks[1].reason)
        assertEquals(0, replayChart(page, 0).marks.size)
        // The entry quote (00:41:00.440) falls inside a frame slice: its mark shows from the first frame at or after it.
        val atEntry = page.frames.indexOfFirst { it[0] >= 1709512860440.0 }
        assertEquals(0, replayChart(page, atEntry - 1).marks.size)
        assertEquals(1, replayChart(page, atEntry).marks.size)

        assertEquals("2024-03-04 00:00:11 UTC: bid 1.08422, ask 1.08423, 28 quotes in frame 1 of 218", frameText(page, 0))
        val events = eventLines(page)
        assertTrue(events[0], events[0].startsWith("2024-03-04 00:41:00 UTC R00001 short entry 1.08472 (stop 1.08484"))
        assertEquals("2024-03-04 00:57:45 UTC R00001 short exit 1.08460 (target)", events[1])
    }

    @Test
    fun measuredCostsSayWhatTheyAreAndWhatTheyAreNot() {
        val c = discoveryJson.decodeFromString(CostsDto.serializer(), fixture("m24_costs_eurusd_m1.json"))
        assertEquals("quotes", c.kind)
        assertEquals(2.0, c.spreadPoints!!.median!!, 0.0)
        assertEquals(24, c.spreadByHour.size)
        assertEquals(listOf(0, 100, 250, 500, 1000), c.latencyMs)
        val lines = costsLines(c)
        assertEquals("Spread: median 2.0 points, mean 2.40, 90th 3.0, 99th 14.0 (358169 samples)", lines[1])
        assertTrue(lines.any { it.startsWith("Widest hour") && it.contains("tightest") })
        assertTrue(lines.any {
            it == "Mid drift after a bar's close, |points| median (90th): 0 ms 0.5 (1.5), 100 ms 0.5 (2.0), " +
                "250 ms 0.5 (2.0), 500 ms 1.0 (2.5), 1000 ms 1.0 (3.0)"
        })
        assertTrue(lines.any { it.startsWith("Note: ") && it.contains("not broker slippage") })

        val list = discoveryJson.decodeFromString(ReplayListDto.serializer(), fixture("m24_replays_list.json"))
        assertEquals(3, list.replays.size)
        assertTrue(list.replays.all { it.replayId.startsWith("rp_") && it.summary != null })
    }

    @Test
    fun refusalsAreReadableAndRequestsSendOnlyWhatChanged() {
        fun error(name: String, code: Int) = workflowErrorMessage(
            HttpException(Response.error<Any>(code, fixture(name).toResponseBody("application/json".toMediaType()))),
        )
        assertTrue(error("m24_costs_refused_btcusdt_h1.json", 400)!!.startsWith("no_measured_spread: these bars carry no measured spread"))
        assertTrue(error("m24_replay_refused_btcusdt_h1.json", 409)!!.startsWith("not_tick_data: binance_btcusdt_h1@"))

        val spec = parseSpec("""{"long_when":[{"feature":"rsi14","op":"<","value":25}],"exit":{"stop_atr":2,"target_atr":2,"max_bars":30}}""")
        val body = discoveryJson.encodeToString(ReplayRequestDto.serializer(), ReplayRequestDto("d", "v", spec))
        assertTrue(body, body.startsWith("""{"dataset_id":"d","version":"v","strategy":{"long_when""""))
        assertTrue(!body.contains("latency_ms"))
        val slow = discoveryJson.encodeToString(ReplayRequestDto.serializer(), ReplayRequestDto("d", "v", spec, latencyMs = 1000))
        assertTrue(slow.endsWith(""""latency_ms":1000}"""))
        assertEquals(
            """{"dataset_id":"d","version":"v"}""",
            discoveryJson.encodeToString(CostsRequestDto.serializer(), CostsRequestDto("d", "v")),
        )
        assertEquals(QuantSections.indexOf("Regimes") + 1, QuantSections.indexOf("Physics"))
        assertEquals(QuantSections.indexOf("Physics") + 1, QuantSections.indexOf("Replay"))
        assertEquals(QuantSections.indexOf("Acquire") + 1, QuantSections.indexOf("Live"))
        assertEquals(2, nextSpeed(1))
        assertEquals(1, nextSpeed(16))
    }
}

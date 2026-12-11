package ai.thanos.core.network

import okhttp3.MediaType.Companion.toMediaType
import okhttp3.ResponseBody.Companion.toResponseBody
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test
import retrofit2.HttpException
import retrofit2.Response

/** M23 bodies captured unedited from the real BTCUSDT H1 run (forward holdout from 2025-01-01 active). */
class MicrostructureTest {
    private fun fixture(name: String): String =
        requireNotNull(javaClass.classLoader.getResource("quant/$name")) { name }.readText()

    @Test
    fun takerFlowMeasuresDecodeAndSayWhatTheyAre() {
        val m = discoveryJson.decodeFromString(
            MicrostructureDto.serializer(), fixture("m23_microstructure_btcusdt_h1.json"),
        )
        assertEquals("BTCUSDT", m.instrument)
        assertEquals(1735689600L, m.holdoutCut)
        assertTrue(m.end!! < m.holdoutCut!!)
        assertEquals("taker_buy_volume", m.flow.source)
        assertTrue(m.kyle.available && m.kyle.lambda!! > 0 && m.kyle.hacLags!! > 0)
        assertTrue(m.amihud.available)
        assertFalse(m.spreads.measuredAvailable)
        assertEquals("taker_buy_volume", m.vpin.classification)
        val series = vpinSeries(m)
        assertTrue(series.size in 2..500 && series.all { it in 0f..1f })

        val lines = microstructureLines(m)
        assertTrue(lines[0].startsWith("BTCUSDT H1: 9528 research bars"))
        assertEquals("Bars from 2025-01-01 00:00 UTC on are an active Infinity holdout and were not read.", lines[1])
        assertTrue(lines.any { it.startsWith("Kyle lambda 0.0170 per median bar volume") && it.endsWith("not a forecast") })
        assertTrue(lines.any { it.startsWith("Measured spread: not in these bars") })
        assertTrue(lines.any { it == "  Buy volume as the exchange classified each taker" })
        assertTrue(lines.any { it.startsWith("Limit: ") })
    }

    @Test
    fun theTimelineBecomesOrderedBandsAndPlainLines() {
        val t = discoveryJson.decodeFromString(RegimeTimelineDto.serializer(), fixture("m23_timeline_btcusdt_h1.json"))
        assertEquals(listOf(0, 9528), t.range)
        val bands = timelineBands(t)
        assertEquals(
            listOf("trend", "volatility", "hmm", "pelt_volatility", "pelt_drift", "bocpd"),
            bands.map { it.key },
        )
        bands.forEach { b ->
            assertTrue(b.key, b.spans.all { (from, to, _) -> from in 0f..1f && to in 0f..1f && from < to })
            assertTrue(b.key, b.spans.zipWithNext().all { (a, c) -> a.first <= c.first })
        }
        assertFalse(bands.first { it.key == "pelt_volatility" }.causal)
        assertTrue(bands.first { it.key == "bocpd" }.causal)
        assertEquals(3, bands.first { it.key == "bocpd" }.marks.size)
        val covered = bands.first { it.key == "pelt_volatility" }.spans.sumOf { (f, to, _) -> (to - f).toDouble() }
        assertEquals(1.0, covered, 1e-3)

        val lines = timelineLines(t)
        assertTrue(lines.any { it.startsWith("Volatility segments (PELT), retrospective: reads the whole window: 24 segments") })
        assertTrue(lines.any { it.startsWith("Volatility changes (BOCPD), past bars only: 3 changes") })
        assertTrue(lines.any { it.contains("detected") && it.contains("bars later") })
        assertTrue(lines.any { it.startsWith("Note: ") && it.contains("none is a forecast") })
    }

    @Test
    fun aWindowPastTheHoldoutCutIsRefusedReadably() {
        val body = fixture("m23_timeline_refused.json").toResponseBody("application/json".toMediaType())
        assertEquals(
            "invalid_research_request: the window holds no research rows (start is at or after the end or the holdout cut)",
            workflowErrorMessage(HttpException(Response.error<Any>(400, body))),
        )
    }

    @Test
    fun anOmittedStartIsNotSentAndTheSectionsKeepTheirOrder() {
        val ms = discoveryJson.encodeToString(MicrostructureRequestDto.serializer(), MicrostructureRequestDto("d", "v"))
        assertEquals("""{"dataset_id":"d","version":"v"}""", ms)
        val tl = discoveryJson.encodeToString(TimelineRequestDto.serializer(), TimelineRequestDto("d", "v", start = 10))
        assertEquals("""{"dataset_id":"d","version":"v","start":10}""", tl)
        assertEquals(QuantSections.indexOf("Datasets") + 1, QuantSections.indexOf("Liquidity"))
        assertEquals(QuantSections.indexOf("Liquidity") + 1, QuantSections.indexOf("Regimes"))
        assertTrue(runCatching { RetrofitQuantApiFactory().create("http://127.0.0.1:9/", 0) }.isFailure)
    }
}

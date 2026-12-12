package ai.thanos.core.network

import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

// resources/quant/m26/*.json are unedited bodies captured on 2026-12-12 from the CP-039
// real-run store (BTCUSDT H1 feed qf_f212...): GET /quant/feeds/{id}, POST
// /intelligence/chart on its newest snapshot (bars only), and the chart's refusal
// of a window wider than 3000 bars. The physics bodies are the M21 captures.
class MarketViewTest {
    private fun res(path: String): String =
        requireNotNull(javaClass.classLoader.getResource(path)) { path }.readText()

    private fun physics(name: String) =
        infinityJson.decodeFromString(PhysicsProfileDto.serializer(), res("infinity/physics/$name"))

    @Test
    fun gaugesKeepTheBackendsNumbersAndNamesEveryMeasurement() {
        val p = physics("m21_physics_profile_btc.json")
        val g = physicsGauges(p)
        assertEquals(8, g.size)
        assertEquals(p.measurements.map { it.name }, g.map { it.key })
        assertEquals("Multifractal width", g[1].name)
        assertEquals(p.measurements[1].z, g[1].z)
        assertTrue(g.all { it.reliable })
        val text = physicsGaugeText(g[1])
        assertTrue(text, text.startsWith("Multifractal width: 0.209 vs shuffled surrogate median 0.0729"))
        assertTrue(text, text.endsWith("above the shuffled surrogates (p=0.05)"))
        val lines = physicsLines(p)
        assertTrue(lines.any { it.startsWith("Bars from 2025-01-01 00:00 UTC on are an active Infinity holdout") })
        assertTrue(lines.any { it.startsWith("Data check passed") })
        assertTrue(lines.any { it.startsWith("Correlation dimension does not saturate: D2 still changes") })
    }

    @Test
    fun anUndefinedValueStaysUndefinedAndUnreliableIsSaid() {
        val g = physicsGauges(physics("m21_physics_profile_eur_unreliable.json"))
        assertTrue(g.none { it.reliable })
        val d2 = g.single { it.key == "correlation_dimension_m6" }
        assertNull(d2.value)
        assertNull(d2.z)
        val text = physicsGaugeText(d2)
        assertTrue(text, text.contains(": undefined vs IAAFT"))
        assertTrue(text, text.contains("z undefined"))
        assertTrue(text, text.endsWith("not reliable on this series"))
        assertTrue(physicsLines(physics("m21_physics_profile_eur_unreliable.json"))
            .any { it.startsWith("Data check failed: 31.1% of log returns are exactly zero") })
    }

    @Test
    fun thePhysicsRequestNamesOneStoredVersion() {
        val body = infinityJson.parseToJsonElement(
            infinityJson.encodeToString(PhysicsProfileRequestDto.serializer(), physicsRequest("binance_btcusdt_h1", "abc")),
        ).jsonObject
        assertEquals("binance_btcusdt_h1@abc", body.getValue("dataset").jsonPrimitive.content)
    }

    @Test
    fun theNewestSnapshotGivesABarsOnlyChartRequest() {
        val f = discoveryJson.decodeFromString(QuantFeedDto.serializer(), res("quant/m26/m26_feed_detail.json"))
        val s = latestSnapshot(f)!!
        assertEquals(1, s.seq)
        assertEquals("10b61134d1276205cdf3", s.version)
        val req = snapshotChartRequest(s)
        assertEquals(10495 - 500, req.start)
        assertEquals(10495, req.end)
        assertEquals(emptyList<String>(), req.families)
        assertEquals(false, req.outcomes)
        assertNull(latestSnapshot(f.copy(snapshotLog = emptyList())))
    }

    @Test
    fun thePriceLineIsDrawnFromTheCapturedCloses() {
        val c = discoveryJson.decodeFromString(IntelChartDto.serializer(), res("quant/m26/m26_snapshot_chart.json"))
        assertTrue(c.annotations.isEmpty())
        val line = priceLine(c)!!
        assertEquals(500, line.points.size)
        assertEquals(0f, line.points.first().first)
        assertEquals(1f, line.points.last().first)
        assertTrue(line.points.all { it.second in 0f..1f })
        assertEquals(c.bars.close.last(), line.lastClose, 0.0)
        assertEquals(c.bars.close.min(), line.low, 0.0)
        assertEquals(1797055200L, line.lastTime)
        val text = priceLineText(line)
        assertTrue(text, text.startsWith("BTCUSDT H1 binance_btcusdt_h1@10b61134d1276205cdf3: 500 closed bars"))
        assertNull(priceLine(c.copy(bars = IntelBarsDto(t = listOf(1L), close = listOf(1.0)))))
    }

    @Test
    fun aTooWideWindowIsRefusedByTheBackendAndCannotBeBuiltHere() {
        val failure = apiFailure(
            retrofit2.HttpException(
                retrofit2.Response.error<Any>(
                    400,
                    okhttp3.ResponseBody.Companion.run {
                        res("quant/m26/m26_chart_too_wide.json")
                            .toResponseBody(okhttp3.MediaType.Companion.run { "application/json".toMediaType() })
                    },
                ),
            ),
        )
        assertEquals("invalid_research_request", failure.code)
        assertEquals("a chart window holds at most 3000 bars", failure.message)
        val s = QuantFeedSnapshotDto(datasetId = "d", version = "v", rows = 10)
        assertEquals(0, snapshotChartRequest(s).start)
        assertTrue(runCatching { snapshotChartRequest(s, bars = 3001) }.isFailure)
    }
}

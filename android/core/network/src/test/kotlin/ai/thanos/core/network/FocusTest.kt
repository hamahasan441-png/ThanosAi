package ai.thanos.core.network

import okhttp3.MediaType.Companion.toMediaType
import okhttp3.ResponseBody.Companion.toResponseBody
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import retrofit2.HttpException
import retrofit2.Response

// resources/quant/m27/*.json are unedited bodies captured on 2026-12-12 from the M27 real
// run (CHECKPOINTS CP-041): /quant/focus/options, /quant/focus before and after the targets
// EURUSD H1 and USDJPY H1 were set, POST /quant/focus/EURUSD/acquire, the refusal of a pair
// outside the focus, and the autonomous scan refused without a focus. Also the real
// cross-check of the Kraken EURUSD H1 window against ECB, the scan refused for a pair outside
// the focus, and a cycle refused after the focus moved to USDJPY H1; then, once the paced
// Dukascopy acquisitions completed, Dukascopy against Kraken and ECB for EURUSD, and
// Dukascopy against ECB for USDJPY.
class FocusTest {
    private fun res(name: String): String =
        requireNotNull(javaClass.classLoader.getResource("quant/m27/$name")) { name }.readText()

    private val options by lazy { discoveryJson.decodeFromString(QuantFocusOptionsDto.serializer(), res("focus_options.json")) }

    private fun refusal(name: String): String? =
        workflowErrorMessage(HttpException(Response.error<Any>(409, res(name).toResponseBody("application/json".toMediaType()))))

    @Test
    fun optionsListEveryPairWithTheTimeframesItsSourcesServe() {
        assertEquals(3, options.maxTargets)
        val pairs = options.instruments.map { it.instrument }
        assertTrue(pairs.containsAll(listOf("EURUSD", "GBPUSD", "USDJPY", "USDCHF", "AUDUSD", "USDCAD", "XAUUSD", "XAGUSD")))
        assertEquals(listOf("M1", "M5", "M15", "M30", "H1", "H4", "D1"), focusTimeframes(options, "EURUSD"))
        assertEquals(emptyList<String>(), focusTimeframes(options, "NOPE"))
        val eur = focusSourceLines(options, FocusTargetDto("EURUSD", "H1"))
        assertTrue(eur.toString(), eur.any { it.startsWith("kraken: native H1, trade prices, can be followed") })
        assertTrue(eur.toString(), eur.any { it.startsWith("dukascopy: resampled from M1, bid prices") })
        // USDJPY has no Kraken mapping: Kraken's USDJPY was too thin (CP-041).
        val jpy = focusSourceLines(options, FocusTargetDto("USDJPY", "H1"))
        assertFalse(jpy.toString(), jpy.any { it.startsWith("kraken") })
        assertEquals(listOf("no source serves EURUSD W1"), focusSourceLines(options, FocusTargetDto("EURUSD", "W1")))
    }

    @Test
    fun theFocusAndItsHistoryParse() {
        val empty = discoveryJson.decodeFromString(QuantFocusDto.serializer(), res("focus_empty.json"))
        assertTrue(empty.targets.isEmpty())
        assertNull(empty.setBy)
        val f = discoveryJson.decodeFromString(QuantFocusDto.serializer(), res("focus.json"))
        assertEquals(listOf("EURUSD H1", "USDJPY H1"), f.targets.map(::focusLabel))
        assertEquals(1, f.history.size)
        assertEquals(f.targets, f.history.single().targets)
    }

    @Test
    fun addingATargetIsCheckedBeforeTheServerChecksAgain() {
        val one = listOf(FocusTargetDto("EURUSD", "H1"))
        assertEquals(2, addFocusTarget(one, FocusTargetDto("USDJPY", "H1"), 3).getOrThrow().size)
        assertEquals("EURUSD H1 is already a target",
            addFocusTarget(one, FocusTargetDto("EURUSD", "H1"), 3).exceptionOrNull()?.message)
        val three = one + FocusTargetDto("USDJPY", "H1") + FocusTargetDto("XAUUSD", "H4")
        assertEquals("at most 3 targets; remove one first",
            addFocusTarget(three, FocusTargetDto("GBPUSD", "H1"), 3).exceptionOrNull()?.message)
        assertTrue(addFocusTarget(one, FocusTargetDto("GBPUSD", ""), 3).isFailure)
    }

    @Test
    fun acquiringATargetStartsDataOnlyAndSaysSo() {
        val a = discoveryJson.decodeFromString(FocusAcquireDto.serializer(), res("focus_acquire_eurusd.json"))
        assertFalse(a.researchStarted)
        assertEquals("dukascopy", a.history.acquisition.providerId)
        assertEquals("H1", a.history.resampleTo)
        val lines = focusAcquireLines(a)
        assertEquals("Target EURUSD H1", lines[0])
        assertTrue(lines[1], lines[1].startsWith("History: EURUSD M1 dukascopy queued 0/30 chunks"))
        assertTrue(lines[1], lines[1].endsWith("(research resamples to H1)"))
        assertEquals("No research started: start a cycle or programme on the data", lines.last())
    }

    @Test
    fun refusalsReachTheUserWithTheirCode() {
        assertTrue(refusal("scan_no_focus.json")!!.startsWith("no_research_focus: set a target pair first"))
        assertTrue(refusal("focus_acquire_outside.json")!!.startsWith("outside_research_focus: GBPUSD is not in the research focus"))
    }

    @Test
    fun aCrossCheckTakesTheNewestVersionFromEachSource() {
        fun d(id: String, v: String, provider: String?, source: String, end: Long, inst: String = "EURUSD") =
            QuantDatasetDto(datasetId = id, version = v, instrument = inst, provider = provider, source = source, end = end)
        val refs = crossCheckDatasets(listOf(
            d("a", "1", "kraken", "kraken", 10), d("a", "2", "kraken", "kraken", 20),
            d("b", "1", "dukascopy", "dukascopy", 15), d("c", "1", null, "mt5_export", 5),
            d("x", "1", "kraken", "kraken", 99, inst = "GBPUSD"),
        ), "EURUSD")
        assertEquals(listOf("b@1", "a@2", "c@1"), refs)
    }

    @Test
    fun theRealCrossCheckReportsKrakenAgainstEcb() {
        val c = discoveryJson.decodeFromString(CrossCheckDto.serializer(), res("crosscheck_eurusd.json"))
        assertEquals(718, c.sources.single().bars)
        assertTrue(c.pairs.isEmpty())
        val lines = crossCheckLines(c)
        assertEquals("EURUSD H1: kraken 718 bars", lines[0])
        assertEquals("ECB (ECB reference rate)", lines[1])
        assertEquals("  kraken: CONSISTENT, 21 fixings, median 6.56 bp, in bar range 100%", lines[2])
        assertTrue(lines.toString(), lines.contains("no source is blended with, filled from or corrected by another"))
    }

    @Test
    fun workOutsideTheFocusIsRefusedWithTheFocusNamed() {
        assertEquals("outside_research_focus: GBPUSD is outside the research focus (EURUSD, USDJPY); change the focus first",
            refusal("scan_outside.json"))
        assertEquals("outside_research_focus: this cycle uses EURUSD H1, outside the research focus (USDJPY H1); change the focus first",
            refusal("cycle_outside_after_focus_change.json"))
    }

    @Test
    fun dukascopyAndKrakenAgreeOnEurusdAndBothMatchEcb() {
        val c = discoveryJson.decodeFromString(CrossCheckDto.serializer(), res("crosscheck_eurusd_dukascopy.json"))
        val p = c.pairs.single()
        assertEquals("agree", p.verdict)
        assertEquals(705, p.overlapBars)
        val lines = crossCheckLines(c)
        assertEquals("EURUSD H1: dukascopy 43200 bars, kraken 718 bars", lines[0])
        assertEquals("dukascopy vs kraken: AGREE, 705 common bars, median 3.89 bp (max 48.89 bp), return correlation 0.948", lines[1])
        assertTrue(lines.toString(), lines.contains("  dukascopy: CONSISTENT, 22 fixings, median 6.29 bp, in bar range 100%"))
        val jpy = crossCheckLines(discoveryJson.decodeFromString(CrossCheckDto.serializer(), res("crosscheck_usdjpy_dukascopy.json")))
        assertTrue(jpy.toString(), jpy.contains("  dukascopy: CONSISTENT, 22 fixings, median 1.46 bp, in bar range 95%"))
    }
}

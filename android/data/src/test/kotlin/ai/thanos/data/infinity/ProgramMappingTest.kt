package ai.thanos.data.infinity

import ai.thanos.core.network.ObservatoryFeedDto
import ai.thanos.core.network.ProgramDto
import ai.thanos.core.network.ProgramListDto
import ai.thanos.core.network.infinityJson
import ai.thanos.domain.infinity.Lane
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

// Inputs are the unedited M25 captures in core/network/src/test/resources/infinity/m25 (CP-039).
class ProgramMappingTest {
    private inline fun <reified T> fixture(name: String): T =
        infinityJson.decodeFromString(requireNotNull(javaClass.classLoader.getResource("infinity/m25/$name")).readText())

    @Test
    fun aVerifiedRoundKeepsItsCandidatesVerdictsAndReasons() {
        val p = programView(fixture<ProgramDto>("program_verified.json"))
        assertEquals("awaiting_retirement", p.phase)
        assertEquals(3, p.maxRounds)
        assertEquals(listOf("information", "dynamics", "regime", "anomaly"), p.kinds)
        val r = p.rounds.single()
        assertEquals("binance_btcusdt_h1@4e910c6415913203b09c", r.snapshot)
        assertEquals("binance_btcusdt_h1@10b61134d1276205cdf3", r.holdoutDataset)
        assertEquals("equation:dlog_range:range/atr14 + volume/vol20", r.candidates.first().subject)
        assertEquals("statistically_supported", r.candidates.first().grade)
        assertEquals("rejected", r.verdicts.last().verdict)
        assertEquals(listOf("rejected on the untouched holdout"), r.verdicts.last().reasons)
        assertEquals("verified", p.steps.first().action)
        // Paused or stopped programmes offer no step; this one is active.
        assertTrue(p.mayStep && p.mayPause && p.mayStop)
        assertFalse(p.mayResume)
    }

    @Test
    fun theListMapsEveryProgrammeAndPausedOffersResume() {
        val book = programBook(fixture<ProgramListDto>("program_list.json"))
        assertEquals(1, book.rows.size)
        assertEquals(5, book.phases.size)
        val paused = programView(fixture<ProgramDto>("program_paused.json"))
        assertTrue(paused.mayResume)
        assertFalse(paused.mayStep)
        assertTrue(paused.steps.isEmpty()) // control responses carry no recent steps
    }

    @Test
    fun theObservatoryFeedPutsFeedAndProgrammeEventsInTheirLanes() {
        val page = fixture<ObservatoryFeedDto>("observatory_feed.json").toFeedPage()
        val lanes = page.items.mapNotNull { it.lane }.toSet()
        assertTrue(Lane.Data in lanes)
        assertTrue(Lane.Programs in lanes)
        assertTrue(page.items.none { it.lane == null })
    }
}

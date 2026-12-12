package ai.thanos.app

import ai.thanos.feature.dashboard.ResearchLinks
import org.junit.Assert.assertEquals
import org.junit.Test

// M26: every home-screen link opens a registered route.
class ResearchLinkRouteTest {
    @Test
    fun eachLinkOpensItsQuantSectionOrTheProgrammesTab() {
        assertEquals(
            listOf("quant/Data", "quant/Physics", "quant/Liquidity", "quant/Regimes", "quant/Replay", ProgrammesRoute),
            ResearchLinks.map(::researchLinkRoute),
        )
        assertEquals("infinity/programs", ProgrammesRoute)
        assertEquals("quant/AMQI%20X", researchLinkRoute("AMQI X"))
    }
}

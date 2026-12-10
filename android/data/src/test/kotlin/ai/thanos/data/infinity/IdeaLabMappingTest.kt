package ai.thanos.data.infinity

import ai.thanos.core.network.IdeaDetailDto
import ai.thanos.core.network.IdeaDto
import ai.thanos.core.network.LabAgentsDto
import ai.thanos.core.network.LabRouteDto
import ai.thanos.core.network.LabSessionDto
import ai.thanos.core.network.ProposalDto
import ai.thanos.core.network.ProvidersDto
import ai.thanos.core.network.infinityJson
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertTrue
import org.junit.Test

// Inputs are the unedited M12 backend responses in
// core/network/src/test/resources/infinity/idealab (provider calls MOCKED).
class IdeaLabMappingTest {
    private inline fun <reified T> fixture(name: String): T =
        infinityJson.decodeFromString(requireNotNull(javaClass.classLoader.getResource("infinity/idealab/$name")).readText())

    @Test
    fun anIdeaSaysItIsAnUntestedIdeaAndKeepsTheOriginalWording() {
        val i = idea(fixture<IdeaDto>("idea_version.json"))
        assertTrue(i.evidenceLevel.startsWith("level 0"))
        assertTrue(i.recordsIntact)
        assertEquals("Large volume bars precede larger next-bar moves", i.original.first { it.label == "title" }.value)
        assertEquals("H1 only", i.fields.first { it.label == "instructions" }.value)
        assertEquals(listOf("instructions"), i.versions.last().changed)
    }

    @Test
    fun theStudioShowsTheStoredInterpretationAndTheTransformationHistory() {
        val d = ideaDetail(fixture<IdeaDetailDto>("idea_detail.json"))
        val interp = requireNotNull(d.interpretation)
        assertTrue(interp.magnitudeOnly)
        assertEquals(null, interp.direction)
        assertEquals(listOf("magnitude", "volatility", "regime"), d.candidates.map { it.category })
        val h = d.hypotheses.single()
        assertEquals("2", h.facts.first { it.label == "Idea version" }.value)
        assertTrue(h.history.isNotEmpty())
        val p = d.proposals.single()
        assertEquals("approved", p.status)
        assertNotNull(p.workflowRunId)
        assertEquals(1, d.sessions.size)
    }

    @Test
    fun aProposalWithoutASourcedCostSaysUnknown() {
        val p = proposalView(fixture<ProposalDto>("proposal.json"))
        assertEquals("unknown", p.providerCost)
        assertEquals("awaiting_approval", p.status)
        assertNotNull(p.hash)
        assertTrue(p.lists.any { it.first == "Negative controls" && it.second.isNotEmpty() })
        assertTrue(p.facts.any { it.label == "Holdout" })
    }

    @Test
    fun aSessionKeepsEveryRoleItsModelUseAndTheMajorityCaveat() {
        val s = session(fixture<LabSessionDto>("session.json"))
        assertTrue(s.finished)
        assertEquals(22, s.contributions.size)
        val used = s.contributions.mapNotNull { it.model }.filter { it.status == "executed" }
        assertTrue(used.isNotEmpty())
        assertTrue(used.all { u -> u.consulted.any { "anthropic/claude-test" in it } })
        assertTrue(s.contributions.all { it.governance.isNotEmpty() })
        assertTrue(s.synthesis.any { it.label == "A majority is not proof" })
        assertEquals("completed", s.runStatus)
    }

    @Test
    fun providersAreLabelledMockedAndUnsourcedPricesAreUnknown() {
        val ov = providerOverview(fixture<ProvidersDto>("providers.json"))
        val a = ov.providers.first { it.id == "anthropic" }
        assertTrue(a.lastTest!!.endsWith("MOCKED"))
        val models = a.models.associateBy { it.modelId }
        assertTrue("vendor pricing page" in models.getValue("claude-test").price)
        assertEquals("unknown (no sourced price)", models.getValue("claude-two").price)
        val g = ov.providers.first { it.id == "gemini" }
        assertFalse(g.configured)
        assertNotNull(g.blocker)
        assertTrue(ov.strategies.isNotEmpty())
    }

    @Test
    fun rolesAndRoutesComeFromTheBackendAsReturned() {
        val roles = fixture<LabAgentsDto>("agents.json").roles.map(::role)
        assertEquals(22, roles.size)
        assertTrue(roles.none { it.governance == "unknown" })
        assertTrue(roles.all { "orders.place" in it.forbidden })
        val r = routeView(fixture<LabRouteDto>("route.json"))
        assertEquals("anthropic/claude-test", r.selected)
        assertEquals("unknown", r.rows.first { it.model == "claude-two" }.cost)
        assertEquals(listOf("anthropic/claude-test", "anthropic/claude-two"), r.fallback)
    }
}

package ai.thanos.core.network

import kotlinx.serialization.encodeToString
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import retrofit2.http.GET
import retrofit2.http.POST
import retrofit2.http.PUT

// The bodies in src/test/resources/infinity/idealab are unedited responses of
// the M12 backend (backend/app/api/v1/idealab.py) captured from the chain in
// tests/test_infinity_m12_api.py: a synthetic GARCH dataset, one idea driven
// to an approved proposal, a council review run in the workflow worker. The
// only provider is Anthropic behind an httpx MockTransport, so every provider
// result here is MOCKED; no real provider was called.
class IdeaLabApiTest {
    private fun body(name: String): String =
        requireNotNull(javaClass.classLoader.getResource("infinity/idealab/$name")) { name }.readText()

    @Test
    fun decodesTheIdeaWithItsVersionsAndEvidenceLevelZero() {
        val idea = infinityJson.decodeFromString<IdeaDto>(body("idea_version.json"))
        assertEquals("human", idea.origin)
        assertEquals("awaiting_review", idea.status)
        assertEquals(2, idea.version)
        assertEquals(listOf(1, 2), idea.versions.map { it.version })
        assertEquals(listOf("instructions"), idea.versions[1].changed)
        assertEquals("narrow", idea.versions[1].note)
        assertEquals(0, idea.evidenceLevel.level)
        assertTrue(idea.verified)
        // The first version's wording is kept as written.
        assertEquals("Large volume bars precede larger next-bar moves", idea.original["title"]!!.jsonPrimitive.content)
        val list = infinityJson.decodeFromString<IdeaListDto>(body("ideas.json"))
        assertEquals(idea.ideaId, list.ideas.single().ideaId)
        assertTrue("ai_suggested" in list.origins)
    }

    @Test
    fun decodesInterpretationCandidatesAndTheFormalHypothesis() {
        val i = infinityJson.decodeFromString<InterpretationResultDto>(body("interpretation.json")).interpretation
        assertTrue(i.magnitudeOnly)
        assertNull(i.direction)
        assertEquals(1, i.datasets.size)
        val c = infinityJson.decodeFromString<CandidatesDto>(body("candidates.json")).candidates
        // Only the categories that fit this idea are proposed; all three are testable now.
        assertEquals(listOf("magnitude", "volatility", "regime"), c.map { it.category })
        assertTrue(c.all { it.testableNow && it.notTestableReason == null })
        val mag = c.first { it.category == "magnitude" }
        assertTrue(mag.why.isNotBlank() && mag.falsifies.isNotBlank())
        val h = infinityJson.decodeFromString<HypothesisCreatedDto>(body("formalized.json"))
        val spec = h.hypothesis["specification"]!!.jsonObject
        assertEquals(2, spec["idea_version"]!!.jsonPrimitive.content.toInt())
        assertTrue(h.recordId.startsWith("kr_"))
    }

    @Test
    fun decodesProposalsAwaitingAndAfterApproval() {
        val p = infinityJson.decodeFromString<ProposalDto>(body("proposal.json"))
        assertEquals("awaiting_approval", p.status)
        assertEquals("unknown", p.providerCost)
        assertNull(p.providerCostUsd)
        assertNotNull(p.proposalHash)
        assertTrue(p.requiresHumanApproval)
        assertNull(p.workflowRunId)
        val a = infinityJson.decodeFromString<ProposalDto>(body("proposal_approved.json"))
        assertEquals("approved", a.status)
        assertEquals(p.proposalHash, a.proposalHash)
        assertNotNull(a.workflowRunId)
        assertEquals(a.workflowRunId, a.execution?.workflowRunId)
        assertEquals("approve_proposal", a.decisions.last().action)
        val list = infinityJson.decodeFromString<ProposalListDto>(body("proposals.json"))
        assertEquals(p.recordId, list.proposals.single().recordId)
    }

    @Test
    fun decodesACouncilSessionWithGovernanceAndDebate() {
        val started = infinityJson.decodeFromString<ReviewStartedDto>(body("review_started.json"))
        assertTrue(started.created)
        assertEquals(listOf("anthropic"), started.participants.map { it.provider })
        val s = infinityJson.decodeFromString<LabSessionDto>(body("session.json"))
        assertEquals(started.sessionId, s.sessionId)
        assertEquals(22, s.progress.total)
        assertEquals(s.progress.total, s.progress.done)
        assertEquals(22, s.contributions.size)
        assertTrue(s.contributions.all { it.governance.isNotEmpty() })
        assertTrue(s.contributions.sumOf { it.providerCalls } <= s.maxProviderCalls)
        assertEquals("agent_positions", s.debate.first().kind)
        assertEquals("completed", s.execution?.status)
    }

    @Test
    fun decodesTheIdeaDetailAndHistory() {
        val d = infinityJson.decodeFromString<IdeaDetailDto>(body("idea_detail.json"))
        // Approving a proposal does not decide the idea itself.
        assertEquals("awaiting_review", d.idea.status)
        assertEquals(1, d.interpretations.size)
        assertEquals(3, d.candidates.size)
        assertEquals(1, d.hypotheses.size)
        assertEquals("approved", d.proposals.single().status)
        assertEquals(1, d.sessions.size)
        val h = infinityJson.decodeFromString<HistoryListDto>(body("history.json")).history
        assertTrue(h.isNotEmpty() && h.all { it.recordHash.isNotBlank() })
        val sug = infinityJson.decodeFromString<SuggestionsDto>(body("suggestions.json"))
        assertTrue(sug.created.isEmpty())
        assertTrue("never findings" in sug.note)
    }

    @Test
    fun decodesTheTwentyTwoGovernedRoles() {
        val a = infinityJson.decodeFromString<LabAgentsDto>(body("agents.json"))
        assertEquals(22, a.count)
        assertEquals(22, a.roles.size)
        assertTrue(a.roles.all { "orders.place" in it.forbiddenOps && it.governance != null })
    }

    @Test
    fun decodesProvidersWithoutAnyCredential() {
        val raw = body("providers.json")
        assertFalse(raw.contains("sk-ant"))
        val p = infinityJson.decodeFromString<ProvidersDto>(raw)
        val rows = p.providers.associateBy { it.id }
        assertEquals("not_configured", rows.getValue("gemini").status)
        assertNotNull(rows.getValue("gemini").blocker)
        val a = rows.getValue("anthropic")
        assertEquals("anthropic_native", a.adapter)
        assertEquals("live_test_passed", a.status)
        assertTrue(a.lastLiveTest!!.mocked)
        val priced = a.models.first { it.modelId == "claude-test" }
        assertTrue(priced.price!!.source!!.startsWith("vendor pricing page"))
        assertNull(a.models.first { it.modelId == "claude-two" }.price)
        assertEquals(6, p.modes.size)
        val probe = infinityJson.decodeFromString<ProbeDto>(body("probe.json"))
        assertTrue(probe.mocked)
        assertEquals("passed", probe.outcome)
        val d = infinityJson.decodeFromString<DiscoveryDto>(body("discovery.json"))
        assertEquals(mapOf("claude-test" to true, "claude-new" to false), d.models.associate { it.modelId to it.registered })
        val r = infinityJson.decodeFromString<LabRouteDto>(body("route.json"))
        assertEquals("anthropic", r.selected?.provider)
        assertEquals("cost", r.strategy)
        // The unpriced model stays eligible with an unknown cost; nothing is guessed.
        val unpriced = r.candidates.first { it.model == "claude-two" }
        assertEquals("unknown", unpriced.cost)
        assertNull(unpriced.estimatedCostUsd)
    }

    @Test
    fun requestBodiesUseTheBackendFieldNames() {
        val v = infinityJson.encodeToString(VersionRequestBody(2, IdeaFieldsBody(expectedRelationship = "x"), "n"))
        assertEquals("""{"base_version":2,"changes":{"expected_relationship":"x"},"note":"n"}""", v)
        val d = infinityJson.encodeToString(ProposalDecisionBody("approve", true, "h"))
        assertTrue("\"proposal_hash\":\"h\"" in d && "\"confirm\":true" in d)
        val r = infinityJson.encodeToString(ReviewRequestBody(true, listOf(TargetBody("anthropic", "m"))))
        assertEquals("""{"use_providers":true,"participants":[{"provider":"anthropic","model":"m"}]}""", r)
    }

    @Test
    fun everyPathIsRelativeAndNoneNamesLiveExecution() {
        var checked = 0
        IdeaLabApi::class.java.declaredMethods.forEach { m ->
            val path = m.getAnnotation(GET::class.java)?.value ?: m.getAnnotation(POST::class.java)?.value
                ?: m.getAnnotation(PUT::class.java)?.value ?: return@forEach
            assertFalse(path, path.startsWith("/") || path.startsWith("api/"))
            assertFalse(path, Regex("live|order_send|execute_order").containsMatchIn(path))
            checked++
        }
        assertEquals(23, checked)
    }
}

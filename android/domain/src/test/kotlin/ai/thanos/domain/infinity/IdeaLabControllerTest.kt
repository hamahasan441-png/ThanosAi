package ai.thanos.domain.infinity

import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.runBlocking
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

// Explicit test data built in this file, not backend output.
private fun idea(id: String = "id_1", version: Int = 1, status: String = "draft") = Idea(
    id = id, title = "Volume", origin = "human", originDetail = emptyList(), original = emptyList(),
    fields = listOf(Fact("title", "Volume"), Fact("description", "Big volume"), Fact("market", "BTCUSDT"), Fact("domain", "crypto")),
    version = version, versions = emptyList(), status = status, decisions = emptyList(), createdBy = "ada",
    evidenceLevel = "level 0 · untested idea", recordsIntact = true,
)

private fun detail(i: Idea = idea()) = IdeaDetail(i, null, emptyList(), emptyList(), emptyList(), emptyList(), emptyList(), emptyList(), emptyList(), emptyList())

private fun proposal(status: String = "awaiting_approval", hash: String? = "h1", run: String? = null) = ProposalView(
    "kr_p", "id_1", "Volume", status, hash, "q", "r", emptyList(), emptyList(), "unknown", run, run?.let { "queued" }, null,
)

private fun session(done: Int, total: Int = 22, run: String? = "running") =
    SessionView("cs_1", "id_1", 1, done, total, null, false, emptyList(), emptyList(), emptyList(), emptyList(), run, "wfx_r")

private val candidate = Candidate("kr_c", "magnitude", "s", "w", "why", "f", "t", emptyList(), true, null, listOf("magnitude"))

private fun problem(kind: ProblemKind) = InfinityException(Problem(kind, kind.name, "test"))

private class FakeLab : IdeaLabRepository {
    var creates = 0
    var createGate: CompletableDeferred<Idea>? = null
    var lastCreate: Pair<IdeaInput, Boolean>? = null
    var revised: Triple<String, Int, IdeaChanges>? = null
    var revisedNote: String? = null
    val proposalDecisions = mutableListOf<Triple<String, Boolean, String>>()
    var decisionGate: CompletableDeferred<ProposalView>? = null
    var formalized: Pair<Map<String, String>, List<String>>? = null
    var reviews = 0
    val sessionScript = ArrayDeque<Any>()
    var providersError: InfinityException? = null
    var providerCalls = 0

    override suspend fun ideas(status: String?, origin: String?) = emptyList<IdeaRow>()
    override suspend fun create(input: IdeaInput, submit: Boolean): Idea {
        creates++
        lastCreate = input to submit
        return createGate?.await() ?: idea(status = if (submit) "awaiting_review" else "draft")
    }
    override suspend fun detail(ideaId: String) = detail(idea(ideaId))
    override suspend fun revise(ideaId: String, baseVersion: Int, changes: IdeaChanges, note: String): Idea {
        revised = Triple(ideaId, baseVersion, changes)
        revisedNote = note
        return idea(ideaId, baseVersion + 1)
    }
    override suspend fun decide(ideaId: String, action: String, reason: String) = idea(ideaId, status = "accepted")
    override suspend fun interpret(ideaId: String) =
        Interpretation(listOf("volume"), null, true, null, null, null, emptyList(), emptyList(), listOf(Clarification("magnitude", "How large?")), emptyList(), "")
    override suspend fun candidates(ideaId: String) = listOf(candidate)
    override suspend fun formalize(ideaId: String, candidateId: String, answers: Map<String, String>, datasets: List<String>): String {
        formalized = answers to datasets
        return "kr_h"
    }
    override suspend fun startReview(ideaId: String, useProviders: Boolean, participants: List<ModelChoice>): ReviewStart {
        reviews++
        return ReviewStart("cs_1", "wfx_r", "queued", true)
    }
    override suspend fun review(ideaId: String, sessionId: String): SessionView = when (val n = sessionScript.removeFirst()) {
        is InfinityException -> throw n
        else -> n as SessionView
    }
    override suspend fun propose(ideaId: String, hypothesisId: String) = proposal()
    override suspend fun proposals() = listOf(proposal())
    override suspend fun proposal(proposalId: String) = proposal()
    override suspend fun decideProposal(proposalId: String, approve: Boolean, hash: String, reason: String): ProposalView {
        proposalDecisions += Triple(proposalId, approve, hash)
        return decisionGate?.await() ?: proposal(if (approve) "approved" else "rejected", hash, if (approve) "wfx_c" else null)
    }
    override suspend fun suggest(limit: Int) = emptyList<Idea>()
    override suspend fun roles() = emptyList<RoleView>()
    override suspend fun providers(): ProviderOverview {
        providerCalls++
        providersError?.let { throw it }
        return ProviderOverview(emptyList(), emptyList(), listOf("n$providerCalls"), listOf("cost"))
    }
    override suspend fun route(strategy: String, model: String) = RouteView(strategy, null, "none", emptyList(), emptyList(), "unknown", emptyList())
    override suspend fun discover(provider: String) =
        listOf(DiscoveredModel("gemini-2.5-flash", 1_048_576, false), DiscoveredModel("gemini-2.5-pro", null, false))
    var selection = ModelSelection(true, 3, emptyMap(), mapOf("gemini" to null))
    val choices = mutableListOf<Pair<String, List<String>>>()
    override suspend fun modelSelection() = selection
    override suspend fun chooseModels(provider: String, models: List<String>): ModelSelection {
        choices += provider to models
        selection = selection.copy(
            chosen = if (models.isEmpty()) selection.chosen - provider else selection.chosen + (provider to models),
            source = selection.source + (provider to if (models.isEmpty()) null else "selection"),
        )
        return selection
    }
    override suspend fun probe(provider: String, model: String) = "passed · 12 ms · MOCKED"
    override suspend fun datasets() = listOf(DatasetOption("a@1", "BTCUSDT", "H1", 3000))
}

class IdeaLabControllerTest {
    private val repo = FakeLab()
    private val sleeps = mutableListOf<Long>()
    private val c = IdeaLabController(repo, CoroutineScope(SupervisorJob() + Dispatchers.Unconfined), now = { 7L }, sleep = { sleeps += it })

    @Test
    fun anInvalidIdeaIsNotSent() {
        c.save(submit = false)
        assertEquals(0, repo.creates)
        assertEquals(listOf("A title is required.", "A description is required."), c.state.value.draftErrors)
    }

    @Test
    fun aDoubleTapSavesOneIdeaAndNothingIsShownAsSavedBeforeTheBackendAnswers() {
        val gate = CompletableDeferred<Idea>()
        repo.createGate = gate
        c.editDraft { it.copy(title = "Volume", description = "Big volume") }
        c.save(submit = true)
        c.save(submit = true)
        assertEquals(1, repo.creates)
        assertTrue(repo.lastCreate!!.second)
        assertNull(c.state.value.message)
        gate.complete(idea(status = "awaiting_review"))
        val s = c.state.value
        assertTrue(IdeaLabController.ActionSave !in s.busy)
        assertTrue(s.message!!.text.contains("saved by the backend as awaiting_review"))
        assertEquals("", s.draft.title)
    }

    @Test
    fun anEditSendsOnlyTheChangedFieldsAgainstTheLoadedVersion() {
        c.editIdea(detail(idea(version = 3)))
        assertEquals("BTCUSDT", c.state.value.draft.market)
        c.save(submit = false)
        assertNull(repo.revised) // nothing changed: refused before sending
        assertTrue(c.state.value.draftErrors.single().startsWith("Nothing changed"))
        c.editDraft { it.copy(domain = "", instructions = "H1 only") }
        c.save(submit = false, note = "narrow")
        assertEquals(Triple("id_1", 3, IdeaChanges(domain = "", instructions = "H1 only")), repo.revised)
        assertEquals("narrow", repo.revisedNote)
        assertTrue(c.state.value.message!!.text.contains("Version 4 saved; earlier versions are kept"))
        assertNull(c.state.value.editing)
    }

    @Test
    fun formalizingWithAnOpenQuestionIsRefusedAndOnlyNeededAnswersAreSent() {
        c.formalize("id_1", candidate)
        assertNull(repo.formalized)
        assertTrue(c.state.value.formalizeErrors.any { "nothing is assumed" in it })
        c.setAnswer("magnitude", " any detectable effect ")
        c.setAnswer("unrelated", "ignored")
        c.toggleDataset("a@1")
        c.formalize("id_1", candidate)
        assertEquals(mapOf("magnitude" to "any detectable effect") to listOf("a@1"), repo.formalized)
    }

    @Test
    fun approvingSendsTheHashOnceAndSaysFindingsComeOnlyAfterVerification() {
        val gate = CompletableDeferred<ProposalView>()
        repo.decisionGate = gate
        val p = proposal()
        c.decideProposal(p, approve = true)
        c.decideProposal(p, approve = true)
        assertEquals(listOf(Triple("kr_p", true, "h1")), repo.proposalDecisions)
        assertNull(c.state.value.message)
        gate.complete(proposal("approved", "h1", "wfx_c"))
        val s = c.state.value
        assertTrue(s.message!!.text.contains("wfx_c") && s.message!!.text.contains("M9 verifies"))
        assertEquals("approved", s.proposal.data!!.status)
    }

    @Test
    fun aProposalWithoutAHashIsNeverSent() {
        c.decideProposal(proposal(hash = null), approve = true)
        assertTrue(repo.proposalDecisions.isEmpty())
    }

    @Test
    fun aReviewWithProvidersNeedsAChosenModel() {
        c.startReview("id_1", useProviders = true)
        assertEquals(0, repo.reviews)
        assertEquals(Tone.Uncertain, c.state.value.message!!.tone)
        c.toggleParticipant(ModelChoice("anthropic", "m"))
        c.startReview("id_1", useProviders = true)
        assertEquals(1, repo.reviews)
        assertEquals("cs_1", c.state.value.sessionId)
    }

    @Test
    fun theDebateRoomPollsUntilEveryRoleReportedAndBacksOffOnErrors() = runBlocking {
        repo.sessionScript.add(session(1))
        c.openSession("id_1", "cs_1")
        repo.sessionScript.addAll(listOf(session(3), problem(ProblemKind.Offline), session(22, run = "completed")))
        c.watchSession("id_1", "cs_1")
        assertEquals(listOf(IdeaLabController.PollMs, IdeaLabController.PollMs * 2), sleeps)
        assertTrue(c.state.value.session.data!!.finished)
    }

    @Test
    fun watchingStopsWhenAccessIsRefused() = runBlocking {
        repo.sessionScript.addAll(listOf(session(1), problem(ProblemKind.Forbidden)))
        c.openSession("id_1", "cs_1")
        c.watchSession("id_1", "cs_1")
        assertTrue(sleeps.isEmpty())
        assertEquals(ProblemKind.Forbidden, c.state.value.session.problem!!.kind)
        assertEquals(1, c.state.value.session.data!!.done) // the last good data stays
    }

    @Test
    fun aFailedProviderRefreshKeepsTheLastOverview() {
        c.loadProviders()
        assertEquals(listOf("n1"), c.state.value.providers.data!!.notes)
        repo.providersError = problem(ProblemKind.Offline)
        c.probe("anthropic", "m") // a probe refreshes providers afterwards
        val s = c.state.value
        assertEquals(listOf("n1"), s.providers.data!!.notes)
        assertEquals(ProblemKind.Offline, s.providers.problem!!.kind)
        assertTrue(s.message!!.text.contains("MOCKED"))
        assertFalse(s.providers.loading)
    }

    @Test
    fun discoveredModelsAreKeptAndChoosingOneSavesTheWholeList() {
        c.loadSelection()
        c.discover("gemini")
        assertEquals(listOf("gemini-2.5-flash", "gemini-2.5-pro"), c.state.value.discovered["gemini"]!!.map { it.modelId })
        assertTrue(c.state.value.message!!.text.contains("None is used until you choose it"))
        c.useModel("gemini", "gemini-2.5-flash")
        c.useModel("gemini", " gemini-2.5-pro ")
        c.useModel("gemini", "gemini-2.5-pro") // already chosen: nothing is sent
        c.useModel("gemini", "  ")
        assertEquals(listOf("gemini" to listOf("gemini-2.5-flash"), "gemini" to listOf("gemini-2.5-flash", "gemini-2.5-pro")), repo.choices)
        val s = c.state.value
        assertEquals(listOf("gemini-2.5-flash", "gemini-2.5-pro"), s.selection.data!!.chosen["gemini"])
        assertTrue(s.discovered["gemini"]!!.all { it.chosen })
        c.useModel("gemini", "gemini-x")
        c.useModel("gemini", "gemini-y") // the limit (3) is reached: refused here, not sent
        assertEquals(3, repo.choices.size)
        assertTrue(c.state.value.message!!.text.contains("At most 3"))
        c.dropModel("gemini", "gemini-2.5-pro")
        assertEquals(listOf("gemini-2.5-flash", "gemini-x"), repo.choices.last().second)
        assertEquals(listOf("gemini-2.5-flash", "gemini-x"), c.state.value.selection.data!!.chosen["gemini"])
        assertFalse(c.state.value.discovered["gemini"]!!.single { it.modelId == "gemini-2.5-pro" }.chosen)
    }

    @Test
    fun suggestionsAreDescribedAsUntestedIdeas() {
        c.suggest()
        assertTrue(c.state.value.message!!.text.contains("offered nothing"))
    }
}

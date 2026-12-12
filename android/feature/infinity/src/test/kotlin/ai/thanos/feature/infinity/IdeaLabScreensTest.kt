package ai.thanos.feature.infinity

import ai.thanos.core.design.infinity.InfinityTheme
import ai.thanos.domain.infinity.Candidate
import ai.thanos.domain.infinity.Clarification
import ai.thanos.domain.infinity.ContributionView
import ai.thanos.domain.infinity.DatasetOption
import ai.thanos.domain.infinity.DebateView
import ai.thanos.domain.infinity.DiscoveredModel
import ai.thanos.domain.infinity.Fact
import ai.thanos.domain.infinity.Idea
import ai.thanos.domain.infinity.IdeaChanges
import ai.thanos.domain.infinity.IdeaDetail
import ai.thanos.domain.infinity.IdeaInput
import ai.thanos.domain.infinity.IdeaLabController
import ai.thanos.domain.infinity.IdeaLabRepository
import ai.thanos.domain.infinity.IdeaLabState
import ai.thanos.domain.infinity.IdeaRow
import ai.thanos.domain.infinity.IdentityView
import ai.thanos.domain.infinity.InfinityException
import ai.thanos.domain.infinity.Interpretation
import ai.thanos.domain.infinity.ModelChoice
import ai.thanos.domain.infinity.ModelSelection
import ai.thanos.domain.infinity.ModelUse
import ai.thanos.domain.infinity.Problem
import ai.thanos.domain.infinity.ProblemKind
import ai.thanos.domain.infinity.ProposalView
import ai.thanos.domain.infinity.ProviderModelView
import ai.thanos.domain.infinity.ProviderOverview
import ai.thanos.domain.infinity.ProviderView
import ai.thanos.domain.infinity.ReviewStart
import ai.thanos.domain.infinity.RoleView
import ai.thanos.domain.infinity.RouteView
import ai.thanos.domain.infinity.Section
import ai.thanos.domain.infinity.SessionView
import ai.thanos.domain.infinity.Target
import androidx.compose.runtime.Composable
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.ui.semantics.SemanticsProperties
import androidx.compose.ui.semantics.getOrNull
import androidx.compose.ui.test.assertCountEquals
import androidx.compose.ui.test.assertIsEnabled
import androidx.compose.ui.test.assertIsNotEnabled
import androidx.compose.ui.test.hasClickAction
import androidx.compose.ui.test.hasScrollToIndexAction
import androidx.compose.ui.test.hasSetTextAction
import androidx.compose.ui.test.hasTestTag
import androidx.compose.ui.test.hasText
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onAllNodesWithTag
import androidx.compose.ui.test.onAllNodesWithText
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performScrollToNode
import androidx.compose.ui.test.performTextInput
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config

// Explicit test data built in this file, not backend output.
private fun labIdea(status: String = "awaiting_review") = Idea(
    "id_1", "Volume precedes range", "human", emptyList(), listOf(Fact("title", "Volume precedes range")),
    listOf(Fact("title", "Volume precedes range"), Fact("description", "Big volume")), 2, emptyList(), status, emptyList(),
    "ada", "level 0 · untested idea", true,
)

private fun labProposal(status: String = "awaiting_approval") = ProposalView(
    "kr_p", "id_1", "Volume precedes range", status, "hash-1", "Does volume inform the next range?", "rationale",
    listOf(Fact("Holdout", "registered, untouched")), listOf("Negative controls" to listOf("shuffled volume")), "unknown",
    if (status == "approved") "wfx_c" else null, if (status == "approved") "queued" else null, null,
)

class FakeLabRepo : IdeaLabRepository {
    var creates = 0
    var createGate: CompletableDeferred<Unit>? = null
    val decisions = mutableListOf<Boolean>()
    val probes = mutableListOf<String>()
    var providersError: InfinityException? = null
    var formalizeCalls = 0

    override suspend fun ideas(status: String?, origin: String?) =
        listOf(IdeaRow("id_1", "Volume precedes range", "human", "awaiting_review", 2, "BTCUSDT", "H1", "ada", 1.0),
            IdeaRow("id_2", "Graph question", "ai_suggested", "draft", 1, null, null, "system", 1.0))
            .filter { origin == null || it.origin == origin }
    override suspend fun create(input: IdeaInput, submit: Boolean): Idea {
        creates++
        createGate?.await()
        return labIdea(if (submit) "awaiting_review" else "draft")
    }
    override suspend fun detail(ideaId: String) = IdeaDetail(
        labIdea(),
        Interpretation(listOf("volume", "range"), null, true, "BTCUSDT", "H1", null, emptyList(), listOf("btc@1"),
            listOf(Clarification("magnitude", "How large must the effect be?")), emptyList(), "magnitude only"),
        listOf(
            Candidate("kr_c", "magnitude", "Volume carries information about the next range", "Volume precedes range", "why",
                "no MI beyond the shift null", "permutation MI", listOf("volatility clustering"), true, null, listOf("magnitude")),
            Candidate("kr_l", "liquidity", "Thin books amplify moves", "Volume precedes range", "why", "f", "t", emptyList(),
                false, "no order-book data is stored", emptyList()),
        ),
        emptyList(), listOf(labProposal()), listOf("cs_1 · version 2 · 22/22"), emptyList(), emptyList(), emptyList(), emptyList(),
    )
    override suspend fun revise(ideaId: String, baseVersion: Int, changes: IdeaChanges, note: String) = labIdea()
    override suspend fun decide(ideaId: String, action: String, reason: String) = labIdea("archived")
    override suspend fun interpret(ideaId: String) = detail(ideaId).interpretation!!
    override suspend fun candidates(ideaId: String) = detail(ideaId).candidates
    override suspend fun formalize(ideaId: String, candidateId: String, answers: Map<String, String>, datasets: List<String>): String {
        formalizeCalls++
        return "kr_h"
    }
    override suspend fun startReview(ideaId: String, useProviders: Boolean, participants: List<ModelChoice>) = ReviewStart("cs_1", "wfx_r", "queued", true)
    override suspend fun review(ideaId: String, sessionId: String) = SessionView(
        sessionId, ideaId, 2, 22, 22, null, true, listOf("anthropic/claude-test"),
        listOf(ContributionView("skeptic", "infinity.skeptic", "1", "oppose", listOf("sample too short"), listOf("regime dependence"),
            ModelUse("executed", "independent", null, listOf("A · anthropic/claude-test"), listOf("B · gemini/g · not_executed · not configured"), emptyList()),
            1, 0, emptyList(), listOf("model.call: allow"))),
        listOf(DebateView(1, "agent positions", listOf("skeptic: oppose"), listOf("majority is not proof"))),
        listOf(Fact("A majority is not proof", "true")), "completed", "wfx_r",
    )
    override suspend fun propose(ideaId: String, hypothesisId: String) = labProposal()
    override suspend fun proposals() = listOf(labProposal())
    override suspend fun proposal(proposalId: String) = labProposal()
    override suspend fun decideProposal(proposalId: String, approve: Boolean, hash: String, reason: String): ProposalView {
        decisions += approve
        return labProposal(if (approve) "approved" else "rejected")
    }
    override suspend fun suggest(limit: Int) = emptyList<Idea>()
    override suspend fun roles() = listOf(RoleView("infinity.skeptic", "Skeptic", "Looks for reasons it is wrong", "1",
        listOf("graph.read"), listOf("orders.place", "holdout.read"), emptyList(), emptyList(), true, listOf(Fact("Calls per day", "20")),
        "phase14 · policy v0"))
    override suspend fun providers(): ProviderOverview {
        providersError?.let { throw it }
        return ProviderOverview(
            listOf(
                ProviderView("anthropic", "anthropic_native", true, "configured_not_live_tested", null, "passed · claude-test · MOCKED",
                    "unknown", "closed", credential = "set", modelSource = "selection", discoverable = true, models = listOf(
                        ProviderModelView("claude-test", "operator_declared", listOf(Fact("Context window", "unknown")),
                            "3 / 15 USD per million tokens · vendor pricing page (retrieved 2026-12-01)", null),
                        ProviderModelView("claude-two", "unknown", emptyList(), "unknown (no sourced price)", null),
                    )),
                ProviderView("gemini", null, false, "not_configured", "add its API key", null, "not_configured", null, emptyList(),
                    credential = "missing"),
            ),
            emptyList(), listOf("capabilities are operator-declared or unknown"), listOf("cost", "pinned"),
        )
    }
    override suspend fun route(strategy: String, model: String) = RouteView(strategy, "anthropic/claude-test", "lowest known cost", emptyList(), emptyList(), "unknown", emptyList())
    override suspend fun discover(provider: String) = listOf(DiscoveredModel("claude-new", 200_000, false))
    val choices = mutableListOf<Pair<String, List<String>>>()
    override suspend fun modelSelection() = ModelSelection(true, 20, mapOf("anthropic" to listOf("claude-test")),
        mapOf("anthropic" to "selection", "gemini" to null))
    override suspend fun chooseModels(provider: String, models: List<String>): ModelSelection {
        choices += provider to models
        return ModelSelection(true, 20, mapOf(provider to models), mapOf(provider to "selection"))
    }
    override suspend fun probe(provider: String, model: String): String {
        probes += "$provider/$model"
        return "passed · MOCKED"
    }
    override suspend fun datasets() = listOf(DatasetOption("btc@1", "BTCUSDT", "H1", 20000))
}

@RunWith(RobolectricTestRunner::class)
@Config(sdk = [34], qualifiers = "w411dp-h2400dp")
class IdeaLabScreensTest {
    @get:Rule
    val rule = createComposeRule()

    private val repo = FakeLabRepo()
    private val c = IdeaLabController(repo, CoroutineScope(Dispatchers.Unconfined))
    private val opened = mutableListOf<Target>()
    private val ideas = mutableListOf<String>()
    private val nav = IdeaLabNav(InfinityNav({}, { opened += it }, {}), { ideas += it }, {}, { _, _ -> })
    private val identity = Section(IdentityView("ada", "researcher", canWriteResearch = true, canControlWorkflows = true))

    private fun show(content: @Composable (IdeaLabState) -> Unit) = rule.setContent {
        val s by c.state.collectAsState()
        InfinityTheme { content(s) }
    }

    private fun scrollTo(text: String) =
        rule.onNode(hasScrollToIndexAction()).performScrollToNode(hasText(text, substring = true))

    private fun scrollToTag(tag: String) = rule.onNode(hasScrollToIndexAction()).performScrollToNode(hasTestTag(tag))

    @Test
    fun the_idea_lab_is_a_section_and_lists_ideas_by_origin() {
        show { IdeasScreen(it, identity, c, nav) }
        rule.onNodeWithTag("section-Ideas").assertExists()
        rule.onNodeWithTag("section-Providers").assertExists()
        rule.onNodeWithText("Volume precedes range").assertExists()
        // The origin filter chip and the badge on the AI-suggested idea.
        rule.onAllNodesWithText("AI-suggested (untested)").assertCountEquals(2)
        rule.onNodeWithText("Volume precedes range").performClick()
        assertEquals(listOf("id_1"), ideas)
        rule.onNodeWithText("An idea, a hypothesis candidate or an agent's opinion is not evidence", substring = true).assertExists()
    }

    @Test
    fun an_idea_without_title_and_description_is_never_sent() {
        show { IdeasScreen(it, identity, c, nav) }
        rule.onNodeWithTag("tab-New idea").performClick()
        scrollToTag("save-draft")
        rule.onNodeWithTag("save-draft").performClick()
        scrollTo("A title is required.")
        rule.onNodeWithText("A description is required.").assertExists()
        assertEquals(0, repo.creates)
    }

    @Test
    fun double_tap_saves_one_idea_and_claims_nothing_before_the_backend_answers() {
        repo.createGate = CompletableDeferred()
        show { IdeasScreen(it, identity, c, nav) }
        rule.onNodeWithTag("tab-New idea").performClick()
        rule.onNodeWithTag("idea-title").performTextInput("Volume precedes range")
        rule.onNodeWithTag("idea-description").performTextInput("Big volume, bigger next range")
        scrollToTag("save-draft")
        rule.onNodeWithTag("save-draft").performClick()
        rule.onNodeWithTag("save-draft").assertIsNotEnabled()
        c.save(submit = false)
        assertEquals(1, repo.creates)
        rule.onAllNodesWithText("saved by the backend", substring = true).assertCountEquals(0)
        repo.createGate!!.complete(Unit)
        rule.waitForIdle()
        rule.onNodeWithText("Idea saved by the backend as draft", substring = true).assertExists()
    }

    @Test
    fun the_studio_asks_instead_of_guessing_and_shows_untestable_candidates() {
        show { IdeaScreen("id_1", it, identity, c, nav) }
        rule.onNodeWithTag("tab-Studio").performClick()
        scrollTo("magnitude only (no direction)")
        scrollTo("Not testable by the current engines: no order-book data is stored.")
        scrollToTag("formalize-kr_c")
        rule.onNodeWithTag("formalize-kr_c").performClick()
        scrollTo("nothing is assumed for you")
        assertEquals(0, repo.formalizeCalls)
        scrollToTag("cand-answer-magnitude")
        rule.onNodeWithTag("cand-answer-magnitude").performTextInput("any effect the permutation test detects")
        scrollTo("BTCUSDT H1 · 20000 rows")
        rule.onNodeWithText("BTCUSDT H1 · 20000 rows").performClick()
        scrollToTag("formalize-kr_c")
        rule.onNodeWithTag("formalize-kr_c").performClick()
        assertEquals(1, repo.formalizeCalls)
    }

    @Test
    fun approving_a_proposal_needs_confirmation_and_shows_unknown_cost() {
        show { ProposalScreen("kr_p", it, identity, c, nav) }
        scrollTo("Provider cost")
        rule.onNodeWithText("unknown").assertExists()
        scrollToTag("approve-proposal")
        rule.onNodeWithTag("approve-proposal").performClick()
        rule.onNodeWithText("Approve and start research?").assertExists()
        assertTrue(repo.decisions.isEmpty())
        rule.onNodeWithText("Keep").performClick()
        assertTrue(repo.decisions.isEmpty())
        rule.onNodeWithTag("approve-proposal").performClick()
        rule.onNodeWithText("Approve and start").performClick()
        assertEquals(listOf(true), repo.decisions)
        rule.onNodeWithText("Workflow run wfx_c is queued", substring = true).assertExists()
    }

    @Test
    fun the_debate_room_shows_positions_model_use_and_the_majority_caveat() {
        show { DebateScreen("id_1", "cs_1", it, identity, c, nav) }
        rule.onNodeWithText("Positions are opinions", substring = true).assertExists()
        scrollTo("Synthesis")
        rule.onNodeWithText("A majority is not proof").assertExists()
        scrollTo("oppose")
        scrollTo("B · gemini/g · not_executed · not configured")
        scrollTo("model.call: allow")
    }

    @Test
    fun providers_show_no_online_claim_and_no_unsourced_price() {
        show { ProvidersScreen(it, identity, c, nav.base) }
        rule.onNodeWithText("configured not live tested").assertExists()
        rule.onNodeWithText("passed · claude-test · MOCKED", substring = true).assertExists()
        scrollTo("unknown (no sourced price)")
        scrollTo("vendor pricing page (retrieved 2026-12-01)")
        scrollTo("Blocker: add its API key")
        rule.onAllNodesWithText("online", substring = true, ignoreCase = true).fetchSemanticsNodes()
            .forEach { n -> assertTrue(n.config.getOrNull(SemanticsProperties.Text)!!.joinToString().contains("not an online indicator")) }
    }

    @Test
    fun a_probe_needs_confirmation_because_the_provider_may_bill_it() {
        show { ProvidersScreen(it, identity, c, nav.base) }
        scrollToTag("probe-anthropic-claude-test")
        rule.onNodeWithTag("probe-anthropic-claude-test").performClick()
        rule.onNodeWithText("Probe anthropic/claude-test?").assertExists()
        assertTrue(repo.probes.isEmpty())
        rule.onNodeWithText("Send probe").performClick()
        assertEquals(listOf("anthropic/claude-test"), repo.probes)
    }

    @Test
    fun a_discovered_model_is_chosen_with_use_and_a_typed_id_with_add() {
        show { ProvidersScreen(it, identity, c, nav.base) }
        scrollToTag("discover-anthropic")
        rule.onNodeWithTag("discover-anthropic").performClick()
        scrollToTag("use-anthropic-claude-new")
        rule.onNodeWithTag("use-anthropic-claude-new").performClick()
        assertEquals(listOf("anthropic" to listOf("claude-test", "claude-new")), repo.choices)
        scrollToTag("model-id-anthropic")
        rule.onNodeWithTag("model-id-anthropic").performTextInput("claude-typed")
        rule.onNodeWithTag("add-model-anthropic").performClick()
        assertEquals(listOf("claude-test", "claude-new", "claude-typed"), repo.choices.last().second)
        scrollToTag("drop-anthropic-claude-test")
        rule.onNodeWithTag("drop-anthropic-claude-test").performClick()
        assertEquals(listOf("claude-new", "claude-typed"), repo.choices.last().second)
        // No key: no Discover and no choice panel.
        rule.onAllNodesWithTag("discover-gemini").assertCountEquals(0)
        rule.onAllNodesWithTag("model-id-gemini").assertCountEquals(0)
    }

    @Test
    fun a_backend_error_is_shown_with_its_reason() {
        repo.providersError = InfinityException(Problem(ProblemKind.Forbidden, "Not allowed", "role lacks system:read"))
        show { ProvidersScreen(it, identity, c, nav.base) }
        rule.onNodeWithText("Not allowed").assertExists()
        rule.onNodeWithText("role lacks system:read", substring = true).assertExists()
    }

    @Test
    fun a_role_without_research_write_cannot_save() {
        val observer = Section(IdentityView("obs", "observer", canWriteResearch = false, canControlWorkflows = false))
        show { IdeasScreen(it, observer, c, nav) }
        rule.onNodeWithTag("tab-New idea").performClick()
        scrollToTag("save-draft")
        rule.onNodeWithTag("save-draft").assertIsNotEnabled()
        rule.onNodeWithText("no research:write permission", substring = true).assertExists()
    }

    @Test
    fun council_roles_list_their_prohibitions() {
        show { IdeasScreen(it, identity, c, nav) }
        rule.onNodeWithTag("tab-Council").performClick()
        scrollTo("Skeptic")
        scrollTo("Forbidden: orders.place, holdout.read")
    }

    @Test
    fun clickable_elements_have_48dp_targets() {
        show { IdeaScreen("id_1", it, identity, c, nav) }
        val min = with(rule.density) { 47.5.dp.toPx() }
        val small = rule.onAllNodes(hasClickAction()).fetchSemanticsNodes().filter { it.size.height < min }
            .map { it.config.getOrNull(SemanticsProperties.Text)?.joinToString() ?: it.config.toString() }
        assertTrue("targets under 48 dp: $small", small.isEmpty())
        rule.onNodeWithTag("decide-accept").assertIsEnabled()
        rule.onNode(hasSetTextAction() and hasTestTag("decision-reason")).assertExists()
    }
}

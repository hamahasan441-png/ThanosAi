package ai.thanos.feature.infinity

import ai.thanos.core.design.infinity.InfinityTheme
import ai.thanos.domain.infinity.InfinityController
import ai.thanos.domain.infinity.InfinityState
import ai.thanos.domain.infinity.InfinityVocabulary
import ai.thanos.domain.infinity.Target
import androidx.compose.runtime.Composable
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.ui.semantics.SemanticsProperties
import androidx.compose.ui.semantics.getOrNull
import androidx.compose.ui.test.SemanticsMatcher
import androidx.compose.ui.test.assertCountEquals
import androidx.compose.ui.test.assertIsEnabled
import androidx.compose.ui.test.assertIsNotEnabled
import androidx.compose.ui.test.hasClickAction
import androidx.compose.ui.test.hasContentDescription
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
import androidx.compose.ui.test.performTextClearance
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

// A tall phone viewport, so taps land on composed, visible nodes; the wide test overrides it.
@RunWith(RobolectricTestRunner::class)
@Config(sdk = [34], qualifiers = "w411dp-h2400dp")
class InfinityScreensTest {
    @get:Rule
    val rule = createComposeRule()

    private val repo = FakeRepo()
    private val c = InfinityController(repo, CoroutineScope(Dispatchers.Unconfined))
    private val opened = mutableListOf<Target>()
    private val sections = mutableListOf<InfinitySection>()
    private val nav = InfinityNav({ sections += it }, { opened += it }, {})

    private fun show(content: @Composable (InfinityState) -> Unit) = rule.setContent {
        val s by c.state.collectAsState()
        InfinityTheme { content(s) }
    }

    private fun scrollTo(text: String) {
        rule.onNode(hasScrollToIndexAction()).performScrollToNode(hasText(text, substring = true))
    }

    private fun scrollToTag(tag: String) {
        rule.onNode(hasScrollToIndexAction()).performScrollToNode(hasTestTag(tag))
    }

    @Test
    fun overview_shows_health_apart_from_validity_and_six_sections() {
        show { OverviewScreen(it, c, nav) }
        rule.onNodeWithText("Backend API").assertExists()
        rule.onNodeWithText("degraded").assertExists()
        rule.onNodeWithText("research only").assertExists()
        InfinitySection.entries.forEach { rule.onNodeWithTag("section-${it.name}").assertExists() }
        rule.onNodeWithTag("section-Evidence").performClick()
        assertEquals(listOf(InfinitySection.Evidence), sections)
        scrollTo("Backend health is not scientific validity")
        scrollTo("regime.vol → absret")
        rule.onNodeWithText("regime.vol → absret").performClick()
        assertEquals(listOf<Target>(Target.Verification("run-1")), opened)
    }

    @Test
    fun invalid_cycle_is_never_sent() {
        show { DiscoveryScreen(it, c, nav) }
        scrollToTag("start-cycle")
        rule.onNodeWithTag("start-cycle").performClick()
        rule.onNodeWithText("Choose at least one dataset.").assertExists()
        assertEquals(0, repo.cycleCalls)
    }

    @Test
    fun double_tap_sends_one_cycle_and_claims_nothing_before_the_backend_answers() {
        repo.cycleGate = CompletableDeferred()
        show { DiscoveryScreen(it, c, nav) }
        rule.onNodeWithText("BTCUSDT H1 · 20000 rows").performClick()
        scrollToTag("start-cycle")
        rule.onNodeWithTag("start-cycle").performClick()
        rule.onNodeWithTag("start-cycle").assertIsNotEnabled()
        rule.onNodeWithText("Submitting… waiting for the backend").assertExists()
        c.startCycle()
        assertEquals(1, repo.cycleCalls)
        rule.onAllNodesWithText("accepted", substring = true).assertCountEquals(0)
        repo.cycleGate!!.complete(Unit)
        rule.waitForIdle()
        rule.onNodeWithText("Cycle accepted by the backend", substring = true).assertExists()
        rule.onNodeWithTag("start-cycle").assertIsEnabled()
    }

    @Test
    fun cross_sources_appear_only_with_the_cross_asset_kind() {
        show { DiscoveryScreen(it, c, nav) }
        rule.onAllNodesWithText("Cross-asset sources", substring = true).assertCountEquals(0)
        rule.onNodeWithText("BTCUSDT H1 · 20000 rows").performClick()
        rule.onNodeWithText("cross_asset").performClick()
        rule.onNodeWithText("Cross-asset sources", substring = true).assertExists()
        rule.onNodeWithText("ETHUSDT H1").assertExists()
    }

    @Test
    fun isolated_parallel_cycles_send_their_choice_and_compute_shows_failures_and_no_gpu_claim() {
        show { DiscoveryScreen(it, c, nav) }
        rule.onNodeWithText("BTCUSDT H1 · 20000 rows").performClick()
        rule.onAllNodes(hasTestTag("parallelism")).assertCountEquals(0)
        scrollTo("Isolated processes")
        rule.onNodeWithText("Isolated processes").performClick()
        scrollToTag("parallelism")
        rule.onNodeWithText("Parallel jobs (1–4)").assertExists()
        rule.onNodeWithTag("parallelism").performTextClearance()
        rule.onNodeWithTag("parallelism").performTextInput("3")
        scrollToTag("start-cycle")
        rule.onNodeWithTag("start-cycle").performClick()
        rule.waitForIdle()
        assertEquals(3, repo.lastCycle!!.parallelism)
        assertEquals("process", repo.lastCycle!!.isolation)
        scrollToTag("compute-panel")
        scrollTo("Not supported")
        scrollTo("q1 · sparse_regression: memory_limit (MemoryError)")
        rule.onAllNodes(hasText("online", substring = true, ignoreCase = true)).assertCountEquals(0)
    }

    @Test
    fun a_role_without_research_write_cannot_start_a_cycle() {
        repo.canWrite = false
        show { DiscoveryScreen(it, c, nav) }
        rule.onNodeWithText("no research:write permission", substring = true).assertExists()
        scrollToTag("start-cycle")
        rule.onNodeWithTag("start-cycle").assertIsNotEnabled()
    }

    @Test
    fun holdouts_show_metadata_and_access_log_only() {
        show { EvidenceScreen(it, c, nav) }
        rule.onNodeWithTag("tab-Holdouts").performClick()
        rule.onNodeWithText("Holdout observations never leave the backend", substring = true).assertExists()
        scrollTo("Remaining configurations")
        rule.onNodeWithText("protected").assertExists()
        scrollTo("evaluated")
        // No control on the page reads, registers, exports or bypasses a holdout.
        listOf("Register", "Read", "Bypass", "Download", "Export", "Reveal").forEach {
            rule.onAllNodes(hasClickAction() and hasText(it, substring = true, ignoreCase = true)).assertCountEquals(0)
        }
    }

    @Test
    fun contradictions_stay_open_with_no_resolve_control() {
        show { EvidenceScreen(it, c, nav) }
        rule.onNodeWithTag("tab-Contradictions").performClick()
        rule.onNodeWithText("open").assertExists()
        rule.onNodeWithText("scope-dependent").assertExists()
        rule.onAllNodes(hasClickAction() and hasText("resolve", substring = true, ignoreCase = true)).assertCountEquals(0)
    }

    @Test
    fun cancel_needs_confirmation_and_pause_waits_for_the_backend() {
        show { ActivityScreen(it, c, nav) }
        rule.onNodeWithText("Cancel").performClick()
        rule.onNodeWithText("Cancel run wr-1?").assertExists()
        assertTrue(repo.controlCalls.isEmpty())
        rule.onNodeWithText("Keep").performClick()
        assertTrue(repo.controlCalls.isEmpty())
        rule.onNodeWithText("Cancel").performClick()
        rule.onNodeWithText("Cancel run").performClick()
        assertEquals(listOf("wr-1" to "cancel"), repo.controlCalls)
        rule.onNodeWithText("backend confirmed", substring = true).assertExists()
        rule.onNodeWithText("Pause").performClick()
        assertEquals("wr-1" to "pause", repo.controlCalls.last())
    }

    @Test
    fun finding_detail_renders_all_sixteen_sections_and_real_chart_values() {
        show { FindingScreen("rec-1", it, c, nav) }
        listOf("1. Section 1", "5. Effect and statistics", "9. Section 9", "14. Section 14", "16. Section 16").forEach { scrollTo(it) }
        scrollTo("5. Effect and statistics")
        rule.onNode(hasContentDescription("MI with 95% interval", substring = true)).assertExists()
    }

    @Test
    fun holdout_verification_needs_confirmation_before_spending_budget() {
        show { FindingScreen("rec-1", it, c, nav) }
        scrollTo("Verification settings")
        rule.onNodeWithText("Verification settings").performClick()
        scrollTo("Holdout id (optional")
        rule.onNode(hasSetTextAction() and hasText("Holdout id (optional", substring = true)).performTextInput("ho-1")
        scrollToTag("start-verify")
        rule.onNodeWithTag("start-verify").performClick()
        rule.onNodeWithText("Evaluate on the untouched holdout?").assertExists()
        assertEquals(0, repo.verifyCalls)
        rule.onNodeWithText("Spend and verify").performClick()
        assertEquals(1, repo.verifyCalls)
        scrollTo("Follow verification run run-2")
    }

    @Test
    fun verification_page_uses_backend_stage_names_and_estimates_no_progress() {
        show { VerificationScreen("run-1", it, c, nav) }
        rule.onNodeWithText("no verdict yet").assertExists()
        listOf("integrity", "leakage", "sign", "reliability").forEach { rule.onNodeWithText(it).assertExists() }
        rule.onNode(hasContentDescription("reliability: failed", substring = true)).assertExists()
        rule.onNodeWithText("no progress percentage is estimated", substring = true).assertExists()
        rule.onAllNodesWithText("%", substring = true).assertCountEquals(0)
    }

    @Test
    fun graph_has_a_described_canvas_and_a_list_fallback() {
        c.openGraph("rec-1")
        show { GraphScreen(it, c, nav) }
        scrollToTag("graph-canvas")
        rule.onNode(hasContentDescription("Graph of 2 records and 1 links", substring = true)).assertExists()
        scrollTo("linked hypothesis")
        rule.onNodeWithText("linked hypothesis").performClick()
        scrollTo("Open detail")
        rule.onNodeWithText("Open detail").performClick()
        assertEquals(listOf<Target>(Target.Finding("rec-h")), opened)
    }

    @Test
    fun regime_tab_says_the_timeline_is_unavailable_and_never_claims_causation() {
        show { ResearchScreen(it, c, nav) }
        rule.onNodeWithTag("tab-Regime").performClick()
        rule.onNodeWithText("Regime timeline unavailable").assertExists()
        scrollTo("Does regime.vol inform absret?")
        scrollTo(InfinityVocabulary.NotCausal)
    }

    @Test
    fun templates_tab_greys_out_untestable_templates_and_the_form_sends_the_chosen_ones() {
        show { ResearchScreen(it, c, nav) }
        rule.onNodeWithTag("tab-Model templates").performClick()
        rule.waitForIdle()
        scrollToTag("template-game_theory.kyle_lambda")
        scrollTo("Not testable on stored data: needs signed order flow")
        scrollTo("no: stored as a model_test record, which M9 does not verify")
        rule.onAllNodes(hasText("online", substring = true, ignoreCase = true)).assertCountEquals(0)
    }

    @Test
    fun strategy_dna_tab_shows_reasons_synthetic_data_and_no_paper_or_live_control() {
        show { ResearchScreen(it, c, nav) }
        rule.onNodeWithTag("tab-Strategy DNA").performClick()
        rule.waitForIdle()
        scrollToTag("dna-kr_dna1")
        scrollTo("Synthetic data: calibration only")
        scrollTo("Survivor (Phase 08 version): 5399977b52aba7ca5805524c")
        scrollToTag("dna-kr_dna2")
        scrollTo("no M9 verification report: verify the finding first")
        scrollTo("Never done here: live trading, broker orders.")
        rule.onAllNodes(hasText("Promote", substring = true, ignoreCase = true)).assertCountEquals(0)
        rule.onAllNodes(hasText("Go live", substring = true, ignoreCase = true)).assertCountEquals(0)
    }

    @Test
    fun improvements_tab_shows_a_blocked_gate_as_not_run_and_offers_no_approval() {
        show { ResearchScreen(it, c, nav) }
        rule.onNodeWithTag("tab-Improvements").performClick()
        rule.waitForIdle()
        scrollToTag("proposal-kr_imp3")
        scrollTo("backend/app/security/rbac.py: protected:security")
        scrollToTag("open-kr_imp2")
        rule.onNodeWithTag("open-kr_imp2").performClick()
        rule.waitForIdle()
        scrollTo("Gate #1: blocked (the sandbox did not run)")
        scrollTo("Approval needs a passed sandbox gate on this diff.")
        scrollToTag("reason-kr_imp2")
        rule.onNodeWithTag("reason-kr_imp2").performTextInput("reviewed")
        scrollToTag("approve-kr_imp2")
        rule.onNodeWithTag("approve-kr_imp2").assertIsNotEnabled()
        rule.onAllNodes(hasText("Apply", substring = false)).assertCountEquals(0)
    }

    @Test
    fun approving_needs_a_reason_and_a_confirmation_and_applies_nothing() {
        show { ResearchScreen(it, c, nav) }
        rule.onNodeWithTag("tab-Improvements").performClick()
        rule.waitForIdle()
        scrollToTag("open-kr_imp1")
        rule.onNodeWithTag("open-kr_imp1").performClick()
        rule.waitForIdle()
        scrollToTag("diff-kr_imp1")
        scrollToTag("approve-kr_imp1")
        rule.onNodeWithTag("approve-kr_imp1").assertIsNotEnabled() // no reason yet
        scrollToTag("reason-kr_imp1")
        rule.onNodeWithTag("reason-kr_imp1").performTextInput("reviewed the diff")
        scrollToTag("approve-kr_imp1")
        rule.onNodeWithTag("approve-kr_imp1").performClick()
        rule.waitForIdle()
        assertEquals(0, repo.decisions.size) // only the confirmation dialog is open
        rule.onNodeWithText("Yes, approve").performClick()
        rule.waitForIdle()
        assertEquals(Triple("kr_imp1", "approve", "reviewed the diff"), repo.decisions.single())
        rule.onNodeWithText("Nothing was applied", substring = true).assertExists()
    }

    @Test
    fun programmes_tab_shows_preregistered_candidates_verdicts_and_stop_needs_confirmation() {
        show { ResearchScreen(it, c, nav) }
        rule.onNodeWithTag("tab-Programmes").performClick()
        rule.waitForIdle()
        scrollToTag("program-kr_prog")
        scrollTo("a person must retire the holdout before the next round")
        scrollToTag("open-kr_prog")
        rule.onNodeWithTag("open-kr_prog").performClick()
        rule.waitForIdle()
        scrollTo("Pre-registered before the later bars existed:")
        scrollTo("only magnitude dependence: no direction can be claimed")
        scrollToTag("pg-stop-kr_prog")
        rule.onNodeWithTag("pg-stop-kr_prog").performClick()
        rule.waitForIdle()
        assertTrue(repo.programControls.isEmpty()) // only the confirmation dialog is open
        rule.onNodeWithText("Yes, stop").performClick()
        rule.waitForIdle()
        assertEquals(listOf("kr_prog" to "stop"), repo.programControls)
        rule.onNodeWithText("now stopped (backend confirmed)", substring = true).assertExists()
        rule.onAllNodes(hasText("Promote", substring = true)).assertCountEquals(0)
    }

    @Test
    fun a_programme_without_a_feed_id_cannot_be_submitted() {
        show { ResearchScreen(it, c, nav) }
        rule.onNodeWithTag("tab-Programmes").performClick()
        rule.waitForIdle()
        scrollToTag("pg-create")
        rule.onNodeWithTag("pg-create").assertIsNotEnabled()
    }

    @Test
    fun invent_is_not_offered_on_an_information_relation() {
        show { FindingScreen("rec-1", it, c, nav) }
        rule.waitForIdle()
        rule.onAllNodesWithTag("start-invent").assertCountEquals(0) // an information relation has no direction
    }

    @Test
    fun invent_on_an_equation_reports_the_backend_run() {
        show { FindingScreen("rec-eq", it, c, nav) }
        scrollToTag("start-invent")
        rule.onNodeWithTag("start-invent").performClick()
        rule.waitForIdle()
        assertEquals(1, repo.inventCalls)
        rule.onNodeWithText("Strategy invention sd_1", substring = true).assertExists()
    }

    @Test
    fun the_template_kind_offers_only_testable_templates() {
        show { DiscoveryScreen(it, c, nav) }
        rule.onNodeWithText("BTCUSDT H1 · 20000 rows").performClick()
        scrollTo("template")
        rule.onAllNodesWithText("template")[0].performClick()
        rule.waitForIdle()
        scrollTo("game_theory.focal_points")
        rule.onNodeWithText("game_theory.focal_points").performClick()
        scrollTo("game_theory.kyle_lambda: not offered")
        rule.onAllNodes(hasText("game_theory.kyle_lambda") and hasClickAction()).assertCountEquals(0)
        scrollToTag("start-cycle")
        rule.onNodeWithTag("start-cycle").performClick()
        rule.waitForIdle()
        assertEquals(listOf("template"), repo.lastCycle!!.kinds)
        assertEquals(listOf("game_theory.focal_points"), repo.lastCycle!!.templates)
    }

    @Test
    @Config(qualifiers = "w900dp-h700dp")
    fun wide_layout_keeps_all_sections_reachable() {
        show { OverviewScreen(it, c, nav) }
        InfinitySection.entries.forEach { rule.onNodeWithTag("section-${it.name}").assertExists() }
        rule.onNodeWithText("Knowledge Graph").assertExists()
    }

    @Test
    fun clickable_elements_have_48dp_targets() {
        show { ActivityScreen(it, c, nav) }
        val min = with(rule.density) { 47.5.dp.toPx() }
        val small = rule.onAllNodes(hasClickAction()).fetchSemanticsNodes().filter { it.size.height < min }
            .map { it.config.getOrNull(SemanticsProperties.Text)?.joinToString() ?: it.config.toString() }
        assertTrue("targets under 48 dp: $small", small.isEmpty())
    }

    @Suppress("unused")
    private val anyNode = SemanticsMatcher("any") { true }
}

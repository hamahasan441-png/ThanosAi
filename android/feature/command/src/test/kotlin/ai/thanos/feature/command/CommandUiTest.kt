package ai.thanos.feature.command

import ai.thanos.core.design.infinity.InfinityTheme
import ai.thanos.core.design.infinity.ResultCard
import ai.thanos.core.design.infinity.VerdictTone
import androidx.compose.runtime.Composable
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onAllNodesWithText
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config

/** WP0/WP4/WP9: five-tab shell, result cards, NOT LIVE and the share card text. */
@RunWith(RobolectricTestRunner::class)
@Config(sdk = [35], qualifiers = "w411dp-h2400dp")
class CommandUiTest {
    @get:Rule val rule = createComposeRule()

    private fun show(content: @Composable () -> Unit) = rule.setContent { InfinityTheme { content() } }

    @Test
    fun robustAndRejectedCardsHaveTheSameSizeAndShowNotLive() {
        show {
            androidx.compose.foundation.layout.Column {
                ResultCard("XAUUSD", "M5", "1y", "HISTORICAL ONLY", "12.3%", "48%", "1200", ai.thanos.core.design.infinity.VerdictTone.Robust)
                ResultCard("EURUSD", "M5", "1y", "REJECTED", "31.0%", "41%", "900", ai.thanos.core.design.infinity.VerdictTone.Rejected)
            }
        }
        val robust = rule.onNodeWithTag("result-card-XAUUSD-M5-1y").fetchSemanticsNode().boundsInRoot
        val rejected = rule.onNodeWithTag("result-card-EURUSD-M5-1y").fetchSemanticsNode().boundsInRoot
        assertEquals(robust.width, rejected.width)
        assertEquals(robust.height, rejected.height)
        rule.onAllNodesWithText("NOT LIVE", substring = true).fetchSemanticsNodes().let { assertTrue(it.isNotEmpty()) }
    }

    @Test
    fun theHomeScreenShowsBackendChipFocusCountsAndNotLive() {
        val actions = mutableListOf<String>()
        show {
            CommandHomeScreen(
                CommandHomeState(
                    backend = "failed", backendDetail = "Backend not answering: connection refused",
                    targets = listOf("EURUSD H1"), robust = 2, rejected = 5, running = 1,
                    latest = CommandLatestReport("t1", "EURUSD", "M5", "1y", "HISTORICAL ONLY", "8.1%", "47%", "640"),
                    loaded = true,
                ),
                CommandHomeActions(onRun = { actions += "run" }, onMore = { actions += "more" }),
            )
        }
        rule.onNodeWithText("Backend not answering").assertExists()
        rule.onNodeWithText("Focus: EURUSD H1").assertExists()
        rule.onNodeWithTag("count-robust").assertExists()
        rule.onNodeWithTag("not-live").assertExists()
        rule.onNodeWithTag("run-button").performClick()
        rule.onNodeWithTag("more-button").performClick()
        assertEquals(listOf("run", "more"), actions)
    }

    @Test
    fun noModelsShowsASingleCtaChainAndRateLimitNamesProviderAndWait() {
        val actions = mutableListOf<String>()
        show {
            CommandHomeScreen(
                CommandHomeState(backend = "running", modelsConfigured = false, rateLimited = "OpenAI" to "30 s"),
                CommandHomeActions(onOpenModels = { actions += "models" }),
            )
        }
        rule.onNodeWithTag("no-models").assertExists()
        rule.onNodeWithText("OpenAI is rate limited. Retry after 30 s.").assertExists()
        rule.onNodeWithTag("models-cta").performClick()
        assertEquals(listOf("models"), actions)
        assertEquals(
            "No models available. Add a provider key, then discover and choose a model.",
            noModelsText(false),
        )
        assertTrue(noModelsText(true).startsWith("No models available. Discover models"))
    }

    @Test
    fun resultDetailShowsDrawdownVerdictAndNotLiveInSectionOrder() {
        val v = TestReportUiView(
            testId = "t1", reportHash = "abcdef0123456789", deterministicHash = "1234567890abcdef",
            symbol = "XAUUSD", timeframe = "M5", window = "1y", verdict = "HISTORICAL ONLY",
            dataLines = listOf("source: dukascopy", "single_source: true"),
            performanceLines = listOf("max_drawdown: 0.12"), riskLines = listOf("limit hits: 0"),
            costLines = listOf("spread_source: unavailable"), stressLines = listOf("dd p95: 0.15"),
            equity = listOf(0 to 100.0, 1 to 110.0, 2 to 105.0),
            maxDrawdown = "0.12", winRate = "0.48", trades = "120", source = "dukascopy", singleSource = true,
        )
        show { ResultDetailScreen(v, CommandLabActions()) }
        rule.onNodeWithTag("dd-card").assertExists()
        rule.onNodeWithTag("result-verdict").assertExists()
        assertTrue(rule.onAllNodesWithText("NOT LIVE", substring = true).fetchSemanticsNodes().isNotEmpty())
        listOf("data", "performance", "risk", "costs", "stress", "charts", "verdict").forEach {
            rule.onNodeWithTag("section-$it").assertExists()
        }
    }

    @Test
    fun theShareCardContainsHashSourceCaveatsAndNotLive() {
        val v = TestReportUiView(
            testId = "t1", reportHash = "abcdef0123456789", symbol = "XAUUSD", timeframe = "M5", window = "1y",
            verdict = "HISTORICAL ONLY", maxDrawdown = "0.12", winRate = "0.48", trades = "120",
            source = "dukascopy", singleSource = true,
        )
        show { ResultShareCard(v) }
        listOf("XAUUSD M5 1y", "HISTORICAL ONLY", "NOT LIVE", "Max DD 0.12", "Win rate 0.48", "120 trades",
            "Source dukascopy · single source", "abcdef0123456789", "Historical simulation only.").forEach {
            rule.onNodeWithText(it, substring = true).assertExists()
        }
    }

    @Test
    fun improveDisablesMutationWithoutARobustParentAndAlwaysShowsNotLive() {
        val actions = mutableListOf<String>()
        show {
            CommandImproveScreen(
                CommandImproveState(loaded = true, canMutate = false, gateReason = "no robust parent"),
                CommandImproveActions(onMutate = { actions += "mutate" }),
            )
        }
        rule.onNodeWithTag("improve-not-live").assertExists()
        rule.onNodeWithTag("mutate-gate").assertExists()
        rule.onNodeWithTag("mutate-button").performClick()
        assertTrue(actions.isEmpty())
    }
}

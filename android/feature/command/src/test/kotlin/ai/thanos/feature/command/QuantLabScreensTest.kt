package ai.thanos.feature.command

import androidx.compose.ui.test.assertCountEquals
import androidx.compose.ui.test.hasAnyAncestor
import androidx.compose.ui.test.hasContentDescription
import androidx.compose.ui.test.hasText
import androidx.compose.ui.test.isPopup
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onAllNodesWithText
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performScrollTo
import org.junit.Assert.assertEquals
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config

// M26: the Quant Lab Physics section and the Live feed snapshot view on plain state.
@RunWith(RobolectricTestRunner::class)
@Config(sdk = [35], qualifiers = "w411dp-h4000dp")
class QuantLabScreensTest {
    @get:Rule
    val rule = createComposeRule()

    private val btc = QuantDataset("binance_btcusdt_h1@10b6", "binance_btcusdt_h1", "10b6")
    private val eth = QuantDataset("binance_ethusdt_h1@aa11", "binance_ethusdt_h1", "aa11")

    private fun show(ws: QuantWorkspaceState, actions: QuantWorkspaceActions = QuantWorkspaceActions()) {
        rule.setContent {
            QuantLabScreen(
                state = QuantLabUiState(loading = false, workspace = ws),
                onSelect = {}, onCreateDemo = {}, onSpec = {}, onBacktest = {}, onReplay = {},
                onStartCycle = {}, onRefresh = {}, actions = actions,
            )
        }
    }

    private val sections = listOf("Backtest", "Data", "Regimes", "Physics", "Live")

    @Test
    fun physicsGaugesShowComputedValuesAndAnUndefinedOneHasNoPosition() {
        val picked = mutableListOf<QuantDataset>()
        show(
            QuantWorkspaceState(
                sections = sections, section = "Physics", view = "ready", datasets = listOf(btc),
                physicsFor = btc.label,
                physics = listOf("Data check passed: 0.01% exactly-zero returns (limit 1%)"),
                physicsGauges = listOf(
                    PhysicsGauge("Multifractal width", 10.86, true, "Multifractal width: 0.209 vs shuffled surrogate median 0.0729; z 10.86, p 0.0500; above the shuffled surrogates (p=0.05)", ""),
                    PhysicsGauge("Correlation dimension (m = 6)", null, false, "Correlation dimension (m = 6): undefined vs IAAFT surrogate median 4.24; z undefined; not reliable on this series", ""),
                ),
            ),
            QuantWorkspaceActions(onPhysics = { picked += it }),
        )
        rule.onNodeWithText("Market physics").assertExists()
        rule.onAllNodesWithText("Multifractal width", substring = true).assertCountEquals(2)
        rule.onNodeWithText("Correlation dimension (m = 6) (not reliable here)").assertExists()
        rule.onAllNodes(hasContentDescription("z undefined", substring = true)).assertCountEquals(1)
        rule.onNodeWithText("Data check passed", substring = true).assertExists()
        rule.onNodeWithText(btc.label).performClick()
        assertEquals(listOf(btc), picked)
        assertEquals(1f, gaugeFraction(10.86))
        assertEquals(0.5f, gaugeFraction(0.0))
        assertEquals(0f, gaugeFraction(-9.0))
    }

    @Test
    fun theLiveViewShowsOnlyResultsForItsOwnSnapshot() {
        val asked = mutableListOf<String>()
        show(
            QuantWorkspaceState(
                sections = sections, section = "Live", view = "ready",
                liveDataset = btc,
                livePrice = PriceLineView(listOf(ReplayPoint(0f, 1f), ReplayPoint(1f, 0f)), "BTCUSDT H1 price line"),
                livePriceText = "BTCUSDT H1 binance_btcusdt_h1@10b6: 2 closed bars",
                // Results from another dataset (ETH) must not appear under the BTC snapshot.
                regimesFor = eth.label,
                regimeBands = listOf(RegimeBand("Trend (rules)", true, listOf(RegimeSpan(0f, 1f, "range")), emptyList())),
                regimes = listOf("ETHUSDT H1 timeline lines"),
                physicsFor = btc.label,
                physics = listOf("BTCUSDT H1: 17543 research rows"),
            ),
            QuantWorkspaceActions(
                onRegimes = { asked += "regimes:${it.label}" },
                onPhysics = { asked += "physics:${it.label}" },
            ),
        )
        rule.onNodeWithText("Latest snapshot ${btc.label}").assertExists()
        rule.onAllNodes(hasContentDescription("BTCUSDT H1 price line")).assertCountEquals(1)
        rule.onNodeWithText("ETHUSDT H1 timeline lines").assertDoesNotExist()
        rule.onNodeWithText("Trend (rules)").assertDoesNotExist()
        rule.onNodeWithText("BTCUSDT H1: 17543 research rows").assertExists()
        rule.onNodeWithText("Regime band").performScrollTo().performClick()
        rule.onNodeWithText("Physics gauges").performScrollTo().performClick()
        assertEquals(listOf("regimes:${btc.label}", "physics:${btc.label}"), asked)
    }

    @Test
    fun aFeedWithoutASnapshotShowsNoMarketView() {
        show(QuantWorkspaceState(sections = sections, section = "Live", view = "ready"))
        rule.onAllNodesWithText("Latest snapshot", substring = true).assertCountEquals(0)
        rule.onAllNodesWithText("Physics gauges").assertCountEquals(0)
    }

    @Test
    fun theTargetPickerOffersOnlyServedTimeframesAndRemovesTargets() {
        val calls = mutableListOf<String>()
        show(
            QuantWorkspaceState(
                sections = sections, section = "Data", view = "ready",
                focus = FocusState(
                    pairs = listOf("EURUSD", "USDJPY"),
                    timeframes = mapOf("EURUSD" to listOf("M1", "H1"), "USDJPY" to listOf("M1")),
                    pair = "EURUSD", timeframe = "", targets = listOf("USDJPY M1"),
                    sources = mapOf("USDJPY M1" to listOf("dukascopy: native M1, bid prices")),
                    loaded = true,
                ),
            ),
            QuantWorkspaceActions(
                onFocusTimeframe = { calls += "tf:$it" }, onAddTarget = { calls += "add" },
                onRemoveTarget = { calls += "remove:$it" }, onAcquireTarget = { calls += "acquire:$it" },
                onCrossCheck = { calls += "check:$it" },
            ),
        )
        rule.onNodeWithText("Research target").assertExists()
        rule.onNodeWithText("Timeframe: choose").performClick()
        rule.onNode(hasText("H1") and hasAnyAncestor(isPopup())).performClick()
        rule.onNodeWithText("dukascopy: native M1, bid prices").assertExists()
        rule.onNode(hasContentDescription("Remove target USDJPY M1")).performClick()
        rule.onNodeWithText("Acquire target").performScrollTo().performClick()
        rule.onNodeWithText("Cross-check").performScrollTo().performClick()
        assertEquals(listOf("tf:H1", "remove:USDJPY M1", "acquire:USDJPY M1", "check:USDJPY M1"), calls)
    }

    @Test
    fun withoutATargetTheScreenSaysScansAreRefused() {
        show(
            QuantWorkspaceState(
                sections = sections, section = "Data", view = "ready",
                focus = FocusState(pairs = listOf("EURUSD"), timeframes = mapOf("EURUSD" to listOf("H1")), loaded = true),
            ),
        )
        rule.onNodeWithText("No target: autonomous scans are refused", substring = true).assertExists()
        rule.onAllNodesWithText("Acquire target").assertCountEquals(0)
    }
}

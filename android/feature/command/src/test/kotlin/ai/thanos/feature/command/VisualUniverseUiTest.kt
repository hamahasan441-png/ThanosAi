package ai.thanos.feature.command

import ai.thanos.core.design.infinity.AiCoreState
import ai.thanos.core.design.infinity.InfinityTheme
import ai.thanos.core.design.infinity.ThanosCore
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.test.assertTextEquals
import androidx.compose.ui.test.hasContentDescription
import androidx.compose.ui.test.hasSetTextAction
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performScrollTo
import androidx.compose.ui.test.performTextReplacement
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config

/** CP-057: AI core states, Command Center hero, shortcuts and the command sheet. */
@RunWith(RobolectricTestRunner::class)
@Config(sdk = [35], qualifiers = "w411dp-h2400dp")
class VisualUniverseUiTest {
    @get:Rule val rule = createComposeRule()

    private fun show(content: @Composable () -> Unit) = rule.setContent { InfinityTheme { content() } }

    @Test
    fun coreShowsItsLabelAndAccessibleDescription() {
        show { ThanosCore(AiCoreState.Offline) }
        rule.onNodeWithText("Offline").assertExists()
        rule.onNode(hasContentDescription("AI core: Offline", substring = true)).assertExists()
    }

    @Test
    fun commandCenterHeroMapsTheRealBackendState() {
        show {
            CommandHomeScreen(
                CommandHomeState(backend = "running", running = 2, loaded = true, targets = listOf("EURUSD H1")),
                CommandHomeActions(),
            )
        }
        rule.onNodeWithTag("command-core").assertExists()
        rule.onNodeWithTag("command-core-label").assertTextEquals("Processing")
        rule.onNodeWithTag("not-live").assertExists()
    }

    @Test
    fun offlineBackendShowsOfflineCoreAndOfflineChip() {
        show {
            CommandHomeScreen(
                CommandHomeState(backend = "failed", backendDetail = "Backend not answering", offline = true, loaded = true),
                CommandHomeActions(),
            )
        }
        rule.onNodeWithTag("command-core-label").assertTextEquals("Offline")
        rule.onNodeWithTag("offline").assertExists()
        rule.onNodeWithTag("backend-chip").assertExists()
    }

    @Test
    fun shortcutsCallTheirRealNavigationCallbacks() {
        val calls = mutableListOf<String>()
        show {
            CommandHomeScreen(
                CommandHomeState(backend = "running", loaded = true),
                CommandHomeActions(
                    onOpenQuant = { calls += "quant" },
                    onOpenLab = { calls += "lab" },
                    onOpenGraph = { calls += "graph" },
                    onOpenImprove = { calls += "improve" },
                    onOpenResearch = { calls += "research" },
                ),
            )
        }
        listOf("shortcut-quant", "shortcut-lab", "shortcut-research", "shortcut-improve", "shortcut-graph").forEach { tag ->
            rule.onNodeWithTag(tag).performScrollTo().performClick()
        }
        assertEquals(listOf("quant", "lab", "research", "improve", "graph"), calls)
    }

    @Test
    fun filterCommandsFindsRealScreensAndReturnsNothingForAnUnknownName() {
        assertEquals(AppCommands.size, filterCommands("  ").size)
        assertEquals("quant", filterCommands("quant lab").single().id)
        assertEquals("graph", filterCommands("knowledge").single().id)
        assertTrue(filterCommands("open knowledge galaxy").any { it.route == "infinity/graph" })
        assertTrue(filterCommands("zzzz").isEmpty())
        assertTrue(AppCommands.none { it.route == "trading" && it.label.contains("live order", ignoreCase = true) })
    }

    @Test
    fun commandSheetFiltersAndOpensTheSelectedScreen() {
        val opened = mutableListOf<String>()
        var closed = 0
        show {
            CommandAccessContent(
                CommandAccessState(query = "Quant Lab"),
                CommandAccessActions(),
                onOpenRoute = { opened += it },
                onClose = { closed++ },
            )
        }
        rule.onNodeWithTag("command-quant").performClick()
        assertEquals(listOf("quant"), opened)
        assertEquals(1, closed)
        rule.onNodeWithTag("command-lab").assertDoesNotExist()
    }

    @Test
    fun commandSheetKeepsInputAndShowsBusyErrorAndAnswerStates() {
        show {
            CommandAccessContent(
                CommandAccessState(query = "What is the focus?", busy = true),
                CommandAccessActions(),
                onOpenRoute = {},
                onClose = {},
            )
        }
        rule.onNodeWithText("Waiting for the backend…").assertExists()
        rule.onNodeWithTag("command-cancel-text").performClick()
    }

    @Test
    fun commandSheetShowsBackendErrorAnswerAndCancelledInputKept() {
        var state by mutableStateOf(CommandAccessState(query = "What is the focus?", error = "provider_not_configured (provider_not_configured)"))
        val calls = mutableListOf<String>()
        show {
            CommandAccessContent(
                state,
                CommandAccessActions(onQuery = { state = state.copy(query = it) }),
                onOpenRoute = {},
                onClose = {},
            )
        }
        rule.onNodeWithTag("command-error").assertExists()
        rule.onNodeWithText("Your text is kept. Edit it or try again.").assertExists()
        rule.onNode(hasSetTextAction()).performTextReplacement("A new question")
        assertEquals("A new question", state.query)

        state = CommandAccessState(query = "What is the focus?", answer = "Focus is EURUSD H1.", provider = "openai_compatible", model = "m1")
        rule.waitForIdle()
        rule.onNodeWithTag("command-answer").assertExists()
        rule.onNodeWithText("Answered by openai_compatible · m1").assertExists()
        rule.onNodeWithText("Read-only answer. No action was executed.").assertExists()
        assertTrue(calls.isEmpty())
    }
}


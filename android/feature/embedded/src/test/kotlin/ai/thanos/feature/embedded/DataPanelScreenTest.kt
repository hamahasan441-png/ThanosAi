package ai.thanos.feature.embedded

import ai.thanos.core.design.infinity.InfinityTheme
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performScrollTo
import androidx.compose.ui.test.performTextInput
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config

/** Pillar 1 (CP-044): the export and import controls, now on the Settings screen (WP0). */
@RunWith(RobolectricTestRunner::class)
@Config(sdk = [34], qualifiers = "w411dp-h2400dp")
class DataPanelScreenTest {
    @get:Rule val rule = createComposeRule()

    private var exported: Pair<String, String>? = null
    private var imported: String? = null

    private fun show(state: EmbeddedUiState = EmbeddedUiState()) {
        rule.setContent {
            InfinityTheme {
                EmbeddedSettingsScreen(
                    state,
                    SetupActions(
                        onStart = {}, onCreateOwner = { _, _, _ -> }, onSaveKey = { _, _ -> }, onClearKey = {},
                        onContinue = {}, onDismissNotice = {},
                        onExport = { p, r -> exported = String(p) to String(r) },
                        onImport = { p -> imported = String(p) },
                    ),
                )
            }
        }
    }

    private fun type(tag: String, text: String) = rule.onNodeWithTag(tag).performScrollTo().performTextInput(text)

    @Test fun aShortPassphraseIsExplainedAndNothingIsExported() {
        show()
        type("data-passphrase", "short")
        type("data-repeat", "short")
        rule.onNodeWithTag("data-export").performScrollTo().performClick()
        rule.onNodeWithTag("data-problem").assertExists()
        assertNull(exported)
    }

    @Test fun exportHandsBothPassphrasesOverOnce() {
        show()
        type("data-passphrase", "a long enough passphrase")
        type("data-repeat", "a long enough passphrase")
        rule.onNodeWithTag("data-export").performScrollTo().performClick()
        assertEquals("a long enough passphrase" to "a long enough passphrase", exported)
        rule.onNodeWithTag("data-problem").assertDoesNotExist()
    }

    @Test fun importNeedsThePassphraseFirst() {
        show()
        rule.onNodeWithTag("data-import").performScrollTo().performClick()
        rule.onNodeWithTag("data-problem").assertExists()
        assertNull(imported)
        type("data-passphrase", "a long enough passphrase")
        rule.onNodeWithTag("data-import").performScrollTo().performClick()
        assertEquals("a long enough passphrase", imported)
    }

    @Test fun measuredResourcesShowOnTheBackendPanel() {
        val running = RuntimeStatus(state = "running", port = 8765, resources = Resources(memoryBytes = 150_000_000, dataBytes = 2_000_000))
        show(EmbeddedUiState(runtime = running))
        rule.onNodeWithTag("runtime-resources").assertExists()
        assertTrue(running.resources!!.summary().contains("memory 150.0 MB"))
    }
}

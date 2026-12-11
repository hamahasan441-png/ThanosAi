package ai.thanos.feature.embedded

import ai.thanos.core.design.infinity.InfinityTheme
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.ui.test.assertIsEnabled
import androidx.compose.ui.test.assertIsNotEnabled
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performScrollTo
import androidx.compose.ui.test.performTextInput
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.runBlocking
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config

@RunWith(RobolectricTestRunner::class)
@Config(sdk = [34], qualifiers = "w411dp-h2400dp")
class EmbeddedSetupScreenTest {
    @get:Rule val rule = createComposeRule()

    private val bridge = FakeBridge()
    private val store = MapStore()
    private val controller = EmbeddedController(bridge, ProviderKeyVault(store, FakeBox()), "/h", 8765, Dispatchers.Unconfined)
    private var continued = false

    private fun show() {
        rule.setContent {
            val scope = rememberCoroutineScope()
            val state by controller.state.collectAsState()
            InfinityTheme {
                EmbeddedSetupScreen(
                    state,
                    SetupActions(
                        onStart = { scope.launch { controller.start() } },
                        onCreateOwner = { u, p, r -> scope.launch { controller.createOwner(u, p, r) } },
                        onSaveKey = { k, v -> scope.launch { controller.saveKey(k, v) } },
                        onClearKey = { k -> scope.launch { controller.clearKey(k) } },
                        onContinue = { continued = true },
                        onDismissNotice = controller::dismissNotice,
                    ),
                )
            }
        }
    }

    @Test fun firstRunCreatesTheOwnerThenOpensThanos() {
        runBlocking { controller.start() }
        show()
        rule.onNodeWithTag("runtime-status").assertExists()
        rule.onNodeWithText("running").assertExists()
        rule.onNodeWithTag("continue").assertIsNotEnabled()
        rule.onNodeWithTag("owner-username").performTextInput("owner")
        rule.onNodeWithTag("owner-password").performTextInput("correct horse 42")
        rule.onNodeWithTag("owner-repeat").performTextInput("correct horse 42")
        rule.onNodeWithTag("owner-create").performClick()
        rule.waitForIdle()
        rule.onNodeWithTag("owner-present").assertExists()
        rule.onNodeWithTag("continue").performScrollTo().assertIsEnabled().performClick()
        assertTrue(continued)
    }

    @Test fun aFailedBackendShowsItsErrorAndCanBeRetried() {
        bridge.startReply = { """{"state":"failed","port":$it,"error":"the API could not listen on 127.0.0.1:$it (exit 3)"}""" }
        runBlocking { controller.start() }
        show()
        rule.onNodeWithText("failed").assertExists()
        rule.onNodeWithTag("runtime-error").assertExists()
        rule.onNodeWithTag("continue").assertIsNotEnabled()
        bridge.startReply = { """{"state":"running","port":$it}""" }
        rule.onNodeWithTag("runtime-start").performClick()
        rule.waitForIdle()
        rule.onNodeWithText("running").assertExists()
    }

    @Test fun aSavedKeyIsNeverShownBack() {
        bridge.owner = true
        runBlocking { controller.start() }
        show()
        val tag = ProviderKey.Anthropic.setting
        rule.onNodeWithTag("key-input-$tag").performScrollTo().performTextInput("sk-visible-123")
        rule.onNodeWithTag("key-save-$tag").performClick()
        rule.waitForIdle()
        rule.onNodeWithText("configured").assertExists()
        rule.onNodeWithText("sk-visible-123", substring = true).assertDoesNotExist()
        assertFalse(store.map.values.any { it.contains("sk-visible-123") })
        assertEquals(2, bridge.calls.count { it == "start" })
    }
}

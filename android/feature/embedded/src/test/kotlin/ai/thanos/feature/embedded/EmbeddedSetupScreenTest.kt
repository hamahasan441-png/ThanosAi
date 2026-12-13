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

    private fun showGate() {
        rule.setContent {
            val scope = rememberCoroutineScope()
            val state by controller.state.collectAsState()
            InfinityTheme {
                EmbeddedSetupScreen(
                    state,
                    SetupActions(
                        onStart = { scope.launch { controller.start() } },
                        onCreateOwner = { _, _, _ -> },
                        onSaveKey = { k, v -> scope.launch { controller.saveKey(k, v) } },
                        onClearKey = { k -> scope.launch { controller.clearKey(k) } },
                        onContinue = { continued = true },
                        onDismissNotice = controller::dismissNotice,
                    ),
                )
            }
        }
    }

    private fun showSettings() {
        rule.setContent {
            val scope = rememberCoroutineScope()
            val state by controller.state.collectAsState()
            InfinityTheme {
                EmbeddedSettingsScreen(
                    state,
                    SetupActions(
                        onStart = { scope.launch { controller.start() } },
                        onCreateOwner = { _, _, _ -> },
                        onSaveKey = { k, v -> scope.launch { controller.saveKey(k, v) } },
                        onClearKey = { k -> scope.launch { controller.clearKey(k) } },
                        onContinue = { continued = true },
                        onDismissNotice = controller::dismissNotice,
                    ),
                )
            }
        }
    }

    @Test fun aRunningBackendOpensThanosWithNoLogin() {
        runBlocking { controller.start() }
        showGate()
        rule.onNodeWithTag("runtime-status").assertExists()
        rule.onNodeWithText("running").assertExists()
        // WP0: no username, no password, no sign-in anywhere on the gate.
        rule.onNodeWithText("Username", substring = true).assertDoesNotExist()
        rule.onNodeWithText("Password", substring = true).assertDoesNotExist()
        rule.onNodeWithText("Sign in", substring = true).assertDoesNotExist()
        rule.onNodeWithTag("continue").performScrollTo().assertIsEnabled().performClick()
        assertTrue(continued)
    }

    @Test fun anOwnerWithTwoFactorShowsAManualSignInButton() {
        bridge.localSessionReply = { """{"ok":false,"code":"mfa_enabled","message":"this owner has MFA"}""" }
        runBlocking { controller.start() }
        showGate()
        rule.onNodeWithText("two-factor", substring = true).assertExists()
        rule.onNodeWithText("Open THANOS to sign in").assertExists()
        rule.onNodeWithTag("continue").performScrollTo().assertIsEnabled().performClick()
        assertTrue(continued)
    }

    @Test fun aFailedBackendShowsItsErrorAndCannotBeOpenedUntilRetried() {
        bridge.startReply = { """{"state":"failed","port":$it,"error":"the API could not listen on 127.0.0.1:$it (exit 3)"}""" }
        runBlocking { controller.start() }
        showGate()
        rule.onNodeWithText("failed").assertExists()
        rule.onNodeWithTag("runtime-error").assertExists()
        rule.onNodeWithTag("continue").assertIsNotEnabled()
        bridge.startReply = { """{"state":"running","port":$it}""" }
        rule.onNodeWithTag("runtime-start").performClick()
        rule.waitForIdle()
        rule.onNodeWithText("running").assertExists()
        rule.onNodeWithTag("continue").performScrollTo().assertIsEnabled()
    }

    @Test fun providerKeysLiveInSettingsAndAreNeverShownBack() {
        runBlocking { controller.start() }
        showSettings()
        val tag = ProviderKey.Anthropic.setting
        rule.onNodeWithTag("key-input-$tag").performScrollTo().performTextInput("sk-visible-123")
        rule.onNodeWithTag("key-save-$tag").performClick()
        rule.waitForIdle()
        rule.onNodeWithText("configured").assertExists()
        rule.onNodeWithText("sk-visible-123", substring = true).assertDoesNotExist()
        assertFalse(store.map.values.any { it.contains("sk-visible-123") })
    }
}

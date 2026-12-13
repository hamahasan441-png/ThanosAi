package ai.thanos.feature.embedded

import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.runBlocking
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class EmbeddedControllerTest {
    private val bridge = FakeBridge()
    private val vault = ProviderKeyVault(MapStore(), FakeBox())
    private val running = mutableListOf<Boolean>()
    private val tokens = mutableListOf<String>()
    private val c = EmbeddedController(bridge, vault, "/data/thanos", 8765, Dispatchers.Unconfined) { running += it }
        .also { it.tokenSink = { t -> tokens += t } }

    @Test fun aRunningBackendSignsTheOwnerInWithNoPasswordSoTheAppIsReady() = runBlocking {
        c.start()
        val s = c.state.value
        assertTrue(s.runtime.running)
        assertEquals(8765, s.runtime.port)
        // WP0: the backend mints the owner's session in process; no owner form.
        assertEquals(OwnerState.Present, s.owner)
        assertTrue(s.sessionReady)
        assertTrue(s.ready)
        assertFalse(s.needsManualSignIn)
        assertEquals(listOf("tok-1"), tokens)
        assertTrue("localSession" in bridge.calls)
        assertEquals(listOf(true), running)
        assertFalse(s.busy)
        assertNull(s.notice)
    }

    @Test fun aFailedStartIsShownAsFailedAndMintsNoSession() = runBlocking {
        bridge.startReply = { """{"state":"failed","port":$it,"error":"the API could not listen on 127.0.0.1:$it (exit 3)"}""" }
        c.start()
        val s = c.state.value
        assertEquals("failed", s.runtime.state)
        assertTrue(s.notice!!.contains("could not listen"))
        assertFalse(s.ready)
        assertFalse(s.sessionReady)
        assertTrue("localSession" !in bridge.calls)
        assertTrue(tokens.isEmpty())
        assertTrue(running.isEmpty())
    }

    @Test fun anUnreadableReplyIsAFailureNotASuccess() = runBlocking {
        bridge.startReply = { "garbage" }
        c.start()
        assertEquals("failed", c.state.value.runtime.state)
        assertTrue(tokens.isEmpty())
    }

    @Test fun anOwnerWithTwoFactorFallsBackToManualSignIn() = runBlocking {
        bridge.localSessionReply = { """{"ok":false,"code":"mfa_enabled","message":"this owner has MFA"}""" }
        c.start()
        val s = c.state.value
        assertTrue(s.runtime.running)
        assertFalse(s.sessionReady)
        assertFalse(s.ready)
        assertEquals(OwnerState.Present, s.owner)
        assertTrue(s.needsManualSignIn)
        assertTrue(s.notice!!.contains("two-factor"))
        assertTrue(tokens.isEmpty())
    }

    @Test fun moreThanOneAccountFallsBackToManualSignIn() = runBlocking {
        bridge.localSessionReply = { """{"ok":false,"code":"not_single_owner","message":"more than one owner"}""" }
        c.start()
        val s = c.state.value
        assertFalse(s.ready)
        assertEquals(OwnerState.Present, s.owner)
        assertTrue(s.needsManualSignIn)
        assertTrue(s.notice!!.contains("more than one account"))
    }

    @Test fun refreshTokenMintsAFreshTokenAfterA401() = runBlocking {
        c.start()
        assertEquals(listOf("tok-1"), tokens)
        val fresh = c.refreshToken()
        assertEquals("tok-2", fresh)
        assertEquals(listOf("tok-1", "tok-2"), tokens)
        assertTrue(c.state.value.sessionReady)
    }

    @Test fun refreshTokenReturnsNullWhenNoSessionCanBeMinted() = runBlocking {
        c.start()
        bridge.localSessionReply = { """{"ok":false,"code":"mfa_enabled","message":"this owner has MFA"}""" }
        assertNull(c.refreshToken())
        assertFalse(c.state.value.sessionReady)
    }

    @Test fun theManualFallbackCreateOwnerStillSignsInWhenAllowed() = runBlocking {
        // An owner with no account yet (fresh install where auto-mint was skipped):
        // createOwner succeeds and then the session is minted automatically.
        bridge.localSessionReply = { """{"ok":false,"code":"not_single_owner","message":"no owner yet"}""" }
        c.start()
        assertFalse(c.state.value.ready)
        bridge.localSessionReply = null // a created owner now mints cleanly
        c.createOwner("owner", "correct horse 42".toCharArray(), "correct horse 42".toCharArray())
        assertEquals(OwnerState.Present, c.state.value.owner)
        assertTrue(c.state.value.ready)
        assertTrue(tokens.isNotEmpty())
    }

    @Test fun savingAKeyRestartsARunningBackendWithIt() = runBlocking {
        c.start()
        c.saveKey(ProviderKey.Anthropic, "sk-1")
        assertEquals(listOf("start", "start"), bridge.calls.filter { it == "start" })
        assertTrue(bridge.keysSeen.last().contains("sk-1"))
        assertEquals(setOf(ProviderKey.Anthropic), c.state.value.providers)
        c.clearKey(ProviderKey.Anthropic)
        assertEquals("{}", bridge.keysSeen.last())
        c.saveKey(ProviderKey.OpenAI, "has space")
        assertTrue(c.state.value.notice!!.startsWith("OpenAI:"))
        assertTrue(ProviderKey.OpenAI !in c.state.value.providers)
    }

    @Test fun stopReportsStopped() = runBlocking {
        c.start()
        c.stop()
        assertEquals("stopped", c.state.value.runtime.state)
        assertEquals(listOf(true, false), running)
    }
}

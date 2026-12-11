package ai.thanos.feature.embedded

import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.runBlocking
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class EmbeddedControllerTest {
    private val bridge = FakeBridge()
    private val vault = ProviderKeyVault(MapStore(), FakeBox())
    private val running = mutableListOf<Boolean>()
    private val c = EmbeddedController(bridge, vault, "/data/thanos", 8765, Dispatchers.Unconfined) { running += it }

    @Test fun startReportsWhatThePythonSideSaidAndNeedsAnOwnerToBeReady() = runBlocking {
        c.start()
        val s = c.state.value
        assertTrue(s.runtime.running)
        assertEquals(8765, s.runtime.port)
        assertEquals(OwnerState.Missing, s.owner)
        assertFalse(s.ready)
        assertEquals(listOf(true), running)
        assertFalse(s.busy)
    }

    @Test fun aFailedStartIsShownAsFailedWithTheReason() = runBlocking {
        bridge.startReply = { """{"state":"failed","port":$it,"error":"the API could not listen on 127.0.0.1:$it (exit 3)"}""" }
        c.start()
        val s = c.state.value
        assertEquals("failed", s.runtime.state)
        assertTrue(s.notice!!.contains("could not listen"))
        assertFalse(s.ready)
        assertTrue(running.isEmpty())
    }

    @Test fun anUnreadableReplyIsAFailureNotASuccess() = runBlocking {
        bridge.startReply = { "garbage" }
        c.start()
        assertEquals("failed", c.state.value.runtime.state)
    }

    @Test fun ownerCreationChecksInputWipesPasswordsAndMakesTheAppReady() = runBlocking {
        c.start()
        val p = "correct horse 42".toCharArray()
        val r = "different".toCharArray()
        c.createOwner("owner", p, r)
        assertEquals("The passwords differ", c.state.value.notice)
        assertTrue(p.all { it == '\u0000' } && r.all { it == '\u0000' })
        assertTrue("createOwner" !in bridge.calls)

        c.createOwner("  owner ", "correct horse 42".toCharArray(), "correct horse 42".toCharArray())
        assertEquals(listOf("correct horse 42"), bridge.passwordsSeen)
        assertEquals(OwnerState.Present, c.state.value.owner)
        assertTrue(c.state.value.ready)
    }

    @Test fun aRefusedOwnerShowsTheServersReason() = runBlocking {
        c.start()
        bridge.ownerReply = """{"ok":false,"code":"weak_password","message":"password must be at least 12 characters"}"""
        c.createOwner("owner", "short".toCharArray(), "short".toCharArray())
        assertEquals("password must be at least 12 characters", c.state.value.notice)
        assertEquals(OwnerState.Missing, c.state.value.owner)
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

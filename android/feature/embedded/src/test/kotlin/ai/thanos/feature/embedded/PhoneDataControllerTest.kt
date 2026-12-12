package ai.thanos.feature.embedded

import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.runBlocking
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** Pillar 1 (CP-044): recovery notice, export and import through the controller. */
class PhoneDataControllerTest {
    private val bridge = FakeBridge()
    private val vault = ProviderKeyVault(MapStore(), FakeBox())
    private val c = EmbeddedController(bridge, vault, "/data/thanos", 8765, Dispatchers.Unconfined)
    private val pass = "a long enough passphrase"

    @Test fun aResumeAfterAndroidKilledTheAppIsSaidPlainly() = runBlocking {
        bridge.startReply = { """{"state":"running","port":$it,"recovered":{"released":3,"retrying":2,"needs_review":1}}""" }
        c.start()
        val n = c.state.value.notice!!
        assertTrue(n, n.contains("Android stopped THANOS"))
        assertTrue(n, n.contains("2 step(s) are running again"))
        assertTrue(n, n.contains("1 step(s) may already have acted"))
        assertEquals(Recovered(3, 2, 1), c.state.value.runtime.recovered)
    }

    @Test fun nothingToRecoverSaysNothing() = runBlocking {
        bridge.startReply = { """{"state":"running","port":$it,"recovered":{"released":0,"retrying":0,"needs_review":0}}""" }
        c.start()
        assertNull(c.state.value.notice)
    }

    @Test fun exportStopsTheBackendForTheCopyThenStartsItAgainAndWipesThePassphrase() = runBlocking {
        c.start()
        val p = pass.toCharArray()
        val r = pass.toCharArray()
        assertTrue(c.exportTo("/cache/x.export", p, r))
        assertEquals(listOf(false), bridge.runningAtDataCall)
        assertEquals(listOf("start", "stop", "export", "start"), bridge.calls.filter { it in setOf("start", "stop", "export") })
        assertTrue(c.state.value.runtime.running)
        assertTrue(c.state.value.notice!!.startsWith("Exported 4 files (2.5 MB)"))
        assertTrue(p.all { it == '\u0000' } && r.all { it == '\u0000' })
        assertEquals(pass, bridge.passwordsSeen.last())
    }

    @Test fun aShortOrMismatchedPassphraseNeverReachesPython() = runBlocking {
        c.start()
        assertFalse(c.exportTo("/cache/x", "short".toCharArray(), "short".toCharArray()))
        assertEquals("The passphrase needs at least 12 characters", c.state.value.notice)
        assertFalse(c.exportTo("/cache/x", pass.toCharArray(), "another long passphrase".toCharArray()))
        assertEquals("The passphrases differ", c.state.value.notice)
        assertTrue("export" !in bridge.calls)
        assertTrue(c.state.value.runtime.running)
    }

    @Test fun aFailedExportIsReportedAndTheBackendStillComesBack() = runBlocking {
        c.start()
        bridge.dataReply = """{"ok":false,"code":"no_data","message":"there is no THANOS data directory to export"}"""
        assertFalse(c.exportTo("/cache/x", pass.toCharArray(), pass.toCharArray()))
        assertTrue(c.state.value.notice!!.startsWith("Export failed: there is no THANOS data"))
        assertTrue(c.state.value.runtime.running)
    }

    @Test fun importRunsWithTheBackendStoppedThenStartsOnTheRestoredData() = runBlocking {
        c.start()
        val p = pass.toCharArray()
        assertTrue(c.importFrom("/cache/in.export", p))
        assertEquals(listOf(false), bridge.runningAtDataCall)
        assertTrue(c.state.value.runtime.running)
        val n = c.state.value.notice!!
        assertTrue(n, n.startsWith("Imported 4 files."))
        assertTrue(n, n.contains("kept"))
        assertTrue(n, n.contains("enter them again"))
        assertTrue(p.all { it == '\u0000' })
    }

    @Test fun aRefusedImportSaysNothingChanged() = runBlocking {
        c.start()
        bridge.dataReply = """{"ok":false,"code":"wrong_passphrase","message":"the passphrase is wrong or this is not a THANOS export"}"""
        assertFalse(c.importFrom("/cache/in.export", "whatever passphrase".toCharArray()))
        assertNotNull(c.state.value.notice)
        assertTrue(c.state.value.notice!!.startsWith("Import failed, nothing was changed: the passphrase is wrong"))
        assertTrue(c.state.value.runtime.running)
    }

    @Test fun anUnreadableDataReplyIsAFailure() {
        assertFalse(decodeData("garbage").ok)
        assertEquals("error", decodeData("garbage").code)
    }

    @Test fun measuringUpdatesOnlyTheResourcesAndLeavesUnknownValuesOut() = runBlocking {
        bridge.startReply = { """{"state":"running","port":$it,"recovered":{"released":1,"retrying":1,"needs_review":0}}""" }
        c.start()
        bridge.statusReply = {
            """{"state":"running","port":8765,"resources":{"memory_bytes":182000000,"cpu_seconds":12.34,"threads":9,"data_bytes":4500000,"disk_free_bytes":null}}"""
        }
        c.measure()
        val s = c.state.value
        assertFalse(s.busy)
        assertEquals(Recovered(1, 1, 0), s.runtime.recovered)
        assertEquals("memory 182.0 MB · CPU 12.3 s · data 4.5 MB", s.runtime.resources!!.summary())
    }

    @Test fun measuringAStoppedBackendChangesNothing() = runBlocking {
        c.measure()
        assertNull(c.state.value.runtime.resources)
        assertEquals("", Resources().summary())
    }
}

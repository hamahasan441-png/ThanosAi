package ai.thanos.app

import ai.thanos.feature.command.CommandHomeState
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** CP-057: shell titles, icons, alerts and the real-state sync for the AI core. */
class ShellStatusTest {
    @Test
    fun screenTitlesCoverTabsAndSecondaryRoutes() {
        assertEquals("Command Center", screenTitle("home"))
        assertEquals("Quant Lab", screenTitle("quant"))
        assertEquals("Quant Lab", screenTitle("quant/Data"))
        assertEquals("Knowledge Galaxy", screenTitle("infinity/graph"))
        assertEquals("Lab", screenTitle("lab"))
        assertEquals("Improve", screenTitle("improve"))
        assertEquals("Settings", screenTitle("settings"))
        assertEquals("THANOS", screenTitle("unknown-route"))
    }

    @Test
    fun tabAndRouteIconsAreDefinedForEveryDestination() {
        assertEquals(ai.thanos.core.design.infinity.ThanosGlyphKind.Command, tabIcon("home"))
        assertEquals(ai.thanos.core.design.infinity.ThanosGlyphKind.Data, tabIcon("quant"))
        assertEquals(ai.thanos.core.design.infinity.ThanosGlyphKind.Lab, tabIcon("lab"))
        assertEquals(ai.thanos.core.design.infinity.ThanosGlyphKind.Graph, tabIcon("infinity/graph"))
        assertEquals(ai.thanos.core.design.infinity.ThanosGlyphKind.Shield, routeIcon("security"))
        assertEquals(ai.thanos.core.design.infinity.ThanosGlyphKind.Trading, routeIcon("trading"))
    }

    @Test
    fun alertsComeOnlyFromReportedState() {
        assertTrue(shellAlerts(ShellSnapshot()).any { it.contains("starting") })
        assertTrue(shellAlerts(ShellSnapshot(offline = true)).any { it.contains("not answering") })
        assertTrue(shellAlerts(ShellSnapshot(running = 1, backend = "running")).isEmpty())
        assertTrue(shellAlerts(ShellSnapshot(rateLimited = true, message = "OpenAI is rate limited.")).isNotEmpty())
    }

    @Test
    fun syncTracksRealBackendRunningAndOfflineState() {
        ShellStatus.sync(CommandHomeState(backend = "running", running = 3, loaded = true))
        val running = ShellStatus.state.value
        assertEquals("running", running.backend)
        assertEquals(3, running.running)
        assertFalse(running.offline)
        assertNotNull(running.updatedAt)
        ShellStatus.sync(CommandHomeState(backend = "failed", offline = true, backendDetail = "Backend not answering"))
        val offline = ShellStatus.state.value
        assertEquals("failed", offline.backend)
        assertTrue(offline.offline)
    }
}

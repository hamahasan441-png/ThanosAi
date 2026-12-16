package ai.thanos.app

import ai.thanos.feature.infinity.InfinitySection
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

// WP0: the THANOS Command bottom bar — five tabs, opening on Command.
class CommandTabsTest {
    @Test fun fiveTabsInOrderOpeningOnCommand() {
        assertEquals(
            listOf("Cmd", "Data", "Lab", "Graph", "Improve"),
            commandTabs.map { it.label },
        )
        assertEquals(
            listOf("home", "quant", "lab", InfinitySection.Graph.route, InfinitySection.Research.route),
            commandTabs.map { it.route },
        )
        // The app opens on the Command tab, whose route is the start destination.
        assertEquals(StartDestination, commandTabs.first().route)
    }

    @Test fun selectionFollowsTheQuantSubroutesButNotOthers() {
        assertTrue(isSelected("home", "home"))
        assertTrue(isSelected("quant", "quant"))
        assertTrue(isSelected("quant/Data", "quant"))
        assertFalse(isSelected("lab", "quant"))
        assertTrue(isSelected("lab", "lab"))
        assertTrue(isSelected(InfinitySection.Graph.route, InfinitySection.Graph.route))
        assertFalse(isSelected(InfinitySection.Research.route, InfinitySection.Graph.route))
    }

    @Test fun moreKeepsEveryOldScreenReachableAndNeverDuplicatesATab() {
        val tabRoutes = commandTabs.map { it.route }.toSet()
        // Nothing in More repeats a primary tab, and Settings is always listed.
        assertTrue(moreEntries.none { it.route in tabRoutes })
        assertTrue(moreEntries.any { it.route == "settings" })
        // The screens that existed before WP0 stay reachable from More.
        val more = moreEntries.map { it.route }.toSet()
        for (route in listOf("intelligence", "trading", "security", "workflows", "agents", "memory", "coding", "research")) {
            assertTrue("More is missing $route", route in more)
        }
    }
}

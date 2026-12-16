package ai.thanos.core.design.infinity

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

/** CP-057: AI core state mapping and state metadata. */
class VisualUniverseTokensTest {
    @Test
    fun everyPromptStateExistsWithALabelAndDescription() {
        val expected = listOf(
            "Idle", "Observing", "Receiving data", "Processing", "Reasoning", "Researching",
            "Running a backtest", "Running walk-forward validation",
            "Learning from completed experiments", "Validating", "Completed", "Warning", "Error", "Offline",
        )
        assertEquals(expected, AiCoreState.entries.map { it.label })
        assertTrue(AiCoreState.entries.all { it.description.isNotBlank() })
        assertTrue(AiCoreState.entries.all { it.label != it.description })
    }

    @Test
    fun shellStateUsesOnlyRealBackendAndJobState() {
        assertEquals(AiCoreState.Offline, deriveAiCoreState("failed", 0, offline = true, rateLimited = false))
        assertEquals(AiCoreState.Offline, deriveAiCoreState("offline", 0, offline = false, rateLimited = false))
        assertEquals(AiCoreState.Warning, deriveAiCoreState("running", 0, offline = false, rateLimited = true))
        assertEquals(AiCoreState.Idle, deriveAiCoreState("starting", 0, offline = false, rateLimited = false))
        assertEquals(AiCoreState.Idle, deriveAiCoreState("running", 0, offline = false, rateLimited = false))
        assertEquals(AiCoreState.Processing, deriveAiCoreState("running", 2, offline = false, rateLimited = false))
    }

    @Test
    fun infinityRunsMapToTheirRealTaskKindAndNeverStayActiveWhenFinished() {
        assertEquals(AiCoreState.Idle, deriveAiCoreStateForRuns(emptyList()))
        assertEquals(AiCoreState.Idle, deriveAiCoreStateForRuns(listOf("infinity.cycle" to "Completed", "infinity.verify" to "Failed")))
        assertEquals(AiCoreState.Researching, deriveAiCoreStateForRuns(listOf("infinity.cycle" to "Running")))
        assertEquals(AiCoreState.Validating, deriveAiCoreStateForRuns(listOf("infinity.verify" to "Running")))
        assertEquals(AiCoreState.Backtesting, deriveAiCoreStateForRuns(listOf("quant.test" to "Running")))
        assertEquals(AiCoreState.Offline, deriveAiCoreStateForRuns(listOf("infinity.cycle" to "Running"), offline = true))
    }

    @Test
    fun activeStatesAreOnlyTheWorkingStates() {
        assertFalse(AiCoreState.Idle.active)
        assertFalse(AiCoreState.Completed.active)
        assertFalse(AiCoreState.Warning.active)
        assertFalse(AiCoreState.Error.active)
        assertFalse(AiCoreState.Offline.active)
        assertTrue(AiCoreState.Processing.active)
        assertTrue(AiCoreState.Validating.active)
    }
}

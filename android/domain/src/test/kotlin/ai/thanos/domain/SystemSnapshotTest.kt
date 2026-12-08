package ai.thanos.domain

import org.junit.Assert.assertEquals
import org.junit.Assert.fail
import org.junit.Test

class SystemSnapshotTest {
    @Test
    fun unprobedSnapshotCannotClaimHealth() {
        try {
            SystemSnapshot(backendProbed = false, backendHealthy = true, message = "x")
            fail("expected IllegalArgumentException")
        } catch (_: IllegalArgumentException) {
        }
    }

    @Test
    fun unprobedMappingDoesNotReportHealthy() {
        val state = DashboardUiState.from(
            SystemSnapshot(
                backendProbed = false,
                backendHealthy = null,
                message = "No health request has been made.",
            ),
        )
        assertEquals("Not checked", state.backendStatus)
        assertEquals("THANOS AI", state.title)
    }
}

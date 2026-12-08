package ai.thanos.domain

data class SystemSnapshot(
    val backendProbed: Boolean,
    val backendHealthy: Boolean?,
    val message: String,
) {
    init {
        require(backendProbed || backendHealthy == null) {
            "A backend that was not probed cannot report a health result."
        }
    }
}

interface SystemStatusRepository {
    suspend fun current(): SystemSnapshot
}

data class DashboardUiState(
    val title: String,
    val phase: String,
    val backendStatus: String,
    val detail: String,
) {
    companion object {
        fun from(snapshot: SystemSnapshot): DashboardUiState {
            val status = when {
                !snapshot.backendProbed -> "Not checked"
                snapshot.backendHealthy == true -> "Reachable"
                else -> "Unreachable"
            }
            return DashboardUiState(
                title = "THANOS AI",
                phase = "Phase 02 — Android foundation",
                backendStatus = status,
                detail = snapshot.message,
            )
        }
    }
}

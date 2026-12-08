package ai.thanos.data

import ai.thanos.domain.SystemSnapshot
import ai.thanos.domain.SystemStatusRepository

/**
 * Phase 01 status source. It never reports the backend as healthy or unhealthy,
 * because this screen has not performed a health request.
 */
class UnprobedStatusRepository : SystemStatusRepository {
    override suspend fun current(): SystemSnapshot = SystemSnapshot(
        backendProbed = false,
        backendHealthy = null,
        message = "No health request has been made. A missing check is not a healthy backend.",
    )
}

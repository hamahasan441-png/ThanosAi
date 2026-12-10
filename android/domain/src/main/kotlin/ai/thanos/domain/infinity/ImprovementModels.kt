package ai.thanos.domain.infinity

/**
 * One M16 self-improvement proposal. The system never applies it: after a
 * passed sandbox gate and approval by someone other than the proposer, a
 * human applies the patch. [state] is the backend's: proposed, refused,
 * evaluated_passed, evaluated_failed, evaluated_blocked, evaluated_error,
 * approved or rejected.
 */
data class ImprovementRow(
    val id: String,
    val title: String,
    val author: String,
    val authorKind: String,
    val state: String,
    val baseCommit: String,
    val paths: List<String>,
    val reasons: List<String>,
)

/** One sandbox gate. "blocked" means the sandbox did not run (for example no Docker): it is never a pass. */
data class GateRow(
    val id: String,
    val attempt: Int,
    val status: String,
    val ran: Boolean,
    val runner: String,
    val reasons: List<String>,
)

data class ImprovementDecision(val decision: String, val actor: String, val reason: String, val version: String?)

data class ImprovementDetail(
    val row: ImprovementRow,
    val motivation: String,
    val diff: String,
    val blockingFindings: Int,
    val gates: List<GateRow>,
    val decision: ImprovementDecision?,
    val verified: Boolean,
) {
    /** The backend decides; this only avoids offering an approval it would refuse. */
    val mayApprove: Boolean get() = decision == null && gates.lastOrNull()?.status == "passed"
    val mayReject: Boolean get() = decision == null && row.state != "refused"
    val mayEvaluate: Boolean get() = decision == null && row.state != "refused"
}

data class ImprovementBook(
    val rows: List<ImprovementRow>,
    val sourceConfigured: Boolean,
    val sandboxRuntime: String,
    val protectedModules: Map<String, String>,
    val never: List<String>,
)

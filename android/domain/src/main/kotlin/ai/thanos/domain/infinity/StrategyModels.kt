package ai.thanos.domain.infinity

/**
 * One M15 Strategy DNA record from GET /infinity/strategies: candidate
 * strategies invented from one M9-verified finding and their Phase 08
 * ladder outcome. [outcome] is "refused", "no_survivor" or "survivor"; a
 * survivor stops at adversarial_survived, and paper trading is a human
 * decision outside this screen.
 */
data class StrategyDnaRow(
    val dnaId: String,
    val recordId: String?,
    val reportId: String?,
    val verdict: String?,
    val dataset: String,
    val scope: String,
    val synthetic: Boolean,
    val outcome: String,
    val reasons: List<String>,
    val trials: Int,
    val validated: Int,
    val survivors: List<String>,
    val costBps: Double?,
    val grade: String,
)

/** The M9 gate for one finding: invention needs [requiredVerdict] and a next_ret target. */
data class StrategyGate(
    val recordId: String,
    val eligible: Boolean,
    val verdict: String?,
    val target: String?,
    val reasons: List<String>,
    val requiredVerdict: String,
)

data class StrategyBook(
    val rows: List<StrategyDnaRow>,
    val gate: StrategyGate?,
    val ladder: List<String>,
    val never: List<String>,
    val researchStore: Boolean,
)

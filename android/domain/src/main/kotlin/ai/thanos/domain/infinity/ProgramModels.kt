package ai.thanos.domain.infinity

/**
 * M25: an autonomous research programme bound to one live feed. Each round
 * researches a feed snapshot, pre-registers the candidates, waits for later
 * bars, registers a forward holdout over them and verifies the candidates
 * once. It never promotes a strategy and never places an order.
 */
data class ProgramCandidate(val recordId: String, val subject: String, val method: String, val grade: String)

/** [holdout] is the registry's word for the read ("evaluated", or why it was not read). */
data class ProgramVerdict(
    val recordId: String,
    val verdict: String,
    val holdout: String?,
    val reportId: String?,
    val reasons: List<String>,
)

data class ProgramRound(
    val round: Int,
    /** waiting, verifying or closed. */
    val phase: String,
    val snapshot: String?,
    val researchEnd: Long?,
    val holdoutStart: Long?,
    val holdoutId: String?,
    val holdoutDataset: String?,
    val holdoutStatus: String?,
    val outcome: String?,
    val reason: String?,
    val candidates: List<ProgramCandidate>,
    val verdicts: List<ProgramVerdict>,
)

/** One programme workflow execution and what the step did. */
data class ProgramStep(val runId: String, val status: String, val action: String?, val reason: String?)

data class ProgramView(
    val id: String,
    val feedId: String,
    val instrument: String,
    val timeframe: String,
    val owner: String,
    /** active, paused or stopped. */
    val status: String,
    /** research, waiting, verifying, awaiting_retirement or finished. */
    val phase: String,
    val roundsClosed: Int,
    val maxRounds: Int,
    val kinds: List<String>,
    val candidatesPerRound: Int,
    val holdoutRows: Int,
    val rounds: List<ProgramRound>,
    val limitations: List<String>,
    val steps: List<ProgramStep>,
) {
    /** The backend decides; these only avoid offering a control it would refuse. */
    val mayPause: Boolean get() = status == "active"
    val mayResume: Boolean get() = status == "paused"
    val mayStop: Boolean get() = status != "stopped"
    val mayStep: Boolean get() = status == "active"
}

data class ProgramBook(val rows: List<ProgramView>, val phases: List<String>)

/** A new programme as the phone submits it; the backend checks every field again. */
data class ProgramRequest(
    val feedId: String,
    val candidates: Int = 3,
    val holdoutRows: Int = 500,
    val maxRounds: Int = 10,
) {
    fun problems(): List<String> = buildList {
        if (!FeedId.matches(feedId.trim())) add("Feed id looks like qf_… (from Quant Lab → Live data).")
        if (candidates !in 1..5) add("Candidates per round must be 1 to 5.")
        if (holdoutRows !in 200..20_000) add("Forward holdout rows must be 200 to 20000.")
        if (maxRounds !in 1..50) add("Rounds must be 1 to 50.")
    }

    private companion object {
        val FeedId = Regex("^[A-Za-z0-9_-]{3,40}$")
    }
}

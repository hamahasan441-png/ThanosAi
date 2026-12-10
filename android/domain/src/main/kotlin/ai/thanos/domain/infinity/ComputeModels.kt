package ai.thanos.domain.infinity

/** How one recent cycle ran (M13), as the worker reported it. */
data class ComputeRunView(
    val workflowRunId: String,
    val status: String,
    val charged: String,
    val summary: String,
    val tone: Tone,
    /** One line per failed job; never hidden behind a success count. */
    val failures: List<String>,
)

/**
 * GET /infinity/compute, ready to show. Host values are what the API process
 * measured (null is shown as unknown); GPUs are reported as not supported.
 */
data class ComputeView(
    val host: List<Fact>,
    val gpu: String,
    val isolationAvailable: Boolean,
    val isolation: List<Fact>,
    val limits: List<Fact>,
    val quota: List<Fact>,
    val maxParallel: Int,
    val recent: List<ComputeRunView>,
    val ledgerNote: String,
)

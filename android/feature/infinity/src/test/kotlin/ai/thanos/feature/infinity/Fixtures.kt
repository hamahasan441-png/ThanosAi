package ai.thanos.feature.infinity

import ai.thanos.domain.infinity.AccessRow
import ai.thanos.domain.infinity.ActivityItem
import ai.thanos.domain.infinity.Badge
import ai.thanos.domain.infinity.ChartSpec
import ai.thanos.domain.infinity.ContradictionRow
import ai.thanos.domain.infinity.ClaimView
import ai.thanos.domain.infinity.CountBar
import ai.thanos.domain.infinity.CycleRequest
import ai.thanos.domain.infinity.CycleSummary
import ai.thanos.domain.infinity.DatasetOption
import ai.thanos.domain.infinity.DetailSection
import ai.thanos.domain.infinity.EvidenceOverview
import ai.thanos.domain.infinity.ExecutionView
import ai.thanos.domain.infinity.Fact
import ai.thanos.domain.infinity.FindingDetail
import ai.thanos.domain.infinity.GraphEdge
import ai.thanos.domain.infinity.GraphNode
import ai.thanos.domain.infinity.GraphView
import ai.thanos.domain.infinity.HealthItem
import ai.thanos.domain.infinity.HealthState
import ai.thanos.domain.infinity.HoldoutState
import ai.thanos.domain.infinity.HoldoutView
import ai.thanos.domain.infinity.HypothesisRow
import ai.thanos.domain.infinity.IdentityView
import ai.thanos.domain.infinity.InfinityRepository
import ai.thanos.domain.infinity.MethodRow
import ai.thanos.domain.infinity.OverviewData
import ai.thanos.domain.infinity.QuestionRow
import ai.thanos.domain.infinity.Relation
import ai.thanos.domain.infinity.Reproduction
import ai.thanos.domain.infinity.RunRow
import ai.thanos.domain.infinity.SearchRow
import ai.thanos.domain.infinity.StageCell
import ai.thanos.domain.infinity.StageStatus
import ai.thanos.domain.infinity.Started
import ai.thanos.domain.infinity.Target
import ai.thanos.domain.infinity.Tone
import ai.thanos.domain.infinity.VerificationDetail
import ai.thanos.domain.infinity.VerificationRow
import ai.thanos.domain.infinity.VerifyRequest
import ai.thanos.domain.infinity.CalibrationRow
import kotlinx.coroutines.CompletableDeferred

// Explicit UI-test fixtures. They exercise layout and behaviour only; none of
// these values is presented anywhere as research output.

val stages = listOf(
    StageCell("integrity", StageStatus.Passed), StageCell("leakage", StageStatus.Passed),
    StageCell("sign", StageStatus.NotApplicable), StageCell("reliability", StageStatus.Failed),
)

val verificationRow = VerificationRow("rep-1", "run-1", "rec-1", "regime.vol → absret", Badge("supported_not_robust", Tone.Uncertain),
    "statistically_supported", stages, 1_700_000_000.0)

val relation = Relation("information", "mi", "regime.vol", "absret_next", 1, "regime.vol", "high")

val hypothesis = HypothesisRow("rec-h", "hyp-1", "regime", "Does regime.vol inform absret?", "independent", "dependent",
    Badge("statistically_interesting", Tone.Info), listOf(Badge("reproduced", Tone.Info)), "2 preliminary", 0.001, 0.02,
    emptyList(), emptyList(), emptyList(), listOf("q above 0.05"), listOf("survived BH"), relation)

val holdout = HoldoutView("ho-1", "btc@abc", "BTCUSDT", "H1", 1_719_792_000, 4000, 20000, 10, 6, 4, HoldoutState.Accessed,
    true, "c0ffee00c0ffee00aa", "deadbeefdeadbeefbb", "M9 verification", "admin", 1_700_000_000.0, 1_700_100_000.0,
    listOf(AccessRow(1_700_100_000.0, "evaluated", false, "worker", "abcdef123456789")), emptyList())

val run = RunRow("wr-1", "infinity.verify", "running", HealthState.Running, 1_700_000_000.0, 1_700_000_010.0, null, null,
    listOf(Fact("completed", "2")), canPause = true, canResume = false, canCancel = true)

val sixteen = (1..16).map { DetailSection("$it. Section $it", facts = listOf(Fact("k$it", "v$it"))) } .let { l ->
    l.toMutableList().also {
        it[4] = DetailSection("5. Effect and statistics", charts = listOf(ChartSpec.Interval("MI with 95% interval", 0.02, 0.01, 0.03, 0.0, "nats")))
    }
}

class FakeRepo : InfinityRepository {
    var cycleCalls = 0
    var controlCalls = mutableListOf<Pair<String, String>>()
    var verifyCalls = 0
    var canWrite = true
    /** When set, startCycle suspends until completed, to observe the busy state. */
    var cycleGate: CompletableDeferred<Unit>? = null

    override suspend fun identity() = IdentityView("tester", "researcher", canWrite, canWrite)
    override suspend fun overview() = OverviewData(
        health = listOf(HealthItem("Backend API", HealthState.Operational, "status answered"),
            HealthItem("Workflow worker", HealthState.Degraded, "no heartbeat")),
        counts = listOf(Fact("hypothesis", "12")),
        graphByKind = emptyList(),
        verdicts = listOf(CountBar("rejected", 3, Tone.Failure)),
        classifications = listOf(CountBar("reproduced", 2, Tone.Info)),
        holdouts = listOf(Fact("BTCUSDT H1", "4 of 10 left")),
        openContradictions = 1,
        recent = listOf(ActivityItem("verification", 1_700_000_000.0, "regime.vol → absret", "BTCUSDT", null,
            Badge("rejected", Tone.Failure), Target.Verification("run-1"))),
        capabilities = listOf(Fact("Question kinds", "information, regime")),
        notes = listOf("Backend health is not scientific validity."),
    )
    override suspend fun datasets() = listOf(DatasetOption("btc@1", "BTCUSDT", "H1", 20000), DatasetOption("eth@1", "ETHUSDT", "H1", 20000))
    var lastCycle: CycleRequest? = null
    var isolationAvailable = true
    override suspend fun startCycle(request: CycleRequest): Started {
        cycleCalls++
        lastCycle = request
        cycleGate?.await()
        return Started(true, null, "wr-9", "queued")
    }
    override suspend fun compute() = ai.thanos.domain.infinity.ComputeView(
        host = listOf(Fact("CPUs", "4"), Fact("Memory", "16087 MB")),
        gpu = "Not supported. GPUs are neither detected nor used",
        isolationAvailable = isolationAvailable,
        isolation = listOf(Fact("Boundary", "not a sandbox for untrusted code")),
        limits = listOf(Fact("Parallel jobs (pool)", "4 per worker process")),
        quota = listOf(Fact("Active cycles", "1 of 4")),
        maxParallel = 4,
        recent = listOf(
            ai.thanos.domain.infinity.ComputeRunView("wfx_9", "completed", "70 CPU s charged",
                "Incomplete: 1 of 2 jobs succeeded", Tone.Failure, listOf("q1 · sparse_regression: memory_limit (MemoryError)")),
        ),
        ledgerNote = "the 500 most recent infinity.cycle executions",
    )
    override suspend fun templates() = ai.thanos.domain.infinity.TemplateCatalogue(
        "infinity-templates-1",
        listOf(
            ai.thanos.domain.infinity.TemplateView("game_theory.focal_points", "game theory", "Schelling focal points",
                "Schelling (1960)", "highs and lows end at round levels more often than at offset levels",
                "the same count on offset grids", "no excess over the offset grids", "prices rescaled",
                listOf(Fact("focal point", "round price level")), listOf("high", "low", "close"), true, null, false,
                listOf("the round-number scale is set from the median price")),
            ai.thanos.domain.infinity.TemplateView("game_theory.kyle_lambda", "game theory", "Kyle (1985) price impact",
                "Kyle (1985)", "price impact grows with signed order flow", "zero impact", "lambda <= 0", "flow shuffled",
                listOf(Fact("order flow", "signed taker volume")), listOf("signed volume"), false,
                "needs signed order flow (taker buy and sell volume)", false, emptyList()),
        ),
        "Templates verifiable_by_m9 are stored as equations.",
    )
    override suspend fun cycles() = listOf(CycleSummary("rec-c", "cy-1", "btc@1", 1_700_000_000.0, listOf(Fact("Candidates", "3")),
        emptyList(), listOf("cross_asset"), listOf("xa.ETHUSDT.logret"), emptyList(),
        listOf(ai.thanos.domain.infinity.ClockView("eth@1", 19000, 0, false, true, "no lead", listOf(0 to 0.6, 1 to 0.01))),
        emptyList(), emptyList(), "4 negative controls tested; none passed wrongly", emptyList()))
    override suspend fun questions() = listOf(QuestionRow("rec-q", "cy-1", "regime", "Does regime.vol inform absret?", 0.7, emptyList()))
    override suspend fun hypotheses(classification: String?) = listOf(hypothesis)
    override suspend fun verifications(verdict: String?) =
        listOf(verificationRow) to EvidenceOverview(stages.map { it.name }, listOf("rejected", "supported_not_robust"))
    override suspend fun verification(runId: String) = VerificationDetail(runId, stages, false, null, null, emptyList(), null, "rec-1",
        ExecutionView("wr-1", "running", HealthState.Running, canPause = true, canResume = false, canCancel = true), emptyList())
    override suspend fun startVerification(request: VerifyRequest): Started { verifyCalls++; return Started(true, "run-2", "wr-2", "queued") }
    var inventCalls = 0
    override suspend fun strategies(recordId: String?) = ai.thanos.domain.infinity.StrategyBook(
        listOf(
            ai.thanos.domain.infinity.StrategyDnaRow("kr_dna1", "rec-1", "kr_rep", "robust_under_stress", "syn_a@1",
                "SYN H1", true, "survivor", emptyList(), 36, 30, listOf("5399977b52aba7ca5805524c"), 5.0, "experimental"),
            ai.thanos.domain.infinity.StrategyDnaRow("kr_dna2", "rec-2", null, null, "btc@1", "BTCUSDT H1", false,
                "refused", listOf("no M9 verification report: verify the finding first"), 0, 0, emptyList(), 5.0, "not_graded"),
        ),
        null, listOf("draft", "backtested", "validated", "adversarial_survived", "(human) paper_candidate"),
        listOf("live trading", "broker orders"), true,
    )
    override suspend fun startInvention(recordId: String): Started { inventCalls++; return Started(true, "sd_1", "wr-s", "queued") }
    val decisions = mutableListOf<Triple<String, String, String>>()
    var gateCalls = 0
    private val passedRow = ai.thanos.domain.infinity.ImprovementRow("kr_imp1", "annotate novelty score", "user:alice", "human",
        "evaluated_passed", "ab37d6b7ad40", listOf("research/infinity/novelty.py"), emptyList())
    private val blockedRow = ai.thanos.domain.infinity.ImprovementRow("kr_imp2", "speed up novelty", "user:alice", "human",
        "evaluated_blocked", "ab37d6b7ad40", listOf("research/infinity/novelty.py"), emptyList())
    private val refusedRow = ai.thanos.domain.infinity.ImprovementRow("kr_imp3", "widen access", "user:alice", "human",
        "refused", "ab37d6b7ad40", emptyList(), listOf("backend/app/security/rbac.py: protected:security"))
    override suspend fun improvements() = ai.thanos.domain.infinity.ImprovementBook(listOf(passedRow, blockedRow, refusedRow), true, "docker",
        mapOf("holdout.py" to "holdout_registry"), listOf("write to the source tree", "apply a patch"))
    override suspend fun improvement(id: String): ai.thanos.domain.infinity.ImprovementDetail {
        val row = listOf(passedRow, blockedRow, refusedRow).first { it.id == id }
        val gate = when (row.state) {
            "evaluated_passed" -> listOf(ai.thanos.domain.infinity.GateRow("kr_g1", 1, "passed", true, "docker", emptyList()))
            "evaluated_blocked" -> listOf(ai.thanos.domain.infinity.GateRow("kr_g2", 1, "blocked", false, "docker",
                listOf("sandbox unavailable: docker_daemon_unreachable")))
            else -> emptyList()
        }
        return ai.thanos.domain.infinity.ImprovementDetail(row, "document the score", "--- a/research/infinity/novelty.py\n" +
            "+++ b/research/infinity/novelty.py\n-    return x + 1\n+    return x + 1  # same value\n", 0, gate, null, true)
    }
    override suspend fun evaluateImprovement(id: String): Started { gateCalls++; return Started(true, null, "wr-g", "queued") }
    override suspend fun decideImprovement(id: String, decision: String, reason: String): ai.thanos.domain.infinity.ImprovementDecision {
        decisions += Triple(id, decision, reason)
        return ai.thanos.domain.infinity.ImprovementDecision(decision, "user:bob", reason, if (decision == "approve") "m16-$id-abc" else null)
    }
    val programControls = mutableListOf<Pair<String, String>>()
    private var programStatus = "active"
    private fun programView(): ai.thanos.domain.infinity.ProgramView {
        val round = ai.thanos.domain.infinity.ProgramRound(1, "closed", "binance_btcusdt_h1@4e91", 1_789_426_800, 1_789_430_400,
            "kr_hold", "binance_btcusdt_h1@10b6", "active", "verified", null,
            listOf(ai.thanos.domain.infinity.ProgramCandidate("kr_c1", "info:mi:anomaly.abs_ret_z->next_ret:lag0", "information_scan",
                "statistically_supported")),
            listOf(ai.thanos.domain.infinity.ProgramVerdict("kr_c1", "rejected_directional", "evaluated", "kr_rep",
                listOf("only magnitude dependence: no direction can be claimed"))))
        return ai.thanos.domain.infinity.ProgramView("kr_prog", "qf_1", "BTCUSDT", "H1", "tester", programStatus,
            "awaiting_retirement", 1, 3, listOf("information"), 3, 500, listOf(round),
            listOf("the next round starts only after a person retires the round's holdout"),
            listOf(ai.thanos.domain.infinity.ProgramStep("wfx_p", "completed", "verified", null)))
    }
    override suspend fun programs() = ai.thanos.domain.infinity.ProgramBook(listOf(programView()), emptyList())
    override suspend fun program(id: String) = programView()
    override suspend fun createProgram(request: ai.thanos.domain.infinity.ProgramRequest) = programView()
    override suspend fun controlProgram(id: String, action: String, reason: String): ai.thanos.domain.infinity.ProgramView {
        programControls += id to action
        programStatus = if (action == "stop") "stopped" else if (action == "pause") "paused" else "active"
        return programView()
    }
    override suspend fun stepProgram(id: String) = Started(true, null, "wr-p", "queued")
    override suspend fun reproduce(reportId: String) = Reproduction("reproduced", "rec-1", "aaa", "aaa")
    override suspend fun holdouts() = listOf(holdout)
    override suspend fun contradictions() = listOf(ContradictionRow("rec-x", "regime.vol → absret", "sign differs", "open", true,
        ClaimView("rec-1", "supported", "BTCUSDT H1", "+"), ClaimView("rec-2", "rejected", "ETHUSDT H1", null)))
    override suspend fun calibrations() = listOf(CalibrationRow("cal-1", "run-c", 1_700_000_000.0, Badge("passed", Tone.Info), emptyList(), listOf(Fact("xa_independent", "0 of 10 false positives"))))
    override suspend fun methods() = listOf(MethodRow("mi_scan", listOf(Fact("verified", "5")), 0.6, 0.4, 0.8, emptyList()))
    override suspend fun graph(recordId: String, depth: Int) = GraphView(recordId, depth,
        listOf(GraphNode(recordId, "information_relation", "root relation", "statistically_supported", "reproduced", 0),
            GraphNode("rec-h", "hypothesis", "linked hypothesis", "", "", 1)),
        listOf(GraphEdge("rec-h", recordId, "tests")), truncated = false)
    override suspend fun search(query: String) = listOf(SearchRow("rec-1", "information_relation", "root relation", "statistically_supported", 0.8))
    override suspend fun finding(recordId: String) = FindingDetail(recordId, "regime.vol → absret_next",
        if (recordId == "rec-eq") "equation" else "information_relation", false,
        Badge("statistically_supported", Tone.Info), sixteen, verificationRow, canVerify = true)
    override suspend fun runs() = listOf(run)
    override suspend fun steps(runId: String) = listOf("verify.integrity completed")
    override suspend fun control(runId: String, action: String, actor: String): RunRow {
        controlCalls += runId to action
        return run.copy(status = if (action == "cancel") "cancelled" else action)
    }
}

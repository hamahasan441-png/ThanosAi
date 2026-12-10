package ai.thanos.domain.infinity

import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.runBlocking
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

// Fixtures here are explicit test data built in this file, not backend output.
private fun overview(n: Int) = OverviewData(
    health = listOf(HealthItem("Backend API", HealthState.Operational, "test")),
    counts = listOf(Fact("Hypotheses", n.toString())),
    graphByKind = emptyList(), verdicts = emptyList(), classifications = emptyList(), holdouts = emptyList(),
    openContradictions = 0, recent = emptyList(), capabilities = emptyList(), notes = emptyList(),
)

private fun detail(runId: String, done: Boolean, exec: String?) = VerificationDetail(
    runId = runId, stages = emptyList(), done = done, verdict = null, verdictMeaning = null, reasons = emptyList(),
    reportId = null, recordId = null,
    execution = exec?.let { ExecutionView("wfx_1", it, InfinityVocabulary.runState(it), false, false, false) },
    sections = emptyList(),
)

private fun run(id: String, status: String) = RunRow(
    id, "infinity.verify", status, InfinityVocabulary.runState(status), 1.0, null, null, null, emptyList(),
    InfinityVocabulary.canPause(status), InfinityVocabulary.canResume(status), InfinityVocabulary.canCancel(status),
)

private fun problem(kind: ProblemKind) = InfinityException(Problem(kind, kind.name, "test"))

private class FakeRepo : InfinityRepository {
    var overviewCalls = 0
    var overviewError: InfinityException? = null
    var cycleCalls = 0
    var cycleGate: CompletableDeferred<Started>? = null
    var lastCycle: CycleRequest? = null
    val verificationScript = ArrayDeque<Any>()
    val runsScript = ArrayDeque<List<RunRow>>()
    var controlled: Triple<String, String, String>? = null
    val findingGates = mutableMapOf<String, CompletableDeferred<FindingDetail>>()

    override suspend fun identity() = IdentityView("ada", "researcher", canWriteResearch = true, canControlWorkflows = true)
    override suspend fun overview(): OverviewData {
        overviewCalls++
        overviewError?.let { throw it }
        return overview(overviewCalls)
    }
    override suspend fun datasets() = emptyList<DatasetOption>()
    override suspend fun startCycle(request: CycleRequest): Started {
        cycleCalls++
        lastCycle = request
        return cycleGate?.await() ?: Started(true, null, "wfx_c", "queued")
    }
    var computeCalls = 0
    override suspend fun compute(): ComputeView {
        computeCalls++
        return ComputeView(emptyList(), "not supported", true, emptyList(), emptyList(), emptyList(), 4, emptyList(), "")
    }
    var templateCalls = 0
    override suspend fun templates(): TemplateCatalogue {
        templateCalls++
        return TemplateCatalogue("infinity-templates-1", emptyList(), "")
    }
    override suspend fun cycles() = emptyList<CycleSummary>()
    override suspend fun questions() = emptyList<QuestionRow>()
    override suspend fun hypotheses(classification: String?) = emptyList<HypothesisRow>()
    override suspend fun verifications(verdict: String?) = emptyList<VerificationRow>() to EvidenceOverview(emptyList(), emptyList())
    override suspend fun verification(runId: String): VerificationDetail = when (val next = verificationScript.removeFirst()) {
        is InfinityException -> throw next
        else -> next as VerificationDetail
    }
    override suspend fun startVerification(request: VerifyRequest) = Started(true, "vr_1", "wfx_v", "queued")
    var inventFailure: InfinityException? = null
    val invented = mutableListOf<String>()
    var strategyCalls = 0
    override suspend fun strategies(recordId: String?): StrategyBook {
        strategyCalls++
        return StrategyBook(emptyList(), null, listOf("draft"), listOf("live trading"), true)
    }
    override suspend fun startInvention(recordId: String): Started {
        inventFailure?.let { throw it }
        invented += recordId
        return Started(true, "sd_1", "wfx_s", "queued")
    }
    var gateStatus = "blocked"
    val decided = mutableListOf<Triple<String, String, String>>()
    var decideFailure: InfinityException? = null
    var evaluateCalls = 0
    private fun row(id: String, state: String) = ImprovementRow(id, "t", "user:a", "human", state, "abc", listOf("research/infinity/novelty.py"), emptyList())
    override suspend fun improvements() = ImprovementBook(listOf(row("kr_p", "proposed")), true, "docker", mapOf("holdout.py" to "holdout_registry"), listOf("apply a patch"))
    override suspend fun improvement(id: String) = ImprovementDetail(row(id, "evaluated_$gateStatus"), "m", "--- a/x\n+++ b/x\n", 0,
        listOf(GateRow("kr_g", 1, gateStatus, gateStatus != "blocked", "docker", listOf("sandbox unavailable: docker_daemon_unreachable"))),
        decided.lastOrNull()?.let { ImprovementDecision(it.second, "user:b", it.third, "m16-$id-abc") }, true)
    override suspend fun evaluateImprovement(id: String): Started { evaluateCalls++; return Started(true, null, "wfx_g", "queued") }
    override suspend fun decideImprovement(id: String, decision: String, reason: String): ImprovementDecision {
        decideFailure?.let { throw it }
        decided += Triple(id, decision, reason)
        return ImprovementDecision(decision, "user:b", reason, if (decision == "approve") "m16-$id-abc" else null)
    }
    override suspend fun reproduce(reportId: String) = Reproduction("reproduced", "kr_r", "aaa", "aaa")
    override suspend fun holdouts() = emptyList<HoldoutView>()
    override suspend fun contradictions() = emptyList<ContradictionRow>()
    override suspend fun calibrations() = emptyList<CalibrationRow>()
    override suspend fun methods() = emptyList<MethodRow>()
    override suspend fun graph(recordId: String, depth: Int) = GraphView(recordId, depth, emptyList(), emptyList(), false)
    override suspend fun search(query: String) = emptyList<SearchRow>()
    override suspend fun finding(recordId: String): FindingDetail = findingGates.getValue(recordId).await()
    override suspend fun runs(): List<RunRow> = runsScript.removeFirst()
    override suspend fun steps(runId: String) = listOf("a [task] completed")
    override suspend fun control(runId: String, action: String, actor: String): RunRow {
        controlled = Triple(runId, action, actor)
        return run(runId, if (action == "cancel") "cancelled" else "paused")
    }
}

class InfinityControllerTest {
    private val repo = FakeRepo()
    private val sleeps = mutableListOf<Long>()
    private val c = InfinityController(
        repo,
        CoroutineScope(SupervisorJob() + Dispatchers.Unconfined),
        now = { 42L },
        sleep = { sleeps += it },
    )

    @Test
    fun aFailedRefreshKeepsTheLastDataAndShowsTheProblem() {
        c.loadOverview()
        assertEquals("1", c.state.value.overview.data!!.counts.single().value)
        assertEquals(42L, c.state.value.overview.loadedAt)
        repo.overviewError = problem(ProblemKind.Offline)
        c.loadOverview()
        val s = c.state.value.overview
        assertEquals("1", s.data!!.counts.single().value) // stale, still visible
        assertEquals(ProblemKind.Offline, s.problem!!.kind)
        assertFalse(s.loading)
    }

    @Test
    fun anExpiredSessionSignsOutEveryScreen() {
        c.loadIdentity()
        assertEquals("ada", c.state.value.identity.data!!.name)
        repo.overviewError = problem(ProblemKind.SignedOut)
        c.loadOverview()
        assertNull(c.state.value.identity.data)
        assertEquals(ProblemKind.SignedOut, c.state.value.identity.problem!!.kind)
    }

    @Test
    fun anInvalidCycleIsNotSent() {
        c.editCycleForm { it.copy(datasets = listOf("a@1"), kinds = listOf("cross_asset")) }
        c.startCycle()
        assertEquals(0, repo.cycleCalls)
        assertTrue(c.state.value.cycleErrors.any { "cross source" in it })
    }

    @Test
    fun aDoubleTapStartsOneCycleAndNothingIsClaimedBeforeTheBackendAnswers() {
        val gate = CompletableDeferred<Started>()
        repo.cycleGate = gate
        repo.runsScript += listOf(run("wfx_c", "queued"))
        c.editCycleForm { it.copy(datasets = listOf("a@1"), kinds = listOf("regime", "anomaly")) }
        c.startCycle()
        c.startCycle()
        assertEquals(1, repo.cycleCalls)
        assertTrue(InfinityController.ActionCycle in c.state.value.busy)
        assertNull(c.state.value.message) // no success shown while the request is open
        gate.complete(Started(true, null, "wfx_c", "queued"))
        val s = c.state.value
        assertFalse(InfinityController.ActionCycle in s.busy)
        assertTrue(s.message!!.text.contains("accepted by the backend"))
        assertEquals(listOf("regime", "anomaly"), repo.lastCycle!!.kinds)
        assertEquals("wfx_c", s.runs.data!!.single().id) // run list refreshed after acceptance
    }

    @Test
    fun anIsolatedParallelCycleSendsItsComputeChoiceAndRefreshesTheQuota() {
        repo.runsScript += listOf(run("wfx_c", "queued"))
        c.editCycleForm { it.copy(datasets = listOf("a@1"), isolated = true, parallelism = "4") }
        c.startCycle()
        assertEquals(4, repo.lastCycle!!.parallelism)
        assertEquals("process", repo.lastCycle!!.isolation)
        assertEquals(1, repo.computeCalls) // usage reloaded after the backend accepted the cycle
        assertTrue(c.state.value.compute.data!!.isolationAvailable)
    }

    @Test
    fun aTemplateCycleSendsTheChosenTemplatesAndTheCatalogueLoadsOnce() {
        repo.runsScript += listOf(run("wfx_c", "queued"))
        c.loadTemplates()
        c.loadTemplates()
        assertEquals(1, repo.templateCalls) // a loaded section is not requested again
        c.editCycleForm { it.copy(datasets = listOf("a@1"), kinds = listOf("template"), templates = listOf("control.p_feedback")) }
        c.startCycle()
        assertEquals(listOf("template"), repo.lastCycle!!.kinds)
        assertEquals(listOf("control.p_feedback"), repo.lastCycle!!.templates)
    }

    @Test
    fun aResubmissionInTheSameMinuteSaysNothingNewStarted() {
        repo.cycleGate = CompletableDeferred(Started(false, null, "wfx_c", "running"))
        repo.runsScript += listOf(run("wfx_c", "running"))
        c.editCycleForm { it.copy(datasets = listOf("a@1")) }
        c.startCycle()
        assertTrue(c.state.value.message!!.text.contains("nothing new was started"))
        assertNull(repo.lastCycle!!.kinds) // empty selection leaves the backend default
    }

    @Test
    fun runControlsUseTheSignedInNameAndRefuseUnknownActions() {
        c.loadIdentity()
        repo.runsScript += listOf(run("wfx_1", "cancelled"))
        c.control("wfx_1", "delete")
        assertNull(repo.controlled)
        c.control("wfx_1", "cancel")
        assertEquals(Triple("wfx_1", "cancel", "ada"), repo.controlled)
        assertTrue(c.state.value.message!!.text.contains("backend confirmed"))
    }

    @Test
    fun verificationPollingStopsWhenTheReportAndRunAreFinished() = runBlocking {
        c.openVerification("vr_1".also { repo.verificationScript += detail(it, false, "queued") })
        repo.verificationScript += detail("vr_1", false, "running")
        repo.verificationScript += problem(ProblemKind.Offline)
        repo.verificationScript += detail("vr_1", true, "running")
        repo.verificationScript += detail("vr_1", true, "completed")
        c.watchVerification("vr_1")
        assertTrue(repo.verificationScript.isEmpty())
        assertEquals(listOf(3_000L, 6_000L, 3_000L), sleeps) // backs off once after the offline error
        assertTrue(c.state.value.verification.data!!.done)
        assertNull(c.state.value.verification.problem)
    }

    @Test
    fun verificationPollingStopsOnAMissingRun() = runBlocking {
        c.openVerification("vr_9".also { repo.verificationScript += problem(ProblemKind.NotFound) })
        repo.verificationScript += problem(ProblemKind.NotFound)
        c.watchVerification("vr_9")
        assertTrue(sleeps.isEmpty())
        assertEquals(ProblemKind.NotFound, c.state.value.verification.problem!!.kind)
    }

    @Test
    fun runPollingEndsWhenNoRunIsActive() = runBlocking {
        repo.runsScript += listOf(run("a", "running"), run("b", "completed"))
        repo.runsScript += listOf(run("a", "paused"))
        repo.runsScript += listOf(run("a", "cancelled"))
        c.watchRuns()
        assertEquals(2, sleeps.size)
        assertEquals("cancelled", c.state.value.runs.data!!.single().status)
    }

    @Test
    fun aLateAnswerForAnotherFindingIsDiscarded() {
        val first = CompletableDeferred<FindingDetail>()
        val second = CompletableDeferred<FindingDetail>()
        repo.findingGates["kr_a"] = first
        repo.findingGates["kr_b"] = second
        c.openFinding("kr_a")
        c.openFinding("kr_b")
        second.complete(finding("kr_b"))
        first.complete(finding("kr_a"))
        assertEquals("kr_b", c.state.value.finding.data!!.recordId)
    }

    @Test
    fun inventionStartsOnceThenReloadsRunsAndTheStrategyBook() {
        repo.runsScript += listOf(run("wfx_s", "queued"))
        c.loadStrategies()
        assertEquals(1, repo.strategyCalls)
        c.invent("kr_eq")
        assertEquals(listOf("kr_eq"), repo.invented)
        assertTrue(c.state.value.message!!.text.contains("Strategy invention sd_1"))
        assertEquals(2, repo.strategyCalls) // the book is reloaded after the backend accepted the run
        assertTrue(c.state.value.strategies.data!!.researchStore)
    }

    @Test
    fun aRefusedInventionShowsTheBackendReasonAndStartsNothing() {
        repo.inventFailure = InfinityException(Problem(ProblemKind.Invalid, "invention_refused", "no M9 report"))
        c.invent("kr_eq")
        assertTrue(repo.invented.isEmpty())
        assertTrue(c.state.value.message!!.text.contains("no M9 report"))
        assertEquals(Tone.Failure, c.state.value.message!!.tone)
        assertFalse("${InfinityController.ActionInvent}:kr_eq" in c.state.value.busy)
    }

    @Test
    fun aBlockedGateOffersNoApprovalAndABlankReasonSendsNothing() {
        repo.runsScript += listOf(run("wfx_g", "queued"))
        c.loadImprovements()
        assertEquals("proposed", c.state.value.improvements.data!!.rows.single().state)
        c.evaluateImprovement("kr_p")
        assertEquals(1, repo.evaluateCalls)
        assertTrue(c.state.value.message!!.text.contains("Sandbox gate accepted"))
        val d = c.state.value.improvement.data!!
        assertEquals("blocked", d.gates.single().status)
        assertFalse(d.gates.single().ran)
        assertFalse(d.mayApprove) // blocked is never a pass
        c.decideImprovement("kr_p", "approve", "   ")
        assertTrue(repo.decided.isEmpty())
        assertEquals(Tone.Failure, c.state.value.message!!.tone)
        c.decideImprovement("kr_p", "merge", "x")
        assertTrue(repo.decided.isEmpty())
    }

    @Test
    fun aDecisionSaysNothingWasAppliedAndARefusalShowsTheBackendReason() {
        repo.gateStatus = "passed"
        repo.decideFailure = InfinityException(Problem(ProblemKind.Forbidden, "self_approval", "the proposer cannot approve their own proposal"))
        c.decideImprovement("kr_p", "approve", "reviewed")
        assertTrue(c.state.value.message!!.text.contains("cannot approve their own"))
        assertFalse("${InfinityController.ActionDecide}:kr_p" in c.state.value.busy)
        repo.decideFailure = null
        c.decideImprovement("kr_p", "approve", " reviewed the diff ")
        assertEquals(Triple("kr_p", "approve", "reviewed the diff"), repo.decided.single())
        assertTrue(c.state.value.message!!.text.contains("Nothing was applied"))
        val d = c.state.value.improvement.data!!
        assertEquals("approve", d.decision!!.decision)
        assertFalse(d.mayApprove)
        assertFalse(d.mayReject)
    }

    private fun finding(id: String) = FindingDetail(id, id, "information_relation", true, Badge("x", Tone.Neutral), emptyList(), null, true)
}

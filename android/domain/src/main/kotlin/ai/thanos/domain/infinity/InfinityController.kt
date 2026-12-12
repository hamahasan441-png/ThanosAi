package ai.thanos.domain.infinity

import kotlin.coroutines.cancellation.CancellationException
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch

data class Started(val created: Boolean, val runId: String?, val workflowRunId: String, val status: String)

data class Reproduction(val verdict: String, val recordId: String, val originalHash: String, val newHash: String)

/** Everything the Infinity screens read. Implemented in :data over the real API. */
interface InfinityRepository {
    suspend fun identity(): IdentityView
    suspend fun overview(): OverviewData
    suspend fun datasets(): List<DatasetOption>
    suspend fun startCycle(request: CycleRequest): Started
    /** M13: compute capacity, limits, the caller's quota and how recent cycles ran. */
    suspend fun compute(): ComputeView
    /** M14: the model template catalogue (static). */
    suspend fun templates(): TemplateCatalogue
    suspend fun cycles(): List<CycleSummary>
    suspend fun questions(): List<QuestionRow>
    suspend fun hypotheses(classification: String?): List<HypothesisRow>
    suspend fun verifications(verdict: String?): Pair<List<VerificationRow>, EvidenceOverview>
    suspend fun verification(runId: String): VerificationDetail
    suspend fun startVerification(request: VerifyRequest): Started
    /** M15: Strategy DNA records; with [recordId], that finding's M9 gate as well. */
    suspend fun strategies(recordId: String?): StrategyBook
    /** M15: invent strategies from one finding; the backend refuses (with reasons) unless M9 passed it. */
    suspend fun startInvention(recordId: String): Started
    /** M16: self-improvement proposals; the system never applies one. */
    suspend fun improvements(): ImprovementBook
    suspend fun improvement(id: String): ImprovementDetail
    /** M16: start the sandbox gate. Without Docker the backend records it as blocked. */
    suspend fun evaluateImprovement(id: String): Started
    /** M16: approve or reject. The backend refuses the proposer and an approval without a passed gate. */
    suspend fun decideImprovement(id: String, decision: String, reason: String): ImprovementDecision
    /** M25: autonomous research programmes over one live feed. */
    suspend fun programs(): ProgramBook
    suspend fun program(id: String): ProgramView
    suspend fun createProgram(request: ProgramRequest): ProgramView
    /** M25: pause, resume or stop. Stop is final; the backend refuses a resume after it. */
    suspend fun controlProgram(id: String, action: String, reason: String): ProgramView
    /** M25: one step now; the backend refuses (409) unless the programme is active. */
    suspend fun stepProgram(id: String): Started
    suspend fun reproduce(reportId: String): Reproduction
    suspend fun holdouts(): List<HoldoutView>
    suspend fun contradictions(): List<ContradictionRow>
    suspend fun calibrations(): List<CalibrationRow>
    suspend fun methods(): List<MethodRow>
    suspend fun graph(recordId: String, depth: Int): GraphView
    suspend fun search(query: String): List<SearchRow>
    suspend fun finding(recordId: String): FindingDetail
    suspend fun runs(): List<RunRow>
    suspend fun steps(runId: String): List<String>
    suspend fun control(runId: String, action: String, actor: String): RunRow
}

data class Message(val id: Long, val text: String, val tone: Tone)

data class InfinityState(
    val identity: Section<IdentityView> = Section(),
    val overview: Section<OverviewData> = Section(),
    val datasets: Section<List<DatasetOption>> = Section(),
    val cycleForm: CycleForm = CycleForm(),
    val cycleErrors: List<String> = emptyList(),
    val compute: Section<ComputeView> = Section(),
    val templates: Section<TemplateCatalogue> = Section(),
    /** M15: Strategy DNA records (all findings). */
    val strategies: Section<StrategyBook> = Section(),
    /** M16: self-improvement proposals and the one opened. */
    val improvements: Section<ImprovementBook> = Section(),
    val improvement: Section<ImprovementDetail> = Section(),
    /** M25: research programmes and the one opened. */
    val programs: Section<ProgramBook> = Section(),
    val program: Section<ProgramView> = Section(),
    val cycles: Section<List<CycleSummary>> = Section(),
    val questions: Section<List<QuestionRow>> = Section(),
    val hypotheses: Section<List<HypothesisRow>> = Section(),
    val hypothesisFilter: String? = null,
    val verifications: Section<List<VerificationRow>> = Section(),
    val evidenceVocabulary: EvidenceOverview? = null,
    val verdictFilter: String? = null,
    val verificationRunId: String? = null,
    val verification: Section<VerificationDetail> = Section(),
    val holdouts: Section<List<HoldoutView>> = Section(),
    val contradictions: Section<List<ContradictionRow>> = Section(),
    val calibrations: Section<List<CalibrationRow>> = Section(),
    val methods: Section<List<MethodRow>> = Section(),
    val graphRoot: String? = null,
    val graphDepth: Int = 1,
    val graph: Section<GraphView> = Section(),
    val searchQuery: String = "",
    val searchHits: Section<List<SearchRow>> = Section(),
    val findingId: String? = null,
    val finding: Section<FindingDetail> = Section(),
    val verifyForm: VerifyForm = VerifyForm(),
    val verifyErrors: List<String> = emptyList(),
    /** Record id to the verification run the backend accepted for it in this session. */
    val startedVerifications: Map<String, String> = emptyMap(),
    val runs: Section<List<RunRow>> = Section(),
    val selectedRun: String? = null,
    val steps: Section<List<String>> = Section(),
    /** Actions in flight; a second tap on the same action is ignored. */
    val busy: Set<String> = emptySet(),
    val message: Message? = null,
)

/**
 * State and actions for every Infinity screen, independent of Android so it
 * is unit-tested on the JVM. The ViewModel hosts it in viewModelScope.
 *
 * Nothing is shown as accepted, started or finished until the backend's
 * response says so; a failed call keeps the last good data and adds a problem.
 */
class InfinityController(
    private val repo: InfinityRepository,
    private val scope: CoroutineScope,
    private val now: () -> Long = System::currentTimeMillis,
    private val sleep: suspend (Long) -> Unit = { delay(it) },
) {
    private val _state = MutableStateFlow(InfinityState())
    val state: StateFlow<InfinityState> = _state.asStateFlow()
    private var messageId = 0L

    // ------------------------------------------------------------ loading
    private fun <T> load(
        get: (InfinityState) -> Section<T>,
        set: (InfinityState, Section<T>) -> InfinityState,
        stillWanted: (InfinityState) -> Boolean = { true },
        block: suspend () -> T,
    ) {
        if (get(_state.value).loading) return
        _state.update { set(it, get(it).copy(loading = true)) }
        scope.launch {
            val result = attempt(block)
            _state.update { s ->
                if (!stillWanted(s)) {
                    s
                } else {
                    val old = get(s)
                    val next = result.fold(
                        { Section(data = it, loading = false, problem = null, loadedAt = now()) },
                        { p -> old.copy(loading = false, problem = p) },
                    )
                    afterProblem(set(s, next), result.exceptionOrNull())
                }
            }
        }
    }

    private suspend fun <T> attempt(block: suspend () -> T): Result<T> = try {
        Result.success(block())
    } catch (e: CancellationException) {
        throw e
    } catch (e: InfinityException) {
        Result.failure(ProblemThrowable(e.problem))
    } catch (e: Exception) {
        Result.failure(ProblemThrowable(Problem(ProblemKind.Client, "Unexpected client error", e.message ?: e.javaClass.simpleName)))
    }

    private class ProblemThrowable(val problem: Problem) : Exception(problem.detail)

    private fun <T> Result<T>.fold(ok: (T) -> Section<T>, bad: (Problem) -> Section<T>): Section<T> =
        exceptionOrNull()?.let { bad((it as ProblemThrowable).problem) } ?: ok(getOrThrow())

    /** An expired session shows everywhere at once, not only on the screen that hit it. */
    private fun afterProblem(s: InfinityState, error: Throwable?): InfinityState {
        val p = (error as? ProblemThrowable)?.problem ?: return s
        return if (p.kind == ProblemKind.SignedOut) s.copy(identity = s.identity.copy(problem = p, data = null)) else s
    }

    fun loadIdentity() = load({ it.identity }, { s, v -> s.copy(identity = v) }) { repo.identity() }

    fun loadOverview() {
        loadIdentity()
        load({ it.overview }, { s, v -> s.copy(overview = v) }) { repo.overview() }
    }

    fun loadDatasets() = load({ it.datasets }, { s, v -> s.copy(datasets = v) }) { repo.datasets() }
    fun loadCycles() = load({ it.cycles }, { s, v -> s.copy(cycles = v) }) { repo.cycles() }
    fun loadCompute() = load({ it.compute }, { s, v -> s.copy(compute = v) }) { repo.compute() }
    /** The catalogue is static on the backend: once loaded it is not requested again. */
    fun loadTemplates() {
        if (_state.value.templates.data != null) return
        load({ it.templates }, { s, v -> s.copy(templates = v) }) { repo.templates() }
    }
    fun loadStrategies() = load({ it.strategies }, { s, v -> s.copy(strategies = v) }) { repo.strategies(null) }
    fun loadImprovements() = load({ it.improvements }, { s, v -> s.copy(improvements = v) }) { repo.improvements() }
    fun openImprovement(id: String) = load({ it.improvement }, { s, v -> s.copy(improvement = v) }) { repo.improvement(id) }
    fun loadPrograms() = load({ it.programs }, { s, v -> s.copy(programs = v) }) { repo.programs() }
    fun openProgram(id: String) = load({ it.program }, { s, v -> s.copy(program = v) }) { repo.program(id) }
    fun loadQuestions() = load({ it.questions }, { s, v -> s.copy(questions = v) }) { repo.questions() }

    fun loadHypotheses(classification: String? = _state.value.hypothesisFilter) {
        if (classification != _state.value.hypothesisFilter) {
            _state.update { it.copy(hypothesisFilter = classification, hypotheses = it.hypotheses.copy(loading = false)) }
        }
        load({ it.hypotheses }, { s, v -> s.copy(hypotheses = v) }, { it.hypothesisFilter == classification }) {
            repo.hypotheses(classification)
        }
    }

    fun loadVerifications(verdict: String? = _state.value.verdictFilter) {
        if (verdict != _state.value.verdictFilter) {
            _state.update { it.copy(verdictFilter = verdict, verifications = it.verifications.copy(loading = false)) }
        }
        load({ it.verifications }, { s, v -> s.copy(verifications = v) }, { it.verdictFilter == verdict }) {
            val (rows, vocab) = repo.verifications(verdict)
            _state.update { it.copy(evidenceVocabulary = vocab) }
            rows
        }
    }

    fun loadHoldouts() = load({ it.holdouts }, { s, v -> s.copy(holdouts = v) }) { repo.holdouts() }
    fun loadContradictions() = load({ it.contradictions }, { s, v -> s.copy(contradictions = v) }) { repo.contradictions() }
    fun loadCalibrations() = load({ it.calibrations }, { s, v -> s.copy(calibrations = v) }) { repo.calibrations() }
    fun loadMethods() = load({ it.methods }, { s, v -> s.copy(methods = v) }) { repo.methods() }

    fun openFinding(recordId: String) {
        if (_state.value.findingId != recordId) {
            _state.update { it.copy(findingId = recordId, finding = Section(), verifyErrors = emptyList()) }
        }
        load({ it.finding }, { s, v -> s.copy(finding = v) }, { it.findingId == recordId }) { repo.finding(recordId) }
    }

    fun openVerification(runId: String) {
        if (_state.value.verificationRunId != runId) {
            _state.update { it.copy(verificationRunId = runId, verification = Section()) }
        }
        load({ it.verification }, { s, v -> s.copy(verification = v) }, { it.verificationRunId == runId }) {
            repo.verification(runId)
        }
    }

    fun openGraph(recordId: String, depth: Int = _state.value.graphDepth) {
        val d = depth.coerceIn(0, MaxDepth)
        if (_state.value.graphRoot != recordId || _state.value.graphDepth != d) {
            _state.update { it.copy(graphRoot = recordId, graphDepth = d, graph = it.graph.copy(loading = false)) }
        }
        load({ it.graph }, { s, v -> s.copy(graph = v) }, { it.graphRoot == recordId && it.graphDepth == d }) {
            repo.graph(recordId, d)
        }
    }

    fun onSearchQuery(q: String) = _state.update { it.copy(searchQuery = q.take(200)) }

    fun search() {
        val q = _state.value.searchQuery.trim()
        if (q.isEmpty()) return
        _state.update { it.copy(searchHits = it.searchHits.copy(loading = false)) }
        load({ it.searchHits }, { s, v -> s.copy(searchHits = v) }, { it.searchQuery.trim() == q }) { repo.search(q) }
    }

    fun loadRuns() = load({ it.runs }, { s, v -> s.copy(runs = v) }) { repo.runs() }

    fun selectRun(runId: String?) {
        _state.update { it.copy(selectedRun = runId, steps = Section()) }
        if (runId != null) {
            load({ it.steps }, { s, v -> s.copy(steps = v) }, { it.selectedRun == runId }) { repo.steps(runId) }
        }
    }

    // ------------------------------------------------------------ polling
    /**
     * Refreshes one verification until its report exists and its workflow run
     * is terminal. Call from a lifecycle-aware scope: the caller's
     * cancellation stops it. Backs off after errors.
     */
    suspend fun watchVerification(runId: String) {
        var wait = PollMs
        while (true) {
            val r = attempt { repo.verification(runId) }
            if (_state.value.verificationRunId != runId) return
            val detail = r.getOrNull()
            _state.update { s ->
                if (s.verificationRunId != runId) s
                else afterProblem(
                    s.copy(verification = r.fold({ Section(it, false, null, now()) }, { p -> s.verification.copy(problem = p) })),
                    r.exceptionOrNull(),
                )
            }
            if (detail != null) {
                val exec = detail.execution
                if (detail.done && (exec == null || InfinityVocabulary.isTerminal(exec.status))) return
                if (exec != null && InfinityVocabulary.isTerminal(exec.status) && !detail.done) return
                wait = PollMs
            } else {
                val p = (r.exceptionOrNull() as ProblemThrowable).problem
                if (p.kind in StopPolling) return
                wait = (wait * 2).coerceAtMost(MaxBackoffMs)
            }
            sleep(wait)
        }
    }

    /** Refreshes the run list while any Infinity run is still active. */
    suspend fun watchRuns() {
        var wait = PollMs
        while (true) {
            val r = attempt { repo.runs() }
            _state.update { s ->
                afterProblem(s.copy(runs = r.fold({ Section(it, false, null, now()) }, { p -> s.runs.copy(problem = p) })), r.exceptionOrNull())
            }
            val rows = r.getOrNull()
            if (rows != null) {
                if (rows.none { !InfinityVocabulary.isTerminal(it.status) }) return
                wait = PollMs
            } else {
                if ((r.exceptionOrNull() as ProblemThrowable).problem.kind in StopPolling) return
                wait = (wait * 2).coerceAtMost(MaxBackoffMs)
            }
            sleep(wait)
        }
    }

    // ------------------------------------------------------------ forms
    fun editCycleForm(change: (CycleForm) -> CycleForm) =
        _state.update { it.copy(cycleForm = change(it.cycleForm), cycleErrors = emptyList()) }

    fun editVerifyForm(change: (VerifyForm) -> VerifyForm) =
        _state.update { it.copy(verifyForm = change(it.verifyForm), verifyErrors = emptyList()) }

    fun dismissMessage() = _state.update { it.copy(message = null) }

    // ------------------------------------------------------------ actions
    private fun act(key: String, block: suspend () -> Pair<String, Tone>, after: () -> Unit = {}) {
        var claimed = false
        _state.update { s ->
            if (key in s.busy) s else s.copy(busy = s.busy + key).also { claimed = true }
        }
        if (!claimed) return
        scope.launch {
            val r = attempt(block)
            _state.update { s ->
                val (text, tone) = r.getOrNull() ?: (r.exceptionOrNull() as ProblemThrowable).problem.let { "${it.title}: ${it.detail}" to Tone.Failure }
                afterProblem(s.copy(busy = s.busy - key, message = Message(++messageId, text, tone)), r.exceptionOrNull())
            }
            if (r.isSuccess) after()
        }
    }

    fun startCycle() {
        val (request, errors) = validateCycle(_state.value.cycleForm)
        if (request == null) {
            _state.update { it.copy(cycleErrors = errors) }
            return
        }
        act(ActionCycle, {
            val s = repo.startCycle(request)
            startedText("Cycle", s) to Tone.Info
        }) {
            loadRuns()
            loadCompute()
        }
    }

    fun startVerification(recordId: String) {
        val (request, errors) = validateVerify(recordId, _state.value.verifyForm)
        if (request == null) {
            _state.update { it.copy(verifyErrors = errors) }
            return
        }
        act("$ActionVerify:$recordId", {
            val s = repo.startVerification(request)
            s.runId?.let { id ->
                _state.update { it.copy(verificationRunId = id, verification = Section(), startedVerifications = it.startedVerifications + (recordId to id)) }
            }
            startedText("Verification ${s.runId.orEmpty()}", s) to Tone.Info
        }) {
            loadRuns()
        }
    }

    /** M15: the backend checks the M9 gate; a refusal comes back as a failure message with its reasons. */
    fun invent(recordId: String) = act("$ActionInvent:$recordId", {
        val s = repo.startInvention(recordId)
        startedText("Strategy invention ${s.runId.orEmpty()}", s) to Tone.Info
    }) {
        loadRuns()
        loadStrategies()
    }

    /** M16: the gate runs only in the Docker sandbox; a blocked gate is shown as blocked, not as a result. */
    fun evaluateImprovement(id: String) = act("$ActionGate:$id", {
        val s = repo.evaluateImprovement(id)
        startedText("Sandbox gate", s) to Tone.Info
    }) {
        loadRuns()
        openImprovement(id)
    }

    /** M16: a human decision; nothing is applied. A blank reason is not sent. */
    fun decideImprovement(id: String, decision: String, reason: String) {
        if (reason.isBlank() || decision !in ImprovementDecisions) {
            _state.update { it.copy(message = Message(++messageId, "A decision needs approve or reject and a reason.", Tone.Failure)) }
            return
        }
        act("$ActionDecide:$id", {
            val d = repo.decideImprovement(id, decision, reason.trim())
            val text = if (d.decision == "approve") "Approved as ${d.version}. Nothing was applied: a person applies the patch."
            else "Rejected. The proposal stays on record."
            text to Tone.Info
        }) {
            loadImprovements()
            openImprovement(id)
        }
    }

    /** M25: the backend checks the feed and every field again; nothing runs until a feed snapshot arrives. */
    fun createProgram(request: ProgramRequest) {
        val problems = request.problems()
        if (problems.isNotEmpty()) {
            _state.update { it.copy(message = Message(++messageId, problems.joinToString(" "), Tone.Failure)) }
            return
        }
        act(ActionProgramCreate, {
            val p = repo.createProgram(request.copy(feedId = request.feedId.trim()))
            "Programme ${p.id} created on feed ${p.feedId} (${p.instrument} ${p.timeframe}). It runs a round when " +
                "the feed records a new snapshot." to Tone.Info
        }) {
            loadPrograms()
        }
    }

    /** M25: pause, resume or stop (the UI confirms stop, which is final). */
    fun controlProgram(id: String, action: String, reason: String = "") {
        if (action !in ProgramActions) return
        act("$ActionProgram:$id", {
            val p = repo.controlProgram(id, action, reason.trim().take(300))
            "Programme ${p.id} is now ${p.status} (backend confirmed)." to Tone.Info
        }) {
            reloadProgram(id)
        }
    }

    /** M25: one step now; what it did shows in the programme once the worker finishes. */
    fun stepProgram(id: String) = act("$ActionProgram:$id", {
        val s = repo.stepProgram(id)
        startedText("Programme step", s) to Tone.Info
    }) {
        loadRuns()
        reloadProgram(id)
    }

    private fun reloadProgram(id: String) {
        _state.update { it.copy(programs = it.programs.copy(loading = false), program = it.program.copy(loading = false)) }
        loadPrograms()
        openProgram(id)
    }

    fun reproduce(reportId: String) = act("$ActionReproduce:$reportId", {
        val r = repo.reproduce(reportId)
        val tone = if (r.verdict == "reproduced") Tone.Verified else Tone.Uncertain
        "Reproduction of $reportId: ${r.verdict} (record ${r.recordId}; result hash " +
            "${r.originalHash.take(12)} → ${r.newHash.take(12)})." to tone
    }) {
        _state.value.findingId?.let { id -> _state.update { it.copy(finding = it.finding.copy(loading = false)) }; openFinding(id) }
    }

    /** Pause, resume or cancel a Phase 10 run. The UI confirms cancel before calling this. */
    fun control(runId: String, action: String) {
        if (action !in RunActions) return
        val actor = _state.value.identity.data?.name?.takeIf { it.isNotBlank() } ?: "android"
        act("$ActionControl:$runId", {
            val run = repo.control(runId, action, actor)
            "Run ${run.id} is now ${run.status} (backend confirmed)." to Tone.Info
        }) {
            loadRuns()
            _state.value.verificationRunId?.let { id ->
                _state.update { it.copy(verification = it.verification.copy(loading = false)) }
                openVerification(id)
            }
        }
    }

    private fun startedText(what: String, s: Started): String =
        if (s.created) "$what accepted by the backend: workflow run ${s.workflowRunId} is ${s.status}. " +
            "Results appear when the worker finishes."
        else "$what: the same request was already submitted in this minute; run ${s.workflowRunId} " +
            "(${s.status}) is reused, nothing new was started."

    companion object {
        const val PollMs = 3_000L
        const val MaxBackoffMs = 30_000L
        const val MaxDepth = 4
        const val ActionCycle = "cycle"
        const val ActionVerify = "verify"
        const val ActionReproduce = "reproduce"
        const val ActionInvent = "invent"
        const val ActionGate = "gate"
        const val ActionDecide = "decide"
        val ImprovementDecisions = setOf("approve", "reject")
        const val ActionProgram = "program"
        const val ActionProgramCreate = "program-create"
        val ProgramActions = setOf("pause", "resume", "stop")
        const val ActionControl = "control"
        val RunActions = setOf("pause", "resume", "cancel")
        private val StopPolling = setOf(ProblemKind.SignedOut, ProblemKind.Forbidden, ProblemKind.NotFound, ProblemKind.NotConfigured)
    }
}

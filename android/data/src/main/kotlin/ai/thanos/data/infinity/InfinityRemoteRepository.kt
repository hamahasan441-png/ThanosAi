package ai.thanos.data.infinity

import ai.thanos.core.network.CycleRequestBody
import ai.thanos.core.network.DiscoveryApi
import ai.thanos.core.network.InfinityApi
import ai.thanos.core.network.SecurityApi
import ai.thanos.core.network.VerificationRequestBody
import ai.thanos.core.network.VerifyConfigBody
import ai.thanos.core.network.WorkflowApi
import ai.thanos.core.network.apiFailure
import ai.thanos.core.network.controlRun
import ai.thanos.core.network.formatNumber
import ai.thanos.core.network.jsonObject
import ai.thanos.domain.infinity.ActivityItem
import ai.thanos.domain.infinity.Badge
import ai.thanos.domain.infinity.CalibrationRow
import ai.thanos.domain.infinity.ContradictionRow
import ai.thanos.domain.infinity.ComputeView
import ai.thanos.domain.infinity.TemplateCatalogue
import ai.thanos.domain.infinity.StrategyBook
import ai.thanos.core.network.InventRequestBody
import ai.thanos.core.network.ImprovementDecisionBody
import ai.thanos.core.network.ProgramControlBody
import ai.thanos.core.network.ProgramRequestBody
import ai.thanos.domain.infinity.ImprovementBook
import ai.thanos.domain.infinity.ImprovementDecision
import ai.thanos.domain.infinity.ImprovementDetail
import ai.thanos.domain.infinity.ProgramBook
import ai.thanos.domain.infinity.ProgramRequest
import ai.thanos.domain.infinity.ProgramView
import ai.thanos.domain.infinity.CycleRequest
import ai.thanos.domain.infinity.CycleSummary
import ai.thanos.domain.infinity.DatasetOption
import ai.thanos.domain.infinity.EvidenceOverview
import ai.thanos.domain.infinity.Fact
import ai.thanos.domain.infinity.FindingDetail
import ai.thanos.domain.infinity.GraphView
import ai.thanos.domain.infinity.HealthItem
import ai.thanos.domain.infinity.HealthState
import ai.thanos.domain.infinity.HoldoutState
import ai.thanos.domain.infinity.HoldoutView
import ai.thanos.domain.infinity.HypothesisRow
import ai.thanos.domain.infinity.IdentityView
import ai.thanos.domain.infinity.InfinityException
import ai.thanos.domain.infinity.InfinityRepository
import ai.thanos.domain.infinity.InfinityVocabulary as V
import ai.thanos.domain.infinity.MethodRow
import ai.thanos.domain.infinity.OverviewData
import ai.thanos.domain.infinity.QuestionRow
import ai.thanos.domain.infinity.Reproduction
import ai.thanos.domain.infinity.RunRow
import ai.thanos.domain.infinity.SearchRow
import ai.thanos.domain.infinity.Started
import ai.thanos.domain.infinity.Target
import ai.thanos.domain.infinity.Tone
import ai.thanos.domain.infinity.VerificationDetail
import ai.thanos.domain.infinity.VerificationRow
import ai.thanos.domain.infinity.VerifyRequest
import kotlin.coroutines.cancellation.CancellationException
import kotlinx.coroutines.async
import kotlinx.coroutines.coroutineScope

/** The Infinity workflows registered by backend/app/services/infinity_runtime.py. */
val InfinityWorkflows = listOf("infinity.cycle", "infinity.verify", "infinity.calibrate")

/**
 * InfinityRepository over the real backend: /infinity, the Phase 10 run
 * routes for Infinity workflows, /discovery/datasets for the dataset picker
 * and /identity/me for who is signed in. Every failure becomes an
 * InfinityException carrying the backend's own code.
 */
class InfinityRemoteRepository(
    private val api: InfinityApi,
    private val workflows: WorkflowApi,
    private val discovery: DiscoveryApi,
    private val security: SecurityApi,
) : InfinityRepository {

    private suspend fun <T> call(block: suspend () -> T): T = try {
        block()
    } catch (e: CancellationException) {
        throw e
    } catch (e: InfinityException) {
        throw e
    } catch (e: Exception) {
        throw InfinityException(problemOf(apiFailure(e)))
    }

    /** A part of a composite screen that may fail on its own; the failure is reported, not hidden. */
    private suspend fun <T> optional(block: suspend () -> T): Result<T> = try {
        Result.success(block())
    } catch (e: CancellationException) {
        throw e
    } catch (e: Exception) {
        Result.failure(InfinityException(problemOf(apiFailure(e))))
    }

    private fun Result<*>.why(): String =
        ((exceptionOrNull() as? InfinityException)?.problem)?.let { "${it.title}: ${it.detail}" } ?: ""

    override suspend fun identity(): IdentityView = call {
        val me = security.me()
        IdentityView(
            name = me.name,
            role = me.role,
            canWriteResearch = "research:write" in me.permissions || "*" in me.permissions,
            canControlWorkflows = "workflow:write" in me.permissions || "*" in me.permissions,
        )
    }

    override suspend fun overview(): OverviewData = coroutineScope {
        val statusAsync = async { call { api.status() } }
        val verAsync = async { optional { api.verifications(limit = 200) } }
        val holdAsync = async { optional { api.holdouts() } }
        val conAsync = async { optional { api.contradictions(limit = 200) } }
        val cycAsync = async { optional { api.cycles(limit = 20) } }
        val sysAsync = async { optional { workflows.system() } }
        val runsAsync = async { optional { infinityRuns(limit = 20) } }
        val status = statusAsync.await()
        val ver = verAsync.await()
        val hold = holdAsync.await()
        val con = conAsync.await()
        val cyc = cycAsync.await()
        val sys = sysAsync.await()
        val runs = runsAsync.await()
        val notes = mutableListOf<String>()

        val health = mutableListOf(HealthItem("Backend API", HealthState.Operational, "GET /infinity/status answered"))
        health += if (status.configured) {
            HealthItem("Infinity runtime", HealthState.Operational,
                "knowledge store reachable; cycle budget ${status.cycleSeconds?.let(::formatNumber) ?: "—"} s, max rows ${status.maxRows ?: "—"}")
        } else {
            HealthItem("Infinity runtime", HealthState.NotConfigured, "THANOS_RESEARCH_DATA_PATH is not set on the backend")
        }
        health += sys.getOrNull()?.let { s ->
            when {
                s.database == "not_configured" || s.status == "not_configured" ->
                    HealthItem("Workflow worker", HealthState.NotConfigured, "workflow database not configured: cycles and verifications cannot run")
                s.workers.isEmpty() || s.activeWorkers == 0 ->
                    HealthItem("Workflow worker", HealthState.Degraded, "no active worker: submitted runs stay queued")
                s.queue.status == "unavailable" ->
                    HealthItem("Workflow worker", HealthState.Degraded, "queue unavailable: ${s.queue.reason}")
                else -> HealthItem("Workflow worker", HealthState.Operational, "${s.activeWorkers} active worker(s), queue ${s.queue.mode}")
            }
        } ?: HealthItem("Workflow worker", HealthState.Unavailable, sys.why())

        val runRows = runs.getOrNull().orEmpty()
        val running = runRows.count { it.state == HealthState.Running }
        val queued = runRows.count { it.state == HealthState.Queued }
        val paused = runRows.count { it.state == HealthState.Paused }
        val lastCycle = runRows.firstOrNull { it.workflowId == "infinity.cycle" }
        health += if (lastCycle != null) {
            HealthItem("Latest cycle run", lastCycle.state, "${lastCycle.id} ${lastCycle.status} (created ${ai.thanos.domain.infinity.formatUtc(lastCycle.createdAt)})")
        } else {
            HealthItem("Latest cycle run", HealthState.Unknown, runs.why().ifEmpty { "no Infinity cycle run in the recent run list" })
        }

        val g = status.graph
        val byKind = g?.byKind.orEmpty()
        val holdouts = hold.getOrNull()?.holdouts.orEmpty().map(::holdoutView)
        val contradictions = con.getOrNull()?.contradictions.orEmpty()
        val verifications = ver.getOrNull()
        val cycles = cyc.getOrNull()?.cycles.orEmpty()
        listOf("verification reports" to ver, "holdouts" to hold, "contradictions" to con, "cycles" to cyc, "workflow runs" to runs)
            .filter { it.second.isFailure }
            .forEach { notes += "${it.first} unavailable — ${it.second.why()}" }

        val counts = listOfNotNull(
            g?.let { Fact("Records in the knowledge graph", it.records.toString()) },
            Fact("Hypotheses", (byKind["hypothesis"] ?: 0).toString()),
            Fact("Findings (relations + equations)", ((byKind["information_relation"] ?: 0) + (byKind["equation"] ?: 0)).toString()),
            Fact("Rejected findings", (byKind["rejected_finding"] ?: 0).toString()),
            Fact("Verification reports", (byKind["verification_report"] ?: 0).toString()),
            if (cyc.isSuccess) Fact("Cycle reports (latest 20 listed)", cycles.size.toString()) else null,
            if (runs.isSuccess) Fact("Infinity runs running / queued / paused", "$running / $queued / $paused") else null,
        )
        val verdictCounts = verifications?.verifications.orEmpty().groupingBy { it.verdict }.eachCount()
        val holdoutFacts = if (hold.isSuccess) listOf(
            Fact("Registered holdouts", holdouts.size.toString()),
            Fact("Configurations left (all holdouts)", holdouts.sumOf { it.left }.toString()),
            Fact("Untouched / accessed / exhausted / invalid",
                HoldoutState.entries.joinToString(" / ") { st -> holdouts.count { it.state == st }.toString() }),
        ) else emptyList()

        val recent = buildList {
            cycles.forEach { c ->
                add(ActivityItem("cycle report", c.createdAt, "${c.dataset}: ${c.candidates} candidates, ${c.questionsRun} questions",
                    null, c.cycleId, null, Target.Cycle(c.recordId)))
            }
            verifications?.verifications.orEmpty().forEach { v ->
                add(ActivityItem("verification report", v.createdAt, v.subject, null, null, V.verdict(v.verdict), Target.Verification(v.runId)))
            }
            holdouts.forEach { h ->
                h.accesses.forEach { a ->
                    add(ActivityItem("holdout access", a.at, "${h.dataset}: ${a.outcome}${if (a.repeat) " (repeat, served from record)" else ""}",
                        h.instrument, null, Badge(a.outcome, Tone.Advanced), Target.Holdout(h.id)))
                }
            }
            runRows.forEach { r ->
                add(ActivityItem("workflow run", r.createdAt, "${r.workflowId} ${r.id}", null, null,
                    Badge(r.status, V.healthTone(r.state)), Target.Run(r.id)))
            }
        }.sortedByDescending { it.at }.take(RecentLimit)

        val latestDerived = cycles.firstOrNull { it.derivedFeatures != null }?.derivedFeatures
        val capabilities = listOfNotNull(
            Fact("Question kinds accepted by POST /infinity/cycles", V.questionKinds.joinToString()),
            verifications?.let { Fact("Verification stages (from the backend)", it.stages.joinToString()) },
            verifications?.let { Fact("Verdicts (from the backend)", it.verdicts.joinToString()) },
            Fact("Discovery methods", status.methods.entries.joinToString { "${it.key} v${it.value.version}" }),
            latestDerived?.let { Fact("Derived features in the latest M10 cycle", it.built.joinToString().ifEmpty { "none" }) },
            Fact("Never assigned by a cycle", status.neverAssignedByACycle.joinToString()),
            Fact("Evidence levels defined", status.evidenceLevels.entries.joinToString { "${it.key} ${it.value}" }),
        )
        if (status.evidenceLevelsNote.isNotBlank()) notes += status.evidenceLevelsNote
        notes += "Backend health says whether the system runs. It says nothing about whether any finding is valid; " +
            "that is the verification verdict."

        OverviewData(
            health = health,
            counts = counts,
            graphByKind = bars(byKind) { Tone.Neutral },
            verdicts = bars(verdictCounts) { V.verdict(it).tone },
            classifications = bars(g?.byEpistemicStatus.orEmpty()) { if (it == "rejected_claim") Tone.Failure else Tone.Neutral },
            holdouts = holdoutFacts,
            openContradictions = contradictions.count { it.resolution == "open" },
            recent = recent,
            capabilities = capabilities,
            notes = notes,
        )
    }

    override suspend fun datasets(): List<DatasetOption> = call {
        discovery.datasets().datasets.filter { it.accepted }.map(::datasetOption)
    }

    override suspend fun startCycle(request: CycleRequest): Started = call {
        val s = api.startCycle(
            CycleRequestBody(request.datasets, request.maxQuestions, request.seed, request.kinds, request.crossSources,
                parallelism = request.parallelism, isolation = request.isolation, templates = request.templates),
        )
        Started(s.created, s.runId, s.workflowRunId, s.status)
    }

    override suspend fun compute(): ComputeView = call { computeView(api.compute()) }

    override suspend fun templates(): TemplateCatalogue = call { templateCatalogue(api.templates()) }

    override suspend fun strategies(recordId: String?): StrategyBook =
        call { strategyBook(api.strategies(recordId = recordId, limit = 100)) }

    override suspend fun startInvention(recordId: String): Started = call {
        val s = api.startInvention(InventRequestBody(recordId))
        Started(s.created, s.runId, s.workflowRunId, s.status)
    }

    override suspend fun improvements(): ImprovementBook = call { improvementBook(api.improvements(limit = 100)) }

    override suspend fun improvement(id: String): ImprovementDetail = call { improvementDetail(api.improvement(id)) }

    override suspend fun evaluateImprovement(id: String): Started = call {
        val s = api.evaluateImprovement(id)
        Started(s.created, s.runId, s.workflowRunId, s.status)
    }

    override suspend fun decideImprovement(id: String, decision: String, reason: String): ImprovementDecision =
        call { improvementDecision(api.decideImprovement(id, ImprovementDecisionBody(decision, reason)).decision) }

    override suspend fun programs(): ProgramBook = call { programBook(api.programs(limit = 100)) }

    override suspend fun program(id: String): ProgramView = call { programView(api.program(id)) }

    override suspend fun createProgram(request: ProgramRequest): ProgramView = call {
        programView(api.createProgram(ProgramRequestBody(
            feedId = request.feedId,
            candidates = request.candidates,
            holdoutRows = request.holdoutRows,
            maxRounds = request.maxRounds,
        )))
    }

    override suspend fun controlProgram(id: String, action: String, reason: String): ProgramView =
        call { programView(api.controlProgram(id, action, ProgramControlBody(reason))) }

    override suspend fun stepProgram(id: String): Started = call {
        val s = api.stepProgram(id)
        Started(s.created, s.runId, s.workflowRunId, s.status)
    }

    override suspend fun cycles(): List<CycleSummary> = call { api.cycles(limit = 50).cycles.map(::cycleSummary) }

    override suspend fun questions(): List<QuestionRow> = call { api.questions(limit = 200).questions.map(::questionRow) }

    override suspend fun hypotheses(classification: String?): List<HypothesisRow> = call {
        api.hypotheses(classification = classification, limit = 500).hypotheses.map(::hypothesisRow)
    }

    override suspend fun verifications(verdict: String?): Pair<List<VerificationRow>, EvidenceOverview> = call {
        verificationRows(api.verifications(verdict = verdict, limit = 200))
    }

    override suspend fun verification(runId: String): VerificationDetail = call { verificationDetail(api.verification(runId)) }

    override suspend fun startVerification(request: VerifyRequest): Started = call {
        val s = api.startVerification(
            VerificationRequestBody(
                request.recordId,
                VerifyConfigBody(
                    alpha = request.alpha,
                    permutations = request.permutations,
                    cvFolds = request.cvFolds,
                    cvPermutations = request.cvPermutations,
                    maxRows = request.maxRows,
                    window = request.window,
                    seed = request.seed,
                    holdoutId = request.holdoutId,
                    dataset = request.dataset,
                ),
            ),
        )
        Started(s.created, s.runId, s.workflowRunId, s.status)
    }

    override suspend fun reproduce(reportId: String): Reproduction = call {
        val r = api.reproduce(reportId)
        Reproduction(r.verdict, r.recordId, r.originalHash, r.newHash)
    }

    override suspend fun holdouts(): List<HoldoutView> = call { api.holdouts().holdouts.map(::holdoutView) }

    override suspend fun contradictions(): List<ContradictionRow> = call {
        api.contradictions(limit = 200).contradictions.map(::contradictionRow)
    }

    override suspend fun calibrations(): List<CalibrationRow> = call { api.calibrations(limit = 20).calibrations.map(::calibrationRow) }

    override suspend fun methods(): List<MethodRow> = call { methodRows(api.metaPerformance()) }

    override suspend fun graph(recordId: String, depth: Int): GraphView = call {
        graphView(api.record(recordId, depth.coerceIn(0, 4)).neighbourhood, depth)
    }

    override suspend fun search(query: String): List<SearchRow> = call { api.search(query.take(200), limit = 50).results.map(::searchRow) }

    override suspend fun finding(recordId: String): FindingDetail = coroutineScope {
        val detail = call { api.record(recordId, depth = 2) }
        val nodes = detail.neighbourhood.nodes
        val hypNode = nodes.firstOrNull { it.kind == "hypothesis" && it.distance == 1 }
        val qNode = nodes.filter { it.kind == "research_question" }.minByOrNull { it.distance }
        val hyp = hypNode?.let { async { optional { api.record(it.recordId, depth = 0).record } } }
        val question = qNode?.let { async { optional { api.record(it.recordId, depth = 0).record } } }
        val ver = async { call { api.verifications(recordId = recordId, limit = 50) } }
        val cons = async { optional { api.contradictions(limit = 200).contradictions } }
        val list = ver.await()
        val rows = list.verifications.map { verificationRow(it, list.stages) }.sortedByDescending { it.at }
        val latest = rows.firstOrNull()?.let { optional { api.verification(it.runId) }.getOrNull() }
        val subject = ai.thanos.core.network.jsonString(detail.record.payload, "subject")
        findingDetail(
            record = detail.record,
            verified = detail.verified,
            hypothesis = hyp?.await()?.getOrNull()?.payload?.let { jsonObject(it, "hypothesis") },
            question = question?.await()?.getOrNull(),
            verifications = rows,
            latest = latest,
            contradictions = cons.await().getOrNull().orEmpty().filter { subject != null && it.subject == subject },
        )
    }

    private suspend fun infinityRuns(limit: Int): List<RunRow> = coroutineScope {
        InfinityWorkflows.map { id -> async { workflows.runs(limit = limit, workflowId = id).runs } }
            .flatMap { it.await() }
            .sortedByDescending { it.createdAt }
            .map(::runRow)
    }

    override suspend fun runs(): List<RunRow> = call { infinityRuns(limit = 30) }

    override suspend fun steps(runId: String): List<String> = call {
        workflows.steps(runId).steps.map { step ->
            val attempts = step.attempts.joinToString(", ") { a ->
                "#${a.attempt} ${a.kind} ${a.status}" + (a.durationMs?.let { " ${it}ms" } ?: "") + (a.errorCategory?.let { " ($it)" } ?: "")
            }
            "${step.stepId} [${step.type}] ${step.status}" +
                (if (step.outcomeUncertain) " OUTCOME UNCERTAIN" else "") +
                (step.error?.let { " — ${it.category}: ${it.message}" } ?: "") +
                if (attempts.isEmpty()) "" else " | $attempts"
        }
    }

    override suspend fun control(runId: String, action: String, actor: String): RunRow = call {
        runRow(workflows.controlRun(runId, action, actor.take(64)))
    }

    private companion object {
        const val RecentLimit = 25
    }
}

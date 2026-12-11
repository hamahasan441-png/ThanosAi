package ai.thanos.data.infinity

import ai.thanos.core.network.ApiFailure
import ai.thanos.core.network.CalibrationReportDto
import ai.thanos.core.network.ContradictionDto
import ai.thanos.core.network.CycleReportDto
import ai.thanos.core.network.DatasetSummaryDto
import ai.thanos.core.network.HoldoutDto
import ai.thanos.core.network.InfinityHypothesisDto
import ai.thanos.core.network.MetaPerformanceDto
import ai.thanos.core.network.NeighbourhoodDto
import ai.thanos.core.network.QuestionDto
import ai.thanos.core.network.SearchHitDto
import ai.thanos.core.network.VerificationDetailDto
import ai.thanos.core.network.VerificationListDto
import ai.thanos.core.network.VerificationSummaryDto
import ai.thanos.core.network.WorkflowRunDto
import ai.thanos.core.network.formatNumber
import ai.thanos.core.network.jsonObject
import ai.thanos.core.network.jsonPairs
import ai.thanos.core.network.jsonString
import ai.thanos.core.network.jsonText
import ai.thanos.domain.infinity.AccessRow
import ai.thanos.domain.infinity.Badge
import ai.thanos.domain.infinity.CalibrationRow
import ai.thanos.domain.infinity.ClaimView
import ai.thanos.domain.infinity.ClockView
import ai.thanos.domain.infinity.ContradictionRow
import ai.thanos.domain.infinity.CountBar
import ai.thanos.domain.infinity.CycleSummary
import ai.thanos.domain.infinity.DatasetOption
import ai.thanos.domain.infinity.EvidenceOverview
import ai.thanos.domain.infinity.ExecutionView
import ai.thanos.domain.infinity.Fact
import ai.thanos.domain.infinity.GraphEdge
import ai.thanos.domain.infinity.GraphNode
import ai.thanos.domain.infinity.GraphView
import ai.thanos.domain.infinity.HoldoutState
import ai.thanos.domain.infinity.HoldoutView
import ai.thanos.domain.infinity.HypothesisRow
import ai.thanos.domain.infinity.InfinityVocabulary as V
import ai.thanos.domain.infinity.MethodRow
import ai.thanos.domain.infinity.Problem
import ai.thanos.domain.infinity.ProblemKind
import ai.thanos.domain.infinity.QuestionRow
import ai.thanos.domain.infinity.Relation
import ai.thanos.domain.infinity.ResultRow
import ai.thanos.domain.infinity.RunRow
import ai.thanos.domain.infinity.SearchRow
import ai.thanos.domain.infinity.StageCell
import ai.thanos.domain.infinity.Tone
import ai.thanos.domain.infinity.VerificationDetail
import ai.thanos.domain.infinity.VerificationRow
import ai.thanos.domain.infinity.formatUtc
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.intOrNull

// Pure DTO -> display mapping, unit-tested against trimmed real responses.

/** The backend's failure, said plainly; codes are the backend's own. */
fun problemOf(f: ApiFailure): Problem {
    val detail = listOf(f.code, f.message).filter { it.isNotBlank() }.joinToString(": ")
    return when {
        f.code == "offline" -> Problem(ProblemKind.Offline, "Backend unreachable",
            "No response from the backend. Showing the last data received, if any.")
        f.code == "client_error" -> Problem(ProblemKind.Client, "Client error", f.message)
        f.httpStatus == 401 -> Problem(ProblemKind.SignedOut, "Signed out or session expired",
            "The backend refused the session ($detail). The stored token was cleared; sign in again in Security.")
        f.httpStatus == 403 -> Problem(ProblemKind.Forbidden, "Not permitted", detail)
        f.httpStatus == 404 -> Problem(ProblemKind.NotFound, "Not found", detail)
        f.httpStatus == 409 -> Problem(ProblemKind.Conflict, "Refused by the backend", detail)
        f.httpStatus == 400 || f.httpStatus == 422 -> Problem(ProblemKind.Invalid, "Request rejected", detail)
        f.httpStatus == 429 -> Problem(ProblemKind.RateLimited, "Rate limited", detail)
        f.httpStatus == 503 -> Problem(ProblemKind.NotConfigured, "Not configured on the backend", detail)
        else -> Problem(ProblemKind.Server, "Backend error", detail.ifEmpty { "HTTP ${f.httpStatus}" })
    }
}

fun datasetOption(d: DatasetSummaryDto) = DatasetOption(
    label = "${d.datasetId}@${d.version}",
    instrument = d.instrument,
    timeframe = d.timeframe,
    rows = d.rows,
)

fun bars(counts: Map<String, Int>, tone: (String) -> Tone): List<CountBar> =
    counts.entries.sortedByDescending { it.value }.map { CountBar(it.key, it.value, tone(it.key)) }

fun cycleSummary(c: CycleReportDto): CycleSummary {
    val kinds = (c.config["kinds"] as? JsonArray)?.mapNotNull { (it as? JsonPrimitive)?.content }
    val d = c.derivedFeatures
    return CycleSummary(
        recordId = c.recordId,
        cycleId = c.cycleId,
        dataset = c.dataset,
        at = c.createdAt,
        facts = listOfNotNull(
            Fact("Created", formatUtc(c.createdAt)),
            c.seconds?.let { Fact("Duration", "${formatNumber(it)} s") },
            Fact("Questions run", "${c.questionsRun} of ${c.questionsGenerated} generated"),
            Fact("Candidates", c.candidates.toString()),
            Fact("New contradictions", c.contradictions.toString()),
            Fact("Replication datasets", c.replicationDatasets.joinToString().ifEmpty { "none" }),
            Fact("Skipped for time", c.skippedForTime.size.toString()),
        ),
        byClassification = bars(c.byClassification) { V.classification(it).tone },
        kinds = kinds ?: V.defaultKinds,
        derivedBuilt = d?.built.orEmpty(),
        refused = d?.refused.orEmpty().map { jsonText(it) },
        clock = d?.clock.orEmpty().map { (source, k) ->
            ClockView(
                source = source,
                rows = k.rows,
                strongestLag = k.strongestLag,
                flagged = k.flagged,
                available = k.available,
                interpretation = k.interpretation,
                points = k.correlationByLag.mapNotNull { (lag, v) -> lag.toIntOrNull()?.let { it to v } }.sortedBy { it.first },
            )
        },
        holdoutCuts = c.holdoutCuts.map { (ds, t) -> Fact(ds, "research stops before ${formatUtc(t.toDouble())}") },
        results = c.results.map {
            ResultRow(it.recordId, it.subject, it.method, V.grade(it.evidenceGrade), it.classifications.map(V::classification))
        },
        controls = "${c.negativeControls.tested} negative controls tested; " +
            if (c.negativeControls.passedWrongly.isEmpty()) "none passed wrongly"
            else "${c.negativeControls.passedWrongly.size} PASSED WRONGLY: every positive in this cycle is inconclusive",
        limitations = c.limitations,
    )
}

fun questionRow(q: QuestionDto) = QuestionRow(
    recordId = q.recordId,
    cycleId = q.cycleId,
    kind = q.kind,
    question = q.question,
    score = q.priority.score,
    factors = q.priority.factors.map { (k, v) ->
        Fact(k, formatNumber(v) + (q.priority.weights[k]?.let { " × weight ${formatNumber(it)}" } ?: ""))
    },
)

private val conditionText = Regex("""on bars where (\S+) is (\S+?) \(""")

/** The relation a hypothesis specifies, or null for an equation hypothesis. */
fun relationOf(h: InfinityHypothesisDto): Relation? {
    val s = h.specification
    val measure = jsonString(s, "measure") ?: return null
    val cond = jsonObject(s, "condition")
    // Hypotheses written before M11 do not carry the condition in their
    // specification; the backend-generated statement names it.
    val fromText = if (cond == null) conditionText.find(h.alternativeHypothesis)?.groupValues else null
    return Relation(
        kind = jsonString(s, "kind") ?: "information",
        measure = measure,
        source = jsonString(s, "source").orEmpty(),
        target = jsonString(s, "target").orEmpty(),
        lag = (s["lag"] as? JsonPrimitive)?.intOrNull,
        conditionFeature = jsonString(cond, "feature") ?: fromText?.get(1),
        conditionLevel = jsonString(cond, "level") ?: fromText?.get(2),
    )
}

fun hypothesisRow(h: InfinityHypothesisDto): HypothesisRow {
    val rel = relationOf(h)
    return HypothesisRow(
        recordId = h.recordId,
        id = h.id,
        kind = jsonString(h.specification, "kind")
            ?: if (jsonString(h.specification, "template") != null) "template" else if (rel != null) "information" else "equation",
        question = h.question,
        nullHypothesis = h.nullHypothesis,
        alternative = h.alternativeHypothesis,
        status = V.status(h.validation.status),
        classes = h.classifications.map(V::classification),
        level = "${h.evidenceLevel.level} ${h.evidenceLevel.name}".trim(),
        primaryP = h.validation.primaryP,
        cycleQ = h.validation.cycleBhQ,
        specification = jsonPairs(h.specification).map { Fact(it.first, it.second) },
        features = h.features.map { Fact(it.key, jsonText(it.value)) },
        targets = h.targets.map { Fact(it.key, jsonText(it.value)) },
        rejection = h.rejectionConditions,
        reasons = h.validation.reasons,
        relation = rel,
    )
}

fun stageCells(names: List<String>, stages: Map<String, ai.thanos.core.network.StageResultDto>): List<StageCell> =
    names.map { StageCell(it, V.stage(it in stages, stages[it]?.passed)) }

fun verificationRow(v: VerificationSummaryDto, names: List<String>) = VerificationRow(
    reportId = v.reportId,
    runId = v.runId,
    recordId = v.recordId,
    subject = v.subject,
    verdict = V.verdict(v.verdict),
    grade = v.evidenceGrade,
    stages = stageCells(names.ifEmpty { v.stages.keys.toList() }, v.stages),
    at = v.createdAt,
    method = v.method,
)

/** M22: a template verification has its own four stages and verdicts; M9 rows keep theirs. */
fun verificationRows(list: VerificationListDto): Pair<List<VerificationRow>, EvidenceOverview> =
    list.verifications.map {
        verificationRow(it, if (it.method == "template") list.templateStages else list.stages)
    } to EvidenceOverview(
        list.stages,
        list.verdicts + list.templateVerdicts.filterNot { it in list.verdicts },
        list.templateStages,
    )

fun executionView(runId: String, status: String) = ExecutionView(
    runId = runId,
    status = status,
    state = V.runState(status),
    canPause = V.canPause(status),
    canResume = V.canResume(status),
    canCancel = V.canCancel(status),
)

fun verificationDetail(d: VerificationDetailDto): VerificationDetail {
    val rep = d.report
    val verdict = rep?.payload?.verdict ?: d.progress.verdict
    return VerificationDetail(
        runId = d.progress.runId,
        stages = d.progress.stages.map { StageCell(it.stage, V.stage(it.done, it.passed)) },
        done = d.progress.done,
        verdict = verdict?.let(V::verdict),
        verdictMeaning = verdict?.let { V.verdictMeaning[it] },
        reasons = rep?.payload?.reasons.orEmpty(),
        reportId = rep?.recordId ?: d.progress.reportId,
        recordId = rep?.payload?.recordId,
        execution = d.execution?.let { executionView(it.workflowRunId, it.status) },
        sections = if (rep != null) reportSections(rep, d.verified) else emptyList(),
        method = rep?.payload?.method ?: d.progress.method,
    )
}

fun holdoutView(h: HoldoutDto): HoldoutView {
    val state = when {
        h.status == "invalidated" -> HoldoutState.Invalid
        h.budgetLeft <= 0 -> HoldoutState.Exhausted
        h.distinctConfigurations == 0 -> HoldoutState.Untouched
        else -> HoldoutState.Accessed
    }
    return HoldoutView(
        id = h.recordId,
        dataset = h.dataset,
        instrument = h.instrument,
        timeframe = h.timeframe,
        holdoutStart = h.payload.holdoutStart,
        holdoutRows = h.payload.holdoutRows,
        researchRows = h.payload.researchRows,
        budget = h.payload.budget,
        used = h.distinctConfigurations,
        left = h.budgetLeft,
        state = state,
        protected = h.status == "active",
        contentHash = h.payload.contentHash,
        recordHash = h.recordHash,
        purpose = h.payload.purpose,
        registeredBy = h.payload.registeredBy,
        registeredAt = h.payload.registeredAt,
        lastAccess = h.accesses.maxOfOrNull { it.at },
        accesses = h.accesses.sortedByDescending { it.at }.map {
            AccessRow(it.at, it.outcome, it.repeat, it.actor, it.queryHash)
        },
        invalidations = h.invalidations.map { "${it.recordId}: ${it.reason}" },
    )
}

fun contradictionRow(c: ContradictionDto) = ContradictionRow(
    recordId = c.recordId,
    subject = c.subject,
    reason = c.reason,
    resolution = c.resolution,
    scopeDependent = c.reason.contains("different scope"),
    earlier = ClaimView(c.earlier.recordId, c.earlier.claim.conclusion, c.earlier.claim.scope, c.earlier.claim.sign),
    later = ClaimView(c.later.recordId, c.later.claim.conclusion, c.later.claim.scope, c.later.claim.sign),
)

fun calibrationRow(c: CalibrationReportDto) = CalibrationRow(
    reportId = c.reportId,
    runId = c.runId,
    at = c.createdAt,
    passed = when (c.passed) {
        true -> Badge("passed", Tone.Verified)
        false -> Badge("FAILED", Tone.Failure)
        null -> Badge("unknown", Tone.Neutral)
    },
    config = c.config.map { Fact(it.key, jsonText(it.value)) },
    scenarios = c.scenarios.map {
        Fact(it.scenario, (when (it.passed) { true -> "passed"; false -> "FAILED"; null -> "unknown" }) +
            (it.seconds?.let { s -> " · ${formatNumber(s)} s" } ?: ""))
    },
)

fun methodRows(m: MetaPerformanceDto): List<MethodRow> = m.methods.map { (name, p) ->
    val v = m.verification.methods[name]
    MethodRow(
        method = name,
        facts = listOfNotNull(
            Fact("Runs", p.runs.toString()),
            Fact("Candidates → survivors → reproduced", "${p.candidates} → ${p.survivors} → ${p.reproduced}"),
            p.seconds?.let { Fact("Compute", "${formatNumber(it)} s") },
            p.secondsPerReproduced?.let { Fact("Seconds per reproduced finding", formatNumber(it)) },
            v?.let { Fact("Verified / robust", "${it.verified} / ${it.robust}") },
            v?.robustRatePosteriorMean?.let { Fact("Robust rate (posterior mean)", formatNumber(it)) },
        ),
        rateMean = p.reproductionRatePosteriorMean,
        rateLo = p.reproductionRate90.getOrNull(0),
        rateHi = p.reproductionRate90.getOrNull(1),
        verdicts = bars(v?.byVerdict.orEmpty()) { V.verdict(it).tone },
    )
}

/** The backend caps a neighbourhood at 200 records. */
const val NeighbourhoodLimit = 200

fun graphView(n: NeighbourhoodDto, depth: Int) = GraphView(
    root = n.root,
    depth = depth,
    nodes = n.nodes.map { GraphNode(it.recordId, it.kind, it.title, it.evidenceGrade, it.epistemic, it.distance) },
    edges = n.edges.map { GraphEdge(it.parent, it.child, it.relation) },
    truncated = n.nodes.size >= NeighbourhoodLimit,
)

fun searchRow(s: SearchHitDto) = SearchRow(s.recordId, s.kind, s.title, s.evidenceGrade, s.similarity)

fun runRow(r: WorkflowRunDto) = RunRow(
    id = r.id,
    workflowId = r.workflowId,
    status = r.status,
    state = V.runState(r.status),
    createdAt = r.createdAt,
    startedAt = r.startedAt,
    finishedAt = r.finishedAt,
    error = r.error?.let { "${it.category}: ${it.message}" },
    stepCounts = r.stepCounts.map { Fact(it.key, it.value.toString()) },
    canPause = V.canPause(r.status),
    canResume = V.canResume(r.status),
    canCancel = V.canCancel(r.status),
)

internal fun JsonObject?.facts(skip: Set<String> = emptySet()): List<Fact> =
    jsonPairs(this).filter { it.first !in skip }.map { Fact(it.first, it.second) }

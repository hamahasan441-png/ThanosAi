package ai.thanos.data.infinity

import ai.thanos.core.network.CandidateDto
import ai.thanos.core.network.ContributionDto
import ai.thanos.core.network.DebateRoundDto
import ai.thanos.core.network.IdeaDetailDto
import ai.thanos.core.network.IdeaDto
import ai.thanos.core.network.IdeaSummaryDto
import ai.thanos.core.network.InterpretationDto
import ai.thanos.core.network.ProposalDto
import ai.thanos.core.network.ModelSelectionDto
import ai.thanos.core.network.ProviderRowDto
import ai.thanos.core.network.ProvidersDto
import ai.thanos.core.network.RoleDto
import ai.thanos.core.network.LabRouteDto
import ai.thanos.core.network.LabSessionDto
import ai.thanos.core.network.formatNumber
import ai.thanos.core.network.jsonObject
import ai.thanos.core.network.jsonString
import ai.thanos.core.network.jsonText
import ai.thanos.domain.infinity.Candidate
import ai.thanos.domain.infinity.Clarification
import ai.thanos.domain.infinity.ContributionView
import ai.thanos.domain.infinity.DebateView
import ai.thanos.domain.infinity.Fact
import ai.thanos.domain.infinity.HypothesisView
import ai.thanos.domain.infinity.Idea
import ai.thanos.domain.infinity.IdeaDecision
import ai.thanos.domain.infinity.IdeaDetail
import ai.thanos.domain.infinity.IdeaRow
import ai.thanos.domain.infinity.IdeaVersion
import ai.thanos.domain.infinity.Interpretation
import ai.thanos.domain.infinity.ModelUse
import ai.thanos.domain.infinity.ProposalView
import ai.thanos.domain.infinity.ModelSelection
import ai.thanos.domain.infinity.ProviderModelView
import ai.thanos.domain.infinity.ProviderOverview
import ai.thanos.domain.infinity.ProviderView
import ai.thanos.domain.infinity.RelatedView
import ai.thanos.domain.infinity.RoleView
import ai.thanos.domain.infinity.RouteRow
import ai.thanos.domain.infinity.RouteView
import ai.thanos.domain.infinity.SessionView
import ai.thanos.domain.infinity.formatUtc
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive

// Pure DTO -> display mapping for the Idea Lab and provider intelligence.
// Unknown or missing values are shown as unknown, never filled in.

/** An idea's fields in the backend's order; a list field becomes one line per item. */
fun fieldFacts(o: JsonObject): List<Fact> = o.entries.map { (k, v) ->
    Fact(k, if (v is JsonArray) v.joinToString("\n") { (it as? JsonPrimitive)?.content ?: jsonText(it) } else jsonText(v))
}

fun ideaRow(d: IdeaSummaryDto) = IdeaRow(d.ideaId, d.title, d.origin, d.status, d.version, d.market, d.timeframe, d.createdBy, d.createdAt)

fun idea(d: IdeaDto) = Idea(
    id = d.ideaId,
    title = d.title,
    origin = d.origin,
    originDetail = fieldFacts(d.originDetail),
    original = fieldFacts(d.original),
    fields = fieldFacts(d.fields),
    version = d.version,
    versions = d.versions.map { IdeaVersion(it.version, it.changed, it.note, it.by, it.at, fieldFacts(it.fields)) },
    status = d.status,
    decisions = d.decisions.map { IdeaDecision(it.action, it.by, it.reason, it.from, it.to, it.proposalId, it.workflowRunId) },
    createdBy = d.createdBy,
    evidenceLevel = "level ${d.evidenceLevel.level} · ${d.evidenceLevel.name.replace('_', ' ').ifEmpty { "untested idea" }}",
    recordsIntact = d.verified,
)

fun interpretation(d: InterpretationDto) = Interpretation(
    variables = d.variables,
    direction = d.direction,
    magnitudeOnly = d.magnitudeOnly,
    market = d.market,
    timeframe = d.timeframe,
    horizon = (d.horizon as? JsonObject)?.let { jsonString(it, "phrase") },
    otherInstruments = d.otherInstruments,
    datasets = d.datasets,
    clarifications = d.clarifications.map { Clarification(it.id, it.question) },
    flags = d.flags.filterValues { it.isNotEmpty() }.map { (k, v) -> Fact(k.replace('_', ' '), v.joinToString()) },
    note = d.note,
)

fun candidate(d: CandidateDto) = Candidate(
    recordId = d.recordId,
    category = d.category,
    statement = d.statement,
    userWording = d.userWording,
    why = d.why,
    falsifies = d.falsifies,
    tests = d.tests,
    alternatives = d.alternatives,
    testableNow = d.testableNow && d.engineKind != null,
    notTestableReason = d.notTestableReason,
    clarificationsNeeded = d.clarificationsNeeded,
)

fun hypothesisView(o: JsonObject): HypothesisView {
    val spec = jsonObject(o, "specification")
    val history = (spec?.get("transformation_history") as? JsonArray).orEmpty().mapNotNull { step ->
        val s = step as? JsonObject ?: return@mapNotNull null
        "${jsonString(s, "kind")} by ${jsonString(s, "by")}: ${jsonString(s, "text") ?: jsonText(s["answers"])}"
    }
    return HypothesisView(
        recordId = jsonString(o, "record_id").orEmpty(),
        question = jsonString(o, "question").orEmpty(),
        facts = listOfNotNull(
            jsonString(o, "null_hypothesis")?.let { Fact("Null hypothesis", it) },
            jsonString(o, "expected_effect")?.let { Fact("Expected effect", it) },
            spec?.let { Fact("Category", jsonString(it, "category").orEmpty()) },
            spec?.let { Fact("Idea version", jsonText(it["idea_version"])) },
            spec?.let { Fact("Your wording", jsonString(it, "user_wording").orEmpty()) },
            o["data_requirements"]?.let { Fact("Data", jsonText(it)) },
        ),
        history = history,
    )
}

fun proposalView(d: ProposalDto): ProposalView {
    val facts = buildList {
        d.mathematicalDefinition?.let { add(Fact("Mathematical definition", jsonText(it))) }
        if (d.candidateFeatures.isNotEmpty()) add(Fact("Features", d.candidateFeatures.joinToString()))
        d.sampleSize?.let { add(Fact("Sample size", jsonText(it))) }
        d.protocol?.let { p ->
            jsonString(p, "train")?.let { add(Fact("Train", it)) }
            jsonString(p, "validation")?.let { add(Fact("Validation", it)) }
            p["holdout"]?.let { add(Fact("Holdout", jsonText(it))) }
        }
        d.computationalBudget?.let { add(Fact("Compute budget", jsonText(it))) }
        d.launch?.let { add(Fact("Launch", jsonText(it))) }
        add(Fact("Created", formatUtc(d.createdAt)))
    }
    return ProposalView(
        recordId = d.recordId,
        ideaId = d.ideaId,
        ideaTitle = d.ideaTitle,
        status = d.status,
        hash = d.proposalHash,
        question = d.researchQuestion,
        rationale = d.rationale,
        facts = facts,
        lists = listOf(
            "Statistical tests" to d.statisticalTests,
            "Placebos" to d.placebos,
            "Negative controls" to d.negativeControls,
            "Confounders" to d.confounderChecks,
            "Alternative explanations" to d.alternativeExplanations,
            "Limitations" to d.limitations,
        ).filter { it.second.isNotEmpty() },
        providerCost = d.providerCostUsd?.let { "${formatNumber(it)} USD (sourced estimate)" } ?: "unknown",
        workflowRunId = d.workflowRunId ?: d.execution?.workflowRunId,
        runStatus = d.execution?.status,
        cycleReportId = d.cycleReportId,
    )
}

private fun strings(o: JsonObject?, key: String): List<String> =
    (o?.get(key) as? JsonArray).orEmpty().map { e ->
        (e as? JsonObject)?.let { x ->
            listOfNotNull(jsonString(x, "label"), jsonString(x, "provider")?.let { p -> "$p/${jsonString(x, "model")}" },
                jsonString(x, "status"), jsonString(x, "reason")).joinToString(" · ")
        } ?: (e as? JsonPrimitive)?.content ?: jsonText(e)
    }

fun modelUse(o: JsonObject?): ModelUse? = o?.let {
    ModelUse(
        status = jsonString(it, "status").orEmpty(),
        mode = jsonString(it, "mode"),
        reason = jsonString(it, "reason") ?: jsonString(it, "error"),
        consulted = strings(it, "consulted"),
        notConsulted = strings(it, "not_consulted"),
        responses = (it["responses"] as? JsonArray).orEmpty().mapNotNull { r ->
            val x = r as? JsonObject ?: return@mapNotNull null
            val pos = jsonString(jsonObject(x, "parsed"), "position") ?: "—"
            "${jsonString(x, "label")} ${jsonString(x, "provider")}/${jsonString(x, "model")}: ${jsonString(x, "status")}, position $pos"
        },
    )
}

fun contribution(d: ContributionDto) = ContributionView(
    roleId = d.roleId,
    agentId = d.agentId,
    version = d.agentVersion,
    position = d.position,
    reasons = d.reasons,
    concerns = d.concerns,
    model = modelUse(d.model),
    providerCalls = d.providerCalls,
    retries = d.retries,
    failedCalls = d.failedCalls.map { jsonText(it) },
    governance = d.governance.map { "${jsonString(it, "operation")}: ${jsonString(it, "decision")}${jsonString(it, "code")?.let { c -> " ($c)" } ?: ""}" },
)

fun debate(d: DebateRoundDto) = DebateView(
    round = d.round,
    kind = d.kind.replace('_', ' '),
    entries = d.entries.map { e ->
        val who = jsonString(e, "role_id") ?: listOfNotNull(jsonString(e, "label"), jsonString(e, "provider")?.let { "$it/${jsonString(e, "model")}" }).joinToString(" ")
        val pos = jsonString(e, "position") ?: jsonString(jsonObject(e, "parsed"), "position") ?: jsonString(e, "status") ?: "—"
        "$who: $pos"
    },
    notes = listOfNotNull(
        d.agreement?.let { jsonString(it, "note") },
        d.synthesis?.let { "Recommended next step: ${jsonString(it, "recommended_next_step")}" },
    ),
)

fun session(d: LabSessionDto) = SessionView(
    sessionId = d.sessionId,
    ideaId = d.ideaId,
    ideaVersion = d.ideaVersion,
    done = d.progress.done,
    total = d.progress.total,
    next = d.progress.next,
    useProviders = d.useProviders,
    participants = d.participants.map { "${it.provider}/${it.model}${if (it.configured) "" else " (not configured)"}" },
    contributions = d.contributions.map(::contribution),
    debate = d.debate.map(::debate),
    synthesis = d.synthesis?.let { s ->
        listOfNotNull(
            jsonString(s, "recommended_next_step")?.let { Fact("Recommended next step", it) },
            s["positions"]?.let { Fact("Positions", jsonText(it)) },
            s["blocking"]?.let { Fact("Blocking", jsonText(it)) },
            Fact("Disagreement", jsonText(s["disagreement"])),
            Fact("A majority is not proof", jsonText(s["majority_is_not_proof"])),
        )
    }.orEmpty(),
    runStatus = d.execution?.status,
    runId = d.execution?.workflowRunId,
)

fun ideaDetail(d: IdeaDetailDto) = IdeaDetail(
    idea = idea(d.idea),
    interpretation = d.interpretations.lastOrNull()?.let { o ->
        jsonObject(o, "interpretation")?.let { ai.thanos.core.network.infinityJson.decodeFromJsonElement(InterpretationDto.serializer(), it) }
            ?.let(::interpretation)
    },
    candidates = d.candidates.filter { it.version == null || it.version == d.idea.version }.map(::candidate),
    hypotheses = d.hypotheses.map(::hypothesisView),
    proposals = d.proposals.map(::proposalView),
    sessions = d.sessions.map { "${it.sessionId} · version ${it.ideaVersion} · ${it.progress.done}/${it.progress.total}" },
    related = d.relatedFindings.map { RelatedView(it.recordId, it.title, "${it.kind} · ${it.evidenceGrade ?: "ungraded"}") },
    similar = d.similarIdeas.map {
        RelatedView(it.ideaId, it.title, "similarity ${formatNumber(it.similarity)}${if (it.duplicateSuspected) " · possible duplicate" else ""}")
    },
    contradictions = d.contradictions.map { RelatedView(it.recordId, it.title, "contradiction") },
    history = d.history.map { RelatedView(it.recordId, "${it.kind}: ${it.title}", "${formatUtc(it.at)} · hash ${it.recordHash.take(12)}") },
)

fun role(d: RoleDto) = RoleView(
    agentId = d.agentId,
    name = d.name,
    description = d.description,
    version = d.version,
    allowed = d.allowedOps,
    forbidden = d.forbiddenOps,
    inputs = d.inputs,
    outputs = d.outputs,
    usesProviders = d.provider != "none",
    limits = listOfNotNull(
        d.timeoutS?.let { Fact("Timeout", "${formatNumber(it)} s") },
        d.maxRetries?.let { Fact("Retries", it.toString()) },
        d.callsPerDay?.let { Fact("Calls per day", it.toString()) },
        Fact("Cost budget", d.maxCostUsd?.let { "${formatNumber(it)} USD" } ?: "none set"),
    ),
    governance = d.governance?.let { "${jsonString(it, "registry")} · policy v${jsonText(it["policy_version"])}" } ?: "unknown",
)

fun provider(d: ProviderRowDto) = ProviderView(
    id = d.id,
    adapter = d.adapter,
    configured = d.configured,
    status = d.status,
    blocker = d.blocker,
    lastTest = d.lastLiveTest?.let {
        "${it.outcome} · ${it.model} · ${formatUtc(it.at)}${it.latencyMs?.let { ms -> " · ${formatNumber(ms)} ms" } ?: ""}" +
            (if (it.mocked) " · MOCKED" else " · live")
    },
    health = d.health,
    circuit = d.circuit,
    models = d.models.map { m ->
        ProviderModelView(
            modelId = m.modelId,
            capabilitySource = m.capabilitySource,
            facts = listOfNotNull(
                Fact("Context window", m.contextWindow?.toString() ?: "unknown"),
                Fact("Max output", m.maxOutputTokens?.toString() ?: "unknown"),
                Fact("Declared", listOfNotNull("streaming".takeIf { m.streaming }, "tools".takeIf { m.tools },
                    "vision".takeIf { m.vision }, "audio".takeIf { m.audio }).joinToString().ifEmpty { "nothing declared" }),
                m.tags.takeIf { it.isNotEmpty() }?.let { Fact("Tags", it.joinToString()) },
            ),
            price = m.price?.let { p ->
                "${p.inputPerMillionUsd?.let(::formatNumber) ?: "?"} / ${p.outputPerMillionUsd?.let(::formatNumber) ?: "?"} USD per million tokens · ${p.source}"
            } ?: "unknown (no sourced price)",
            observed = m.observed?.let { jsonText(it) },
        )
    },
    credential = d.credential,
    modelSource = d.modelSource,
    discoverable = d.discoverable,
)

fun modelSelection(d: ModelSelectionDto) = ModelSelection(
    configurable = d.configurable,
    maxModels = d.maxModels,
    chosen = d.providers.associate { it.provider to it.models },
    source = d.providers.associate { it.provider to it.source },
)

fun providerOverview(d: ProvidersDto) = ProviderOverview(d.providers.map(::provider), d.declarationErrors, d.notes, d.strategies)

fun routeView(d: LabRouteDto) = RouteView(
    strategy = d.strategy,
    selected = d.selected?.let { "${it.provider}/${it.model}" },
    rationale = d.rationale,
    rows = d.candidates.map { RouteRow(it.provider, it.model, it.eligible, it.reasons, it.estimatedCostUsd?.let { c -> "${formatNumber(c)} USD" } ?: "unknown") },
    fallback = d.fallback.map { "${it.provider}/${it.model}" },
    cost = d.estimatedCostUsd?.let { "${formatNumber(it)} USD" } ?: "unknown",
    notes = d.notes,
)

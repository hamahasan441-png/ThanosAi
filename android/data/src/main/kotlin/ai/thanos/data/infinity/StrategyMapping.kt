package ai.thanos.data.infinity

import ai.thanos.core.network.StrategyDnaDto
import ai.thanos.core.network.StrategyGateDto
import ai.thanos.core.network.StrategyListDto
import ai.thanos.domain.infinity.StrategyBook
import ai.thanos.domain.infinity.StrategyDnaRow
import ai.thanos.domain.infinity.StrategyGate

fun strategyRow(d: StrategyDnaDto) = StrategyDnaRow(
    dnaId = d.dnaId,
    recordId = d.recordId,
    reportId = d.reportId,
    verdict = d.verdict,
    dataset = d.dataset,
    scope = listOf(d.instrument, d.timeframe).filter { it.isNotBlank() }.joinToString(" "),
    synthetic = d.series == "synthetic",
    outcome = d.outcome,
    // A refusal or a failure without a stated reason is still shown as one.
    reasons = d.reasons.ifEmpty { if (d.outcome == "survivor") emptyList() else listOf("the backend gave no reason") },
    trials = d.trials,
    validated = d.validated,
    survivors = d.survivors,
    costBps = d.costBps,
    grade = d.evidenceGrade,
)

fun strategyGate(g: StrategyGateDto) = StrategyGate(
    recordId = g.recordId,
    eligible = g.eligible && g.reasons.isEmpty(),
    verdict = g.verdict,
    target = g.target,
    reasons = g.reasons,
    requiredVerdict = g.requiredVerdict,
)

/** GET /infinity/strategies, newest first as the backend returns it. */
fun strategyBook(dto: StrategyListDto) = StrategyBook(
    rows = dto.strategies.map(::strategyRow),
    gate = dto.gate?.let(::strategyGate),
    ladder = dto.ladder,
    never = dto.never,
    researchStore = dto.researchStore,
)

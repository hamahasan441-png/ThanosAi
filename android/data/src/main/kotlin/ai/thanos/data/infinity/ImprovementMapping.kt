package ai.thanos.data.infinity

import ai.thanos.core.network.DecisionRecordDto
import ai.thanos.core.network.GateRecordDto
import ai.thanos.core.network.ImprovementDetailDto
import ai.thanos.core.network.ImprovementListDto
import ai.thanos.core.network.ImprovementRowDto
import ai.thanos.domain.infinity.GateRow
import ai.thanos.domain.infinity.ImprovementBook
import ai.thanos.domain.infinity.ImprovementDecision
import ai.thanos.domain.infinity.ImprovementDetail
import ai.thanos.domain.infinity.ImprovementRow

fun improvementRow(d: ImprovementRowDto) = ImprovementRow(
    id = d.proposalId,
    title = d.title,
    author = d.author,
    authorKind = d.authorKind,
    // A row without a derived state is shown with its recorded status, never as something better.
    state = d.state ?: d.status.ifBlank { "unknown" },
    baseCommit = d.baseCommit.take(12),
    paths = d.paths,
    reasons = d.reasons,
)

fun gateRow(g: GateRecordDto) = GateRow(
    id = g.recordId,
    attempt = g.payload.attempt,
    status = g.payload.status.ifBlank { "unknown" },
    ran = g.payload.gate == "run",
    runner = g.payload.runner,
    // A gate that did not pass without a stated reason still says so.
    reasons = g.payload.reasons.ifEmpty { if (g.payload.status == "passed") emptyList() else listOf("the backend gave no reason") },
)

fun improvementDecision(d: DecisionRecordDto) =
    ImprovementDecision(d.payload.decision, d.payload.actor, d.payload.reason, d.payload.version)

fun improvementDetail(dto: ImprovementDetailDto) = ImprovementDetail(
    row = improvementRow(dto.summary.copy(state = dto.state.ifBlank { dto.summary.state })),
    motivation = dto.proposal.payload.motivation,
    diff = dto.proposal.payload.diff,
    blockingFindings = dto.proposal.payload.static.blocking,
    gates = dto.evaluations.map(::gateRow),
    decision = dto.decision?.let(::improvementDecision),
    verified = dto.verified,
)

fun improvementBook(dto: ImprovementListDto) = ImprovementBook(
    rows = dto.proposals.map(::improvementRow),
    sourceConfigured = dto.sourceConfigured,
    sandboxRuntime = dto.sandboxRuntime,
    protectedModules = dto.policy.protectedModules,
    never = dto.policy.never,
)

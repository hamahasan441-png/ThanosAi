package ai.thanos.data.infinity

import ai.thanos.core.network.ProgramDto
import ai.thanos.core.network.ProgramListDto
import ai.thanos.core.network.ProgramRoundDto
import ai.thanos.core.network.ProgramStepDto
import ai.thanos.domain.infinity.ProgramBook
import ai.thanos.domain.infinity.ProgramCandidate
import ai.thanos.domain.infinity.ProgramRound
import ai.thanos.domain.infinity.ProgramStep
import ai.thanos.domain.infinity.ProgramVerdict
import ai.thanos.domain.infinity.ProgramView

fun programRound(r: ProgramRoundDto) = ProgramRound(
    round = r.round,
    phase = r.phase.ifBlank { "unknown" },
    snapshot = r.snapshot,
    researchEnd = r.researchEnd,
    holdoutStart = r.holdoutStart,
    holdoutId = r.holdoutId,
    holdoutDataset = r.holdoutDataset,
    holdoutStatus = r.holdoutStatus,
    outcome = r.outcome,
    reason = r.reason,
    candidates = r.candidates.map {
        ProgramCandidate(it.recordId, it.subject.orEmpty(), it.method.orEmpty(), it.evidenceGrade ?: "not_graded")
    },
    verdicts = r.verdicts.map {
        // A verdict without a recorded reason still says that none was given.
        ProgramVerdict(it.recordId, it.verdict.ifBlank { "unknown" }, it.holdout, it.reportId,
            it.reasons.ifEmpty { listOf("the backend gave no reason") })
    },
)

fun programStep(s: ProgramStepDto) =
    ProgramStep(s.workflowRunId, s.status.ifBlank { "unknown" }, s.result?.action, s.result?.reason)

fun programView(d: ProgramDto) = ProgramView(
    id = d.programId,
    feedId = d.feedId,
    instrument = d.instrument,
    timeframe = d.timeframe,
    owner = d.owner,
    status = d.status.ifBlank { "unknown" },
    phase = d.phase.ifBlank { "unknown" },
    roundsClosed = d.roundsClosed,
    maxRounds = d.config.maxRounds,
    kinds = d.config.kinds,
    candidatesPerRound = d.config.candidates,
    holdoutRows = d.config.holdoutRows,
    rounds = d.rounds.map(::programRound),
    limitations = d.limitations,
    steps = d.recentSteps.map(::programStep),
)

fun programBook(d: ProgramListDto) = ProgramBook(d.programs.map(::programView), d.phases)

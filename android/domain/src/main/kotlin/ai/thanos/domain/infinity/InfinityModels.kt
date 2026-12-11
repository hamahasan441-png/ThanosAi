package ai.thanos.domain.infinity

// Display models for the THANOS Infinity command center (M11). Every value is
// copied or derived from a backend response; nothing here is a default that
// could pass for data. A value the backend did not send is null and shown as
// absent, never as zero.

/** Semantic colour roles; the design system maps them to the palette. */
enum class Tone { Neutral, Info, Advanced, Verified, Uncertain, Failure }

data class Fact(val label: String, val value: String)

data class Badge(val text: String, val tone: Tone)

/** Why a request did not produce data. */
enum class ProblemKind { Offline, SignedOut, Forbidden, NotConfigured, NotFound, Invalid, Conflict, RateLimited, Server, Client }

data class Problem(val kind: ProblemKind, val title: String, val detail: String)

class InfinityException(val problem: Problem) : Exception(problem.detail)

/** One independently loaded part of a screen. Stale data stays visible during a refresh or after an error. */
data class Section<out T>(
    val data: T? = null,
    val loading: Boolean = false,
    val problem: Problem? = null,
    val loadedAt: Long? = null,
)

/** Backend and workflow health. Kept apart from scientific validity on purpose. */
enum class HealthState { Operational, Degraded, Unavailable, NotConfigured, Running, Queued, Paused, Failed, Completed, Cancelled, Unknown }

data class HealthItem(val name: String, val state: HealthState, val detail: String)

data class CountBar(val label: String, val count: Int, val tone: Tone)

sealed interface Target {
    data class Finding(val recordId: String) : Target
    data class Verification(val runId: String) : Target
    data class Holdout(val holdoutId: String) : Target
    data class Run(val runId: String) : Target
    data class Cycle(val recordId: String) : Target
    data class Graph(val recordId: String) : Target
}

data class ActivityItem(
    val type: String,
    val at: Double,
    val title: String,
    val instrument: String?,
    val cycle: String?,
    val state: Badge?,
    val target: Target?,
)

data class IdentityView(val name: String, val role: String?, val canWriteResearch: Boolean, val canControlWorkflows: Boolean)

data class OverviewData(
    val health: List<HealthItem>,
    val counts: List<Fact>,
    val graphByKind: List<CountBar>,
    val verdicts: List<CountBar>,
    val classifications: List<CountBar>,
    val holdouts: List<Fact>,
    val openContradictions: Int,
    val recent: List<ActivityItem>,
    val capabilities: List<Fact>,
    val notes: List<String>,
)

// ------------------------------------------------------------------ discovery
data class DatasetOption(val label: String, val instrument: String, val timeframe: String, val rows: Int)

data class ClockView(
    val source: String,
    val rows: Int?,
    val strongestLag: Int?,
    val flagged: Boolean,
    val available: Boolean,
    val interpretation: String,
    /** Lag in bars and the return correlation at that lag, as the backend measured it. */
    val points: List<Pair<Int, Double>>,
)

data class ResultRow(val recordId: String, val subject: String, val method: String, val grade: Badge, val classes: List<Badge>)

data class CycleSummary(
    val recordId: String,
    val cycleId: String,
    val dataset: String,
    val at: Double,
    val facts: List<Fact>,
    val byClassification: List<CountBar>,
    val kinds: List<String>,
    val derivedBuilt: List<String>,
    val refused: List<String>,
    val clock: List<ClockView>,
    val holdoutCuts: List<Fact>,
    val results: List<ResultRow>,
    val controls: String,
    val limitations: List<String>,
)

data class QuestionRow(val recordId: String, val cycleId: String, val kind: String, val question: String, val score: Double?, val factors: List<Fact>)

data class HypothesisRow(
    val recordId: String,
    val id: String,
    val kind: String,
    val question: String,
    val nullHypothesis: String,
    val alternative: String,
    val status: Badge,
    val classes: List<Badge>,
    val level: String,
    val primaryP: Double?,
    val cycleQ: Double?,
    val specification: List<Fact>,
    val features: List<Fact>,
    val targets: List<Fact>,
    val rejection: List<String>,
    val reasons: List<String>,
    val relation: Relation?,
)

/** A relation as the backend specified it: source, target, measure, lag and an optional regime condition. */
data class Relation(
    val kind: String,
    val measure: String,
    val source: String,
    val target: String,
    val lag: Int?,
    val conditionFeature: String?,
    val conditionLevel: String?,
)

// ------------------------------------------------------------------ evidence
enum class StageStatus { Passed, Failed, NotApplicable, Pending }

data class StageCell(val name: String, val status: StageStatus)

data class VerificationRow(
    val reportId: String,
    val runId: String,
    val recordId: String,
    val subject: String,
    val verdict: Badge,
    val grade: String,
    val stages: List<StageCell>,
    val at: Double,
    val method: String = "m9",
)

data class ExecutionView(val runId: String, val status: String, val state: HealthState, val canPause: Boolean, val canResume: Boolean, val canCancel: Boolean)

data class VerificationDetail(
    val runId: String,
    val stages: List<StageCell>,
    val done: Boolean,
    val verdict: Badge?,
    val verdictMeaning: String?,
    val reasons: List<String>,
    val reportId: String?,
    val recordId: String?,
    val execution: ExecutionView?,
    val sections: List<DetailSection>,
    val method: String = "m9",
)

enum class HoldoutState { Untouched, Accessed, Exhausted, Invalid }

data class AccessRow(val at: Double, val outcome: String, val repeat: Boolean, val actor: String, val queryHash: String)

data class HoldoutView(
    val id: String,
    val dataset: String,
    val instrument: String,
    val timeframe: String,
    val holdoutStart: Long,
    val holdoutRows: Int,
    val researchRows: Int,
    val budget: Int,
    val used: Int,
    val left: Int,
    val state: HoldoutState,
    val protected: Boolean,
    val contentHash: String,
    val recordHash: String,
    val purpose: String,
    val registeredBy: String,
    val registeredAt: Double,
    val lastAccess: Double?,
    val accesses: List<AccessRow>,
    val invalidations: List<String>,
)

data class ClaimView(val recordId: String, val conclusion: String, val scope: String, val sign: String?)

data class ContradictionRow(
    val recordId: String,
    val subject: String,
    val reason: String,
    val resolution: String,
    val scopeDependent: Boolean,
    val earlier: ClaimView,
    val later: ClaimView,
)

data class CalibrationRow(val reportId: String, val runId: String, val at: Double, val passed: Badge, val config: List<Fact>, val scenarios: List<Fact>)

data class MethodRow(
    val method: String,
    val facts: List<Fact>,
    val rateMean: Double?,
    val rateLo: Double?,
    val rateHi: Double?,
    val verdicts: List<CountBar>,
)

data class EvidenceOverview(
    val stageNames: List<String>,
    val verdictNames: List<String>,
    /** M22 template verifier stages (model_test records); empty from an older backend. */
    val templateStageNames: List<String> = emptyList(),
)

// ------------------------------------------------------------------ graph and activity
data class GraphNode(val id: String, val kind: String, val title: String, val grade: String, val epistemic: String, val distance: Int)

data class GraphEdge(val parent: String, val child: String, val relation: String)

data class GraphView(val root: String, val depth: Int, val nodes: List<GraphNode>, val edges: List<GraphEdge>, val truncated: Boolean)

data class SearchRow(val recordId: String, val kind: String, val title: String, val grade: String, val similarity: Double)

data class RunRow(
    val id: String,
    val workflowId: String,
    val status: String,
    val state: HealthState,
    val createdAt: Double,
    val startedAt: Double?,
    val finishedAt: Double?,
    val error: String?,
    val stepCounts: List<Fact>,
    val canPause: Boolean,
    val canResume: Boolean,
    val canCancel: Boolean,
)

// ------------------------------------------------------------------ finding detail
/** A chart drawn only from numbers the backend returned. */
sealed interface ChartSpec {
    val label: String

    /** An estimate with its interval and the null level it must exceed. */
    data class Interval(override val label: String, val estimate: Double, val lo: Double, val hi: Double, val nullLevel: Double?, val unit: String) : ChartSpec

    /** One bar per labelled value, with an optional reference line. */
    data class Bars(override val label: String, val bars: List<Pair<String, Double>>, val reference: Double?, val unit: String) : ChartSpec

    /** A share between 0 and 1, such as a sensitivity supported share. */
    data class Share(override val label: String, val value: Double, val threshold: Double?) : ChartSpec

    /** Used of a budget, such as holdout configurations. */
    data class Budget(override val label: String, val used: Int, val total: Int) : ChartSpec
}

data class DetailSection(
    val title: String,
    val facts: List<Fact> = emptyList(),
    val paragraphs: List<String> = emptyList(),
    val badges: List<Badge> = emptyList(),
    val charts: List<ChartSpec> = emptyList(),
    val links: List<Pair<String, Target>> = emptyList(),
    val warnings: List<String> = emptyList(),
)

data class FindingDetail(
    val recordId: String,
    val title: String,
    val kind: String,
    val verified: Boolean,
    val grade: Badge,
    val sections: List<DetailSection>,
    val latestVerification: VerificationRow?,
    val canVerify: Boolean,
)

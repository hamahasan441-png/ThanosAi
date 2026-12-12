package ai.thanos.domain.infinity

// Display models for the Idea & Hypothesis Lab and provider intelligence
// (Infinity M12). Built only from backend responses in :data. An idea, an
// agent's position or a provider's answer is never evidence: every view here
// carries evidence level 0 or says nothing about evidence at all.

data class IdeaRow(
    val id: String,
    val title: String,
    val origin: String,
    val status: String,
    val version: Int,
    val market: String?,
    val timeframe: String?,
    val createdBy: String,
    val createdAt: Double,
)

data class IdeaVersion(val version: Int, val changed: List<String>, val note: String, val by: String, val at: Double, val fields: List<Fact>)

data class IdeaDecision(
    val action: String,
    val by: String,
    val reason: String,
    val from: String?,
    val to: String?,
    val proposalId: String?,
    val workflowRunId: String?,
)

data class Idea(
    val id: String,
    val title: String,
    val origin: String,
    val originDetail: List<Fact>,
    val original: List<Fact>,
    val fields: List<Fact>,
    val version: Int,
    val versions: List<IdeaVersion>,
    val status: String,
    val decisions: List<IdeaDecision>,
    val createdBy: String,
    val evidenceLevel: String,
    /** The stored records' hashes verified: integrity, not scientific validity. */
    val recordsIntact: Boolean,
)

data class Clarification(val id: String, val question: String)

data class Interpretation(
    val variables: List<String>,
    val direction: String?,
    val magnitudeOnly: Boolean,
    val market: String?,
    val timeframe: String?,
    val horizon: String?,
    val otherInstruments: List<String>,
    val datasets: List<String>,
    val clarifications: List<Clarification>,
    val flags: List<Fact>,
    val note: String,
)

data class Candidate(
    val recordId: String,
    val category: String,
    val statement: String,
    val userWording: String,
    val why: String,
    val falsifies: String,
    val tests: String,
    val alternatives: List<String>,
    val testableNow: Boolean,
    val notTestableReason: String?,
    val clarificationsNeeded: List<String>,
)

data class HypothesisView(val recordId: String, val question: String, val facts: List<Fact>, val history: List<String>)

data class ProposalView(
    val recordId: String,
    val ideaId: String?,
    val ideaTitle: String?,
    val status: String,
    val hash: String?,
    val question: String,
    val rationale: String,
    val facts: List<Fact>,
    val lists: List<Pair<String, List<String>>>,
    /** "unknown" unless the backend returned a sourced number. */
    val providerCost: String,
    val workflowRunId: String?,
    val runStatus: String?,
    val cycleReportId: String?,
)

data class ModelUse(
    val status: String,
    val mode: String?,
    val reason: String?,
    val consulted: List<String>,
    val notConsulted: List<String>,
    val responses: List<String>,
)

data class ContributionView(
    val roleId: String,
    val agentId: String,
    val version: String,
    val position: String,
    val reasons: List<String>,
    val concerns: List<String>,
    val model: ModelUse?,
    val providerCalls: Int,
    val retries: Int,
    val failedCalls: List<String>,
    val governance: List<String>,
)

data class DebateView(val round: Int, val kind: String, val entries: List<String>, val notes: List<String>)

data class SessionView(
    val sessionId: String,
    val ideaId: String,
    val ideaVersion: Int,
    val done: Int,
    val total: Int,
    val next: String?,
    val useProviders: Boolean,
    val participants: List<String>,
    val contributions: List<ContributionView>,
    val debate: List<DebateView>,
    val synthesis: List<Fact>,
    val runStatus: String?,
    val runId: String?,
) {
    val finished: Boolean get() = total > 0 && done >= total
}

data class RelatedView(val recordId: String, val title: String, val note: String)

data class IdeaDetail(
    val idea: Idea,
    val interpretation: Interpretation?,
    val candidates: List<Candidate>,
    val hypotheses: List<HypothesisView>,
    val proposals: List<ProposalView>,
    val sessions: List<String>,
    val related: List<RelatedView>,
    val similar: List<RelatedView>,
    val contradictions: List<RelatedView>,
    val history: List<RelatedView>,
)

data class RoleView(
    val agentId: String,
    val name: String,
    val description: String,
    val version: String,
    val allowed: List<String>,
    val forbidden: List<String>,
    val inputs: List<String>,
    val outputs: List<String>,
    val usesProviders: Boolean,
    val limits: List<Fact>,
    val governance: String,
)

data class ProviderModelView(val modelId: String, val capabilitySource: String, val facts: List<Fact>, val price: String, val observed: String?)

data class ProviderView(
    val id: String,
    val adapter: String?,
    val configured: Boolean,
    val status: String,
    val blocker: String?,
    val lastTest: String?,
    val health: String,
    val circuit: String?,
    val models: List<ProviderModelView>,
    /** "set", "missing" or "not_required"; the key itself never reaches the app UI. */
    val credential: String = "",
    /** "selection" (chosen here), "settings" (server THANOS_*_MODELS) or null. */
    val modelSource: String? = null,
    val discoverable: Boolean = false,
)

/** A model id a provider listed; [chosen] when it is in this provider's chosen list. */
data class DiscoveredModel(val modelId: String, val contextWindow: Int?, val chosen: Boolean)

/** The models chosen per provider. [configurable] is false when the server has no store for it. */
data class ModelSelection(
    val configurable: Boolean,
    val maxModels: Int,
    val chosen: Map<String, List<String>>,
    val source: Map<String, String?>,
)

data class ProviderOverview(val providers: List<ProviderView>, val declarationErrors: List<String>, val notes: List<String>, val strategies: List<String>)

data class RouteRow(val provider: String, val model: String, val eligible: Boolean, val reasons: List<String>, val cost: String)

data class RouteView(val strategy: String, val selected: String?, val rationale: String, val rows: List<RouteRow>, val fallback: List<String>, val cost: String, val notes: List<String>)

data class ModelChoice(val provider: String, val model: String)

data class ReviewStart(val sessionId: String, val workflowRunId: String, val status: String, val created: Boolean)

/** Words used across the Idea Lab screens, and the tone each status takes. */
object IdeaVocabulary {
    val Origins = listOf("human", "ai_suggested", "imported")
    val Statuses = listOf("draft", "awaiting_review", "accepted", "rejected", "archived")
    val Timeframes = listOf("M1", "M5", "M15", "M30", "H1", "H4", "D1", "W1")

    fun originLabel(o: String) = when (o) {
        "human" -> "Your idea"
        "ai_suggested" -> "AI-suggested (untested)"
        "imported" -> "Imported"
        else -> o
    }

    fun statusTone(s: String): Tone = when (s) {
        "accepted", "approved" -> Tone.Info
        "rejected", "failed", "live_test_failed" -> Tone.Failure
        "awaiting_review", "awaiting_approval", "configured_not_live_tested", "not_executed" -> Tone.Uncertain
        "live_test_passed" -> Tone.Info
        else -> Tone.Neutral
    }

    fun positionTone(p: String): Tone = when (p) {
        "support" -> Tone.Info
        "oppose", "block" -> Tone.Failure
        "uncertain", "needs_clarification", "unparsed" -> Tone.Uncertain
        else -> Tone.Neutral
    }

    /** Actions the backend accepts from each idea status. */
    fun actions(status: String): List<String> = when (status) {
        "draft" -> listOf("submit", "accept", "reject", "archive")
        "awaiting_review" -> listOf("accept", "reject", "archive")
        "accepted" -> listOf("reject", "archive")
        "rejected" -> listOf("archive")
        "archived" -> listOf("restore")
        else -> emptyList()
    }
}

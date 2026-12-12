package ai.thanos.data.infinity

import ai.thanos.core.network.DiscoveryApi
import ai.thanos.core.network.FormalizeRequestBody
import ai.thanos.core.network.IdeaDecisionRequestBody
import ai.thanos.core.network.IdeaFieldsBody
import ai.thanos.core.network.IdeaLabApi
import ai.thanos.core.network.IdeaRequestBody
import ai.thanos.core.network.ProposalDecisionBody
import ai.thanos.core.network.ProposalRequestBody
import ai.thanos.core.network.ModelSelectionBody
import ai.thanos.core.network.ProviderRequestBody
import ai.thanos.core.network.ReviewRequestBody
import ai.thanos.core.network.RouteRequestBody
import ai.thanos.core.network.SuggestRequestBody
import ai.thanos.core.network.TargetBody
import ai.thanos.core.network.VersionRequestBody
import ai.thanos.core.network.apiFailure
import ai.thanos.domain.infinity.Candidate
import ai.thanos.domain.infinity.DatasetOption
import ai.thanos.domain.infinity.Idea
import ai.thanos.domain.infinity.IdeaChanges
import ai.thanos.domain.infinity.IdeaDetail
import ai.thanos.domain.infinity.IdeaInput
import ai.thanos.domain.infinity.IdeaLabRepository
import ai.thanos.domain.infinity.IdeaRow
import ai.thanos.domain.infinity.InfinityException
import ai.thanos.domain.infinity.Interpretation
import ai.thanos.domain.infinity.ModelChoice
import ai.thanos.domain.infinity.ProposalView
import ai.thanos.domain.infinity.DiscoveredModel
import ai.thanos.domain.infinity.ModelSelection
import ai.thanos.domain.infinity.ProviderOverview
import ai.thanos.domain.infinity.ReviewStart
import ai.thanos.domain.infinity.RoleView
import ai.thanos.domain.infinity.RouteView
import ai.thanos.domain.infinity.SessionView
import kotlin.coroutines.cancellation.CancellationException

/**
 * The Idea Lab over the real backend: /infinity/ideas..., /infinity/proposals,
 * /infinity/agents, /infinity/suggestions and /ai/intelligence. Every failure
 * becomes an InfinityException with the backend's own code and message.
 */
class IdeaLabRemoteRepository(
    private val api: IdeaLabApi,
    private val discovery: DiscoveryApi,
) : IdeaLabRepository {

    private suspend fun <T> call(block: suspend () -> T): T = try {
        block()
    } catch (e: CancellationException) {
        throw e
    } catch (e: InfinityException) {
        throw e
    } catch (e: Exception) {
        throw InfinityException(problemOf(apiFailure(e)))
    }

    override suspend fun ideas(status: String?, origin: String?): List<IdeaRow> = call {
        api.ideas(status = status, origin = origin).ideas.map(::ideaRow)
    }

    override suspend fun create(input: IdeaInput, submit: Boolean): Idea = call {
        idea(api.createIdea(IdeaRequestBody(
            title = input.title, description = input.description, market = input.market,
            timeframe = input.timeframe, domain = input.domain,
            expectedRelationship = input.expectedRelationship, expression = input.expression,
            feature = input.feature, observations = input.observations.ifEmpty { null },
            assumptions = input.assumptions.ifEmpty { null }, alternatives = input.alternatives.ifEmpty { null },
            dataPreference = input.dataPreference, instructions = input.instructions, submit = submit,
        )))
    }

    override suspend fun detail(ideaId: String): IdeaDetail = call { ideaDetail(api.idea(ideaId)) }

    override suspend fun revise(ideaId: String, baseVersion: Int, changes: IdeaChanges, note: String): Idea = call {
        // Only changed fields are sent; the backend refuses a revision that changes nothing.
        idea(api.revise(ideaId, VersionRequestBody(baseVersion, IdeaFieldsBody(
            title = changes.title, description = changes.description, market = changes.market,
            timeframe = changes.timeframe, domain = changes.domain,
            expectedRelationship = changes.expectedRelationship, expression = changes.expression,
            feature = changes.feature, observations = changes.observations, assumptions = changes.assumptions,
            alternatives = changes.alternatives, dataPreference = changes.dataPreference,
            instructions = changes.instructions,
        ), note)))
    }

    override suspend fun decide(ideaId: String, action: String, reason: String): Idea = call {
        idea(api.decide(ideaId, IdeaDecisionRequestBody(action, reason)))
    }

    override suspend fun interpret(ideaId: String): Interpretation = call { interpretation(api.interpret(ideaId).interpretation) }

    override suspend fun candidates(ideaId: String): List<Candidate> = call { api.candidates(ideaId).candidates.map(::candidate) }

    override suspend fun formalize(ideaId: String, candidateId: String, answers: Map<String, String>, datasets: List<String>): String = call {
        api.formalize(ideaId, candidateId, FormalizeRequestBody(answers, datasets)).recordId
    }

    override suspend fun startReview(ideaId: String, useProviders: Boolean, participants: List<ModelChoice>): ReviewStart = call {
        val r = api.startReview(ideaId, ReviewRequestBody(useProviders, participants.map { TargetBody(it.provider, it.model) }))
        ReviewStart(r.sessionId, r.workflowRunId, r.status, r.created)
    }

    override suspend fun review(ideaId: String, sessionId: String): SessionView = call { session(api.review(ideaId, sessionId)) }

    override suspend fun propose(ideaId: String, hypothesisId: String): ProposalView = call {
        proposalView(api.createProposal(ideaId, ProposalRequestBody(hypothesisId)))
    }

    override suspend fun proposals(): List<ProposalView> = call { api.proposals().proposals.map(::proposalView) }

    override suspend fun proposal(proposalId: String): ProposalView = call { proposalView(api.proposal(proposalId)) }

    override suspend fun decideProposal(proposalId: String, approve: Boolean, hash: String, reason: String): ProposalView = call {
        proposalView(api.decideProposal(proposalId, ProposalDecisionBody(if (approve) "approve" else "reject", approve, hash, reason)))
    }

    override suspend fun suggest(limit: Int): List<Idea> = call { api.suggest(SuggestRequestBody(limit)).created.map(::idea) }

    override suspend fun roles(): List<RoleView> = call { api.agents().roles.map(::role) }

    override suspend fun providers(): ProviderOverview = call { providerOverview(api.providers()) }

    override suspend fun route(strategy: String, model: String): RouteView = call {
        routeView(api.route(RouteRequestBody(strategy = strategy, model = model)))
    }

    override suspend fun discover(provider: String): List<DiscoveredModel> = call {
        val d = api.discover(ProviderRequestBody(provider))
        if (d.outcome != "succeeded") throw InfinityException(
            ai.thanos.domain.infinity.Problem(ai.thanos.domain.infinity.ProblemKind.Server, "Discovery failed", d.errorKind ?: d.outcome),
        )
        d.models.map { DiscoveredModel(it.modelId, it.contextWindow, chosen = it.registered) }
    }

    override suspend fun modelSelection(): ModelSelection = call { modelSelection(api.modelSelection()) }

    override suspend fun chooseModels(provider: String, models: List<String>): ModelSelection = call {
        modelSelection(api.chooseModels(provider, ModelSelectionBody(models)))
    }

    override suspend fun probe(provider: String, model: String): String = call {
        val p = api.probe(TargetBody(provider, model))
        listOfNotNull(p.outcome, p.errorKind, p.latencyMs?.let { "${ai.thanos.core.network.formatNumber(it)} ms" },
            if (p.mocked) "mocked" else "live").joinToString(" · ")
    }

    override suspend fun datasets(): List<DatasetOption> = call {
        discovery.datasets().datasets.filter { it.accepted }.map(::datasetOption)
    }
}

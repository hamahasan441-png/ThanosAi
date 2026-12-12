package ai.thanos.domain.infinity

import kotlin.coroutines.cancellation.CancellationException
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch

/** Everything the Idea Lab screens read and do. Implemented in :data over the real API. */
interface IdeaLabRepository {
    suspend fun ideas(status: String?, origin: String?): List<IdeaRow>
    suspend fun create(input: IdeaInput, submit: Boolean): Idea
    suspend fun detail(ideaId: String): IdeaDetail
    suspend fun revise(ideaId: String, baseVersion: Int, changes: IdeaChanges, note: String): Idea
    suspend fun decide(ideaId: String, action: String, reason: String): Idea
    suspend fun interpret(ideaId: String): Interpretation
    suspend fun candidates(ideaId: String): List<Candidate>
    suspend fun formalize(ideaId: String, candidateId: String, answers: Map<String, String>, datasets: List<String>): String
    suspend fun startReview(ideaId: String, useProviders: Boolean, participants: List<ModelChoice>): ReviewStart
    suspend fun review(ideaId: String, sessionId: String): SessionView
    suspend fun propose(ideaId: String, hypothesisId: String): ProposalView
    suspend fun proposals(): List<ProposalView>
    suspend fun proposal(proposalId: String): ProposalView
    suspend fun decideProposal(proposalId: String, approve: Boolean, hash: String, reason: String): ProposalView
    suspend fun suggest(limit: Int): List<Idea>
    suspend fun roles(): List<RoleView>
    suspend fun providers(): ProviderOverview
    suspend fun route(strategy: String, model: String): RouteView
    suspend fun discover(provider: String): List<DiscoveredModel>
    suspend fun modelSelection(): ModelSelection
    suspend fun chooseModels(provider: String, models: List<String>): ModelSelection
    suspend fun probe(provider: String, model: String): String
    suspend fun datasets(): List<DatasetOption>
}

data class Editing(val ideaId: String, val version: Int, val loaded: IdeaDraft)

data class IdeaLabState(
    val ideas: Section<List<IdeaRow>> = Section(),
    val originFilter: String? = null,
    val statusFilter: String? = null,
    val draft: IdeaDraft = IdeaDraft(),
    val draftErrors: List<String> = emptyList(),
    /** Set when the draft edits an existing idea: the idea, the version it was loaded at and its fields then. */
    val editing: Editing? = null,
    val ideaId: String? = null,
    val detail: Section<IdeaDetail> = Section(),
    val answers: Map<String, String> = emptyMap(),
    val chosenDatasets: List<String> = emptyList(),
    val formalizeErrors: List<String> = emptyList(),
    val datasets: Section<List<DatasetOption>> = Section(),
    val sessionId: String? = null,
    val session: Section<SessionView> = Section(),
    val proposals: Section<List<ProposalView>> = Section(),
    val proposalId: String? = null,
    val proposal: Section<ProposalView> = Section(),
    val roles: Section<List<RoleView>> = Section(),
    val providers: Section<ProviderOverview> = Section(),
    val selection: Section<ModelSelection> = Section(),
    /** The last discovery per provider, kept so its models can be chosen. */
    val discovered: Map<String, List<DiscoveredModel>> = emptyMap(),
    val route: Section<RouteView> = Section(),
    val participants: List<ModelChoice> = emptyList(),
    val busy: Set<String> = emptySet(),
    val message: Message? = null,
)

/**
 * State and actions for the Idea Lab, independent of Android (JVM-tested).
 * Nothing is shown as saved, approved or reviewed until the backend says so;
 * a failure keeps the last good data and shows the backend's reason.
 */
class IdeaLabController(
    private val repo: IdeaLabRepository,
    private val scope: CoroutineScope,
    private val now: () -> Long = System::currentTimeMillis,
    private val sleep: suspend (Long) -> Unit = { delay(it) },
) {
    private val _state = MutableStateFlow(IdeaLabState())
    val state: StateFlow<IdeaLabState> = _state.asStateFlow()
    private var messageId = 0L

    private class ProblemThrowable(val problem: Problem) : Exception(problem.detail)

    private suspend fun <T> attempt(block: suspend () -> T): Result<T> = try {
        Result.success(block())
    } catch (e: CancellationException) {
        throw e
    } catch (e: InfinityException) {
        Result.failure(ProblemThrowable(e.problem))
    } catch (e: Exception) {
        Result.failure(ProblemThrowable(Problem(ProblemKind.Client, "Unexpected client error", e.message ?: e.javaClass.simpleName)))
    }

    private fun problemOf(r: Result<*>): Problem? = (r.exceptionOrNull() as? ProblemThrowable)?.problem

    private fun <T> load(
        get: (IdeaLabState) -> Section<T>,
        set: (IdeaLabState, Section<T>) -> IdeaLabState,
        stillWanted: (IdeaLabState) -> Boolean = { true },
        block: suspend () -> T,
    ) {
        if (get(_state.value).loading) return
        _state.update { set(it, get(it).copy(loading = true)) }
        scope.launch {
            val r = attempt(block)
            _state.update { s ->
                if (!stillWanted(s)) s else {
                    val old = get(s)
                    set(s, problemOf(r)?.let { old.copy(loading = false, problem = it) }
                        ?: Section(r.getOrThrow(), false, null, now()))
                }
            }
        }
    }

    private fun act(key: String, block: suspend () -> Pair<String, Tone>, after: () -> Unit = {}) {
        var claimed = false
        _state.update { s -> if (key in s.busy) s else s.copy(busy = s.busy + key).also { claimed = true } }
        if (!claimed) return
        scope.launch {
            val r = attempt(block)
            _state.update { s ->
                val (text, tone) = r.getOrNull() ?: problemOf(r)!!.let { "${it.title}: ${it.detail}" to Tone.Failure }
                s.copy(busy = s.busy - key, message = Message(++messageId, text, tone))
            }
            if (r.isSuccess) after()
        }
    }

    fun dismissMessage() = _state.update { it.copy(message = null) }

    // ------------------------------------------------------------- loads
    fun loadIdeas(origin: String? = _state.value.originFilter, status: String? = _state.value.statusFilter) {
        if (origin != _state.value.originFilter || status != _state.value.statusFilter) {
            _state.update { it.copy(originFilter = origin, statusFilter = status, ideas = it.ideas.copy(loading = false)) }
        }
        load({ it.ideas }, { s, v -> s.copy(ideas = v) }, { it.originFilter == origin && it.statusFilter == status }) {
            repo.ideas(status, origin)
        }
    }

    fun loadDatasets() = load({ it.datasets }, { s, v -> s.copy(datasets = v) }) { repo.datasets() }
    fun loadProposals() = load({ it.proposals }, { s, v -> s.copy(proposals = v) }) { repo.proposals() }
    fun loadRoles() = load({ it.roles }, { s, v -> s.copy(roles = v) }) { repo.roles() }
    fun loadProviders() = load({ it.providers }, { s, v -> s.copy(providers = v) }) { repo.providers() }

    fun openIdea(ideaId: String, refresh: Boolean = false) {
        if (_state.value.ideaId != ideaId) {
            _state.update { it.copy(ideaId = ideaId, detail = Section(), answers = emptyMap(), formalizeErrors = emptyList()) }
        } else if (refresh) {
            _state.update { it.copy(detail = it.detail.copy(loading = false)) }
        }
        load({ it.detail }, { s, v -> s.copy(detail = v) }, { it.ideaId == ideaId }) { repo.detail(ideaId) }
    }

    fun openProposal(proposalId: String) {
        if (_state.value.proposalId != proposalId) _state.update { it.copy(proposalId = proposalId, proposal = Section()) }
        else _state.update { it.copy(proposal = it.proposal.copy(loading = false)) }
        load({ it.proposal }, { s, v -> s.copy(proposal = v) }, { it.proposalId == proposalId }) { repo.proposal(proposalId) }
    }

    fun openSession(ideaId: String, sessionId: String) {
        if (_state.value.sessionId != sessionId) _state.update { it.copy(sessionId = sessionId, session = Section()) }
        load({ it.session }, { s, v -> s.copy(session = v) }, { it.sessionId == sessionId }) { repo.review(ideaId, sessionId) }
    }

    /** Refreshes a council session until all roles have reported or its run ended. */
    suspend fun watchSession(ideaId: String, sessionId: String) {
        var wait = PollMs
        while (true) {
            val r = attempt { repo.review(ideaId, sessionId) }
            if (_state.value.sessionId != sessionId) return
            val p = problemOf(r)
            _state.update { s ->
                if (s.sessionId != sessionId) s
                else s.copy(session = p?.let { s.session.copy(problem = it) } ?: Section(r.getOrThrow(), false, null, now()))
            }
            val v = r.getOrNull()
            if (v != null) {
                if (v.finished || (v.runStatus != null && InfinityVocabulary.isTerminal(v.runStatus))) return
                wait = PollMs
            } else {
                if (p!!.kind in StopPolling) return
                wait = (wait * 2).coerceAtMost(MaxBackoffMs)
            }
            sleep(wait)
        }
    }

    fun explainRoute(strategy: String, model: String = "") {
        _state.update { it.copy(route = it.route.copy(loading = false)) }
        load({ it.route }, { s, v -> s.copy(route = v) }) { repo.route(strategy, model) }
    }

    // ------------------------------------------------------------- forms
    fun editDraft(change: (IdeaDraft) -> IdeaDraft) = _state.update { it.copy(draft = change(it.draft), draftErrors = emptyList()) }

    fun newDraft() = _state.update { it.copy(draft = IdeaDraft(), editing = null, draftErrors = emptyList()) }

    /** Loads the idea's current fields into the form; saving makes a new version. */
    fun editIdea(detail: IdeaDetail) {
        val f = detail.idea.fields.associate { it.label to it.value }
        val loaded = IdeaDraft(
            title = f["title"].orEmpty(), description = f["description"].orEmpty(),
            market = f["market"].orEmpty(), timeframe = f["timeframe"].orEmpty(),
            domain = f["domain"].orEmpty(), expectedRelationship = f["expected_relationship"].orEmpty(),
            expression = f["expression"].orEmpty(), feature = f["feature"].orEmpty(),
            observations = f["observations"].orEmpty(), assumptions = f["assumptions"].orEmpty(),
            alternatives = f["alternatives"].orEmpty(), dataPreference = f["data_preference"].orEmpty(),
            instructions = f["instructions"].orEmpty(),
        )
        _state.update { it.copy(editing = Editing(detail.idea.id, detail.idea.version, loaded), draftErrors = emptyList(), draft = loaded) }
    }

    fun setAnswer(questionId: String, text: String) =
        _state.update { it.copy(answers = it.answers + (questionId to text.take(500)), formalizeErrors = emptyList()) }

    fun toggleDataset(label: String) = _state.update {
        val now = if (label in it.chosenDatasets) it.chosenDatasets - label else it.chosenDatasets + label
        it.copy(chosenDatasets = now, formalizeErrors = emptyList())
    }

    fun toggleParticipant(choice: ModelChoice) = _state.update {
        it.copy(participants = if (choice in it.participants) it.participants - choice else (it.participants + choice).take(6))
    }

    // ------------------------------------------------------------ actions
    /** Saves the draft: a new idea, or a new version of the idea being edited. */
    fun save(submit: Boolean, note: String = "") {
        val (input, errors) = validateIdea(_state.value.draft)
        if (input == null) {
            _state.update { it.copy(draftErrors = errors) }
            return
        }
        val editing = _state.value.editing
        val changes = editing?.let { ideaChanges(it.loaded, input) }
        if (changes != null && changes.isEmpty) {
            _state.update { it.copy(draftErrors = listOf("Nothing changed; a new version needs a change.")) }
            return
        }
        act(ActionSave, {
            val idea = if (editing == null) repo.create(input, submit) else repo.revise(editing.ideaId, editing.version, changes!!, note)
            _state.update { it.copy(draft = IdeaDraft(), editing = null, ideaId = idea.id, detail = Section()) }
            (if (editing == null) "Idea saved by the backend as ${idea.status} (version ${idea.version})."
            else "Version ${idea.version} saved; earlier versions are kept.") to Tone.Info
        }) {
            loadIdeasFresh()
            _state.value.ideaId?.let { openIdea(it, refresh = true) }
        }
    }

    private fun loadIdeasFresh() {
        _state.update { it.copy(ideas = it.ideas.copy(loading = false)) }
        loadIdeas()
    }

    private fun refreshIdea(ideaId: String) = openIdea(ideaId, refresh = true)

    fun decide(ideaId: String, action: String, reason: String = "") = act("$ActionDecide:$ideaId", {
        val idea = repo.decide(ideaId, action, reason)
        "The idea is now ${idea.status} (backend confirmed)." to Tone.Info
    }) { refreshIdea(ideaId); loadIdeasFresh() }

    fun interpret(ideaId: String) = act("$ActionInterpret:$ideaId", {
        val i = repo.interpret(ideaId)
        (if (i.clarifications.isEmpty()) "Interpretation stored; no open question." else
            "Interpretation stored with ${i.clarifications.size} open question(s); nothing was assumed.") to
            (if (i.clarifications.isEmpty()) Tone.Info else Tone.Uncertain)
    }) { refreshIdea(ideaId) }

    fun proposeCandidates(ideaId: String) = act("$ActionCandidates:$ideaId", {
        val c = repo.candidates(ideaId)
        "${c.size} candidate hypotheses stored (untested; evidence level 0)." to Tone.Info
    }) { refreshIdea(ideaId) }

    fun formalize(ideaId: String, candidate: Candidate) {
        val s = _state.value
        val errors = validateFormalize(candidate, s.answers, s.chosenDatasets)
        if (errors.isNotEmpty()) {
            _state.update { it.copy(formalizeErrors = errors) }
            return
        }
        val answers = candidate.clarificationsNeeded.associateWith { s.answers[it].orEmpty().trim() }
        act("$ActionFormalize:${candidate.recordId}", {
            val id = repo.formalize(ideaId, candidate.recordId, answers, s.chosenDatasets)
            "Hypothesis $id stored with the idea id, your wording and its transformation history." to Tone.Info
        }) { refreshIdea(ideaId) }
    }

    fun propose(ideaId: String, hypothesisId: String) = act("$ActionPropose:$hypothesisId", {
        val p = repo.propose(ideaId, hypothesisId)
        _state.update { it.copy(proposalId = p.recordId, proposal = Section(p, false, null, now())) }
        "Proposal ${p.recordId} stored, awaiting your approval. Nothing runs before you approve." to Tone.Uncertain
    }) { refreshIdea(ideaId); loadProposalsFresh() }

    private fun loadProposalsFresh() {
        _state.update { it.copy(proposals = it.proposals.copy(loading = false)) }
        loadProposals()
    }

    /** The UI asks for confirmation first; approval starts one discovery cycle. */
    fun decideProposal(p: ProposalView, approve: Boolean, reason: String = "") {
        val hash = p.hash ?: return
        act("$ActionProposal:${p.recordId}", {
            val v = repo.decideProposal(p.recordId, approve, hash, reason)
            _state.update { it.copy(proposalId = v.recordId, proposal = Section(v, false, null, now())) }
            (if (approve) "Approved. Workflow run ${v.workflowRunId ?: "?"} is ${v.runStatus ?: "queued"}; findings appear only after it ends and M9 verifies them."
            else "Proposal rejected; nothing was started.") to Tone.Info
        }) { loadProposalsFresh(); p.ideaId?.let { refreshIdea(it) } }
    }

    fun startReview(ideaId: String, useProviders: Boolean) {
        val parts = if (useProviders) _state.value.participants else emptyList()
        if (useProviders && parts.isEmpty()) {
            _state.update { it.copy(message = Message(++messageId, "Choose at least one configured provider model, or review without providers.", Tone.Uncertain)) }
            return
        }
        act("$ActionReview:$ideaId", {
            val r = repo.startReview(ideaId, useProviders, parts)
            _state.update { it.copy(sessionId = r.sessionId, session = Section()) }
            (if (r.created) "Council review accepted: run ${r.workflowRunId} is ${r.status}."
            else "This review was already submitted; run ${r.workflowRunId} (${r.status}) is reused.") to Tone.Info
        }) { _state.value.sessionId?.let { openSession(ideaId, it) } }
    }

    fun suggest() = act(ActionSuggest, {
        val made = repo.suggest(5)
        (if (made.isEmpty()) "No new suggestion: the knowledge graph offered nothing that is not already an idea."
        else "${made.size} AI-suggested idea(s) added for your review. They are untested ideas, not findings.") to Tone.Uncertain
    }) {
        _state.update { it.copy(ideas = it.ideas.copy(loading = false)) }
        loadIdeas("ai_suggested", null)
    }

    fun discover(provider: String) = act("$ActionDiscover:$provider", {
        val found = repo.discover(provider)
        _state.update { it.copy(discovered = it.discovered + (provider to found)) }
        (if (found.isEmpty()) "$provider listed no model id."
        else "$provider listed ${found.size} model id(s). None is used until you choose it (Use).") to Tone.Info
    })

    fun loadSelection() = load({ it.selection }, { s, v -> s.copy(selection = v) }) { repo.modelSelection() }

    /** Add [model] to [provider]'s chosen list. A blank or duplicate id changes nothing. */
    fun useModel(provider: String, model: String) {
        val id = model.trim()
        val current = chosenModels(provider)
        if (id.isEmpty() || id in current) return
        val max = _state.value.selection.data?.maxModels ?: 20
        if (current.size >= max) {
            _state.update { it.copy(message = Message(++messageId, "At most $max models per provider; remove one first.", Tone.Uncertain)) }
            return
        }
        saveChoice(provider, current + id, "$provider/$id chosen. Routing can now use it.")
    }

    fun dropModel(provider: String, model: String) {
        val current = chosenModels(provider)
        if (model !in current) return
        saveChoice(provider, current - model,
            if (current.size == 1) "$provider has no chosen model now; the server's list (if any) applies." else "$provider/$model removed.")
    }

    private fun chosenModels(provider: String): List<String> {
        val sel = _state.value.selection.data
        if (sel?.source?.get(provider) == "selection") return sel.chosen[provider].orEmpty()
        return emptyList()
    }

    private fun saveChoice(provider: String, models: List<String>, done: String) = act("$ActionChoose:$provider", {
        val v = repo.chooseModels(provider, models)
        _state.update { s ->
            val chosen = v.chosen[provider].orEmpty().toSet()
            s.copy(
                selection = Section(v, false, null, now()),
                discovered = s.discovered[provider]?.let { list ->
                    s.discovered + (provider to list.map { it.copy(chosen = it.modelId in chosen) })
                } ?: s.discovered,
            )
        }
        done to Tone.Info
    }) { _state.update { it.copy(providers = it.providers.copy(loading = false)) }; loadProviders() }

    fun probe(provider: String, model: String) = act("$ActionProbe:$provider/$model", {
        val outcome = repo.probe(provider, model)
        "Probe of $provider/$model: $outcome." to if (outcome.startsWith("passed")) Tone.Info else Tone.Failure
    }) { _state.update { it.copy(providers = it.providers.copy(loading = false)) }; loadProviders() }

    companion object {
        const val PollMs = 3_000L
        const val MaxBackoffMs = 30_000L
        const val ActionSave = "save"
        const val ActionDecide = "decide"
        const val ActionInterpret = "interpret"
        const val ActionCandidates = "candidates"
        const val ActionFormalize = "formalize"
        const val ActionPropose = "propose"
        const val ActionProposal = "proposal"
        const val ActionReview = "review"
        const val ActionSuggest = "suggest"
        const val ActionDiscover = "discover"
        const val ActionChoose = "choose"
        const val ActionProbe = "probe"
        private val StopPolling = setOf(ProblemKind.SignedOut, ProblemKind.Forbidden, ProblemKind.NotFound, ProblemKind.NotConfigured)
    }
}

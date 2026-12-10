package ai.thanos.feature.infinity

import ai.thanos.core.design.infinity.Infinity
import ai.thanos.core.design.infinity.TerminalPanel
import ai.thanos.domain.infinity.Badge
import ai.thanos.domain.infinity.Candidate
import ai.thanos.domain.infinity.ContributionView
import ai.thanos.domain.infinity.Fact
import ai.thanos.domain.infinity.HypothesisView
import ai.thanos.domain.infinity.IdeaDetail
import ai.thanos.domain.infinity.IdeaLabController
import ai.thanos.domain.infinity.IdeaLabState
import ai.thanos.domain.infinity.IdeaRow
import ai.thanos.domain.infinity.IdeaVocabulary
import ai.thanos.domain.infinity.IdentityView
import ai.thanos.domain.infinity.Interpretation
import ai.thanos.domain.infinity.ProposalView
import ai.thanos.domain.infinity.RelatedView
import ai.thanos.domain.infinity.RoleView
import ai.thanos.domain.infinity.Section
import ai.thanos.domain.infinity.Target
import ai.thanos.domain.infinity.Tone
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.lazy.LazyListScope
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.Button
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.semantics.LiveRegionMode
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.liveRegion
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.unit.dp

/** Navigation for the Idea Lab pages, on top of the command center's. */
data class IdeaLabNav(
    val base: InfinityNav,
    val onIdea: (String) -> Unit,
    val onProposal: (String) -> Unit,
    val onSession: (ideaId: String, sessionId: String) -> Unit,
)

/** Shared header text: what an idea is and is not. */
const val IdeaIsNotEvidence = "An idea, a hypothesis candidate or an agent's opinion is not evidence. " +
    "Evidence comes only from an approved discovery cycle and M9 verification."

private val ideaTabs = listOf("My ideas", "New idea", "AI suggestions", "Proposals", "Council")

private fun Section<IdentityView>.mayWrite() = data?.canWriteResearch != false

@Composable
private fun SubTitle(text: String) = Text(text, style = MaterialTheme.typography.titleSmall, color = Infinity.colors.text)

@Composable
private fun Errors(errors: List<String>, tag: String) {
    if (errors.isEmpty()) return
    Column(Modifier.semantics { liveRegion = LiveRegionMode.Polite }.testTag(tag)) {
        errors.forEach { Text(it, color = Infinity.colors.red, style = MaterialTheme.typography.bodySmall) }
    }
}

@Composable
private fun StatusBadge(status: String) = BadgeChip(Badge(status.replace('_', ' '), IdeaVocabulary.statusTone(status)))

@Composable
private fun OriginBadge(origin: String) =
    BadgeChip(Badge(IdeaVocabulary.originLabel(origin), if (origin == "ai_suggested") Tone.Uncertain else Tone.Neutral))

// ---------------------------------------------------------------- Ideas section

@Composable
fun IdeasScreen(state: IdeaLabState, identity: Section<IdentityView>, c: IdeaLabController, nav: IdeaLabNav) {
    var tab by rememberSaveable { mutableIntStateOf(0) }
    LaunchedEffect(tab) {
        when (tab) {
            0 -> c.loadIdeas()
            2 -> c.loadIdeas("ai_suggested", null)
            3 -> c.loadProposals()
            4 -> c.loadRoles()
        }
    }
    InfinityShell(InfinitySection.Ideas, "Idea Lab", identity, state.message, nav.base, c::dismissMessage) {
        item("tabs") { SubTabs(ideaTabs, tab) { tab = it } }
        item("lab-note") { Muted(IdeaIsNotEvidence) }
        when (tab) {
            0 -> inboxItems(state, c, nav)
            1 -> ideaFormItems(state, identity, c)
            2 -> suggestionItems(state, identity, c, nav)
            3 -> proposalListItems(state, c, nav)
            else -> councilItems(state, c)
        }
    }
}

private fun LazyListScope.inboxItems(state: IdeaLabState, c: IdeaLabController, nav: IdeaLabNav) {
    item("filters") {
        TerminalPanel(title = "My ideas") {
            Muted("Origin")
            ChoiceChips(listOf<String?>(null) + IdeaVocabulary.Origins, { it == state.originFilter },
                { it?.let(IdeaVocabulary::originLabel) ?: "all" }) { c.loadIdeas(it, state.statusFilter) }
            Muted("Status")
            ChoiceChips(listOf<String?>(null) + IdeaVocabulary.Statuses, { it == state.statusFilter },
                { it?.replace('_', ' ') ?: "all" }) { c.loadIdeas(state.originFilter, it) }
        }
    }
    sectionItems("ideas", state.ideas, "Requesting ideas…", "No idea matches",
        "Write one in New idea, or ask for AI suggestions.", { it.isEmpty() }, { c.loadIdeas() }) { rows ->
        items(rows, key = { "idea-${it.id}" }) { IdeaRowPanel(it, nav) }
    }
}

@Composable
private fun IdeaRowPanel(r: IdeaRow, nav: IdeaLabNav) {
    TerminalPanel {
        RowLink(onClick = { nav.onIdea(r.id) }) {
            Body(r.title)
            Row(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalAlignment = Alignment.CenterVertically) {
                OriginBadge(r.origin)
                StatusBadge(r.status)
                Muted("v${r.version}")
            }
            Muted(listOfNotNull(r.market, r.timeframe, "by ${r.createdBy}").joinToString(" · "))
        }
    }
}

private fun LazyListScope.ideaFormItems(state: IdeaLabState, identity: Section<IdentityView>, c: IdeaLabController) {
    item("idea-form") { IdeaForm(state, identity, c) }
}

@Composable
private fun Field(label: String, value: String, tag: String, lines: Int = 1, onChange: (String) -> Unit) {
    OutlinedTextField(
        value = value,
        onValueChange = onChange,
        label = { Text(label) },
        singleLine = lines == 1,
        minLines = lines,
        modifier = Modifier.fillMaxWidth().testTag(tag),
    )
}

@Composable
fun IdeaForm(state: IdeaLabState, identity: Section<IdentityView>, c: IdeaLabController) {
    val d = state.draft
    val editing = state.editing
    val busy = IdeaLabController.ActionSave in state.busy
    var note by rememberSaveable { mutableStateOf("") }
    TerminalPanel(title = if (editing == null) "Write an idea" else "Edit idea · new version from v${editing.version}") {
        Muted("Your wording is stored exactly as written and kept in every later step. Nothing is assumed for you.")
        if (!identity.mayWrite()) {
            Body("Your role has no research:write permission; the backend would refuse this request.", Infinity.colors.amber)
        }
        Field("Title *", d.title, "idea-title") { v -> c.editDraft { it.copy(title = v) } }
        Field("Description *", d.description, "idea-description", 4) { v -> c.editDraft { it.copy(description = v) } }
        Row(horizontalArrangement = Arrangement.spacedBy(12.dp)) {
            Column(Modifier.weight(1f)) { Field("Market", d.market, "idea-market") { v -> c.editDraft { it.copy(market = v) } } }
            Column(Modifier.weight(1f)) { Field("Domain", d.domain, "idea-domain") { v -> c.editDraft { it.copy(domain = v) } } }
        }
        Muted("Timeframe")
        ChoiceChips(listOf("") + IdeaVocabulary.Timeframes, { it == d.timeframe.uppercase() }, { it.ifEmpty { "none" } }) { v ->
            c.editDraft { it.copy(timeframe = v) }
        }
        Field("Expected relationship", d.expectedRelationship, "idea-relationship", 2) { v -> c.editDraft { it.copy(expectedRelationship = v) } }
        Field("Feature or variable", d.feature, "idea-feature") { v -> c.editDraft { it.copy(feature = v) } }
        Field("Expression (checked, never executed)", d.expression, "idea-expression") { v -> c.editDraft { it.copy(expression = v) } }
        Field("Observations (one per line)", d.observations, "idea-observations", 3) { v -> c.editDraft { it.copy(observations = v) } }
        Field("Assumptions (one per line)", d.assumptions, "idea-assumptions", 2) { v -> c.editDraft { it.copy(assumptions = v) } }
        Field("Alternative explanations (one per line)", d.alternatives, "idea-alternatives", 2) { v -> c.editDraft { it.copy(alternatives = v) } }
        Field("Data preference", d.dataPreference, "idea-data") { v -> c.editDraft { it.copy(dataPreference = v) } }
        Field("Instructions to the lab", d.instructions, "idea-instructions", 2) { v -> c.editDraft { it.copy(instructions = v) } }
        if (editing != null) Field("Why this change (kept in the history)", note, "idea-note") { note = it.take(500) }
        Errors(state.draftErrors, "idea-errors")
        val enabled = !busy && identity.mayWrite()
        if (editing == null) {
            Button(onClick = { c.save(submit = false) }, enabled = enabled, modifier = Modifier.fillMaxWidth().testTag("save-draft")) {
                Text(if (busy) "Saving… waiting for the backend" else "Save draft")
            }
            OutlinedButton(onClick = { c.save(submit = true) }, enabled = enabled, modifier = Modifier.fillMaxWidth().testTag("save-submit")) {
                Text("Save and submit for review")
            }
        } else {
            Button(onClick = { c.save(submit = false, note = note) }, enabled = enabled, modifier = Modifier.fillMaxWidth().testTag("save-version")) {
                Text(if (busy) "Saving… waiting for the backend" else "Save as version ${editing.version + 1}")
            }
            OutlinedButton(onClick = c::newDraft, enabled = !busy, modifier = Modifier.fillMaxWidth()) { Text("Discard the edit") }
        }
    }
}

private fun LazyListScope.suggestionItems(state: IdeaLabState, identity: Section<IdentityView>, c: IdeaLabController, nav: IdeaLabNav) {
    val busy = IdeaLabController.ActionSuggest in state.busy
    item("suggest") {
        TerminalPanel(title = "AI suggestions", accent = Infinity.colors.amber) {
            Body("Suggestions come from the knowledge graph's open questions and contradictions. Each one says where it came from, " +
                "why it was suggested, what is unknown and how it could be tested. A suggestion is an untested idea, never a finding.")
            Button(onClick = c::suggest, enabled = !busy && identity.mayWrite(), modifier = Modifier.fillMaxWidth().testTag("suggest")) {
                Text(if (busy) "Asking… waiting for the backend" else "Ask for suggestions")
            }
        }
    }
    sectionItems("suggested", state.ideas, "Requesting AI-suggested ideas…", "No AI suggestion yet",
        "Ask for suggestions above.", { it.isEmpty() }, { c.loadIdeas("ai_suggested", null) }) { rows ->
        items(rows, key = { "sugg-${it.id}" }) { IdeaRowPanel(it, nav) }
    }
}

private fun LazyListScope.proposalListItems(state: IdeaLabState, c: IdeaLabController, nav: IdeaLabNav) {
    item("proposals-note") {
        Muted("A research proposal runs only after you approve it. Approval starts one discovery cycle; its results still go through M9 verification.")
    }
    sectionItems("proposals", state.proposals, "Requesting research proposals…", "No research proposal",
        "Formalize a hypothesis in an idea's Studio, then propose research for it.", { it.isEmpty() }, c::loadProposals) { ps ->
        items(ps, key = { "prop-${it.recordId}" }) { p ->
            TerminalPanel {
                RowLink(onClick = { nav.onProposal(p.recordId) }) {
                    Body(p.question)
                    Row(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalAlignment = Alignment.CenterVertically) {
                        StatusBadge(p.status)
                        p.ideaTitle?.let { Muted("from: $it") }
                    }
                }
            }
        }
    }
}

private fun LazyListScope.councilItems(state: IdeaLabState, c: IdeaLabController) {
    item("council-note") {
        TerminalPanel(title = "Agent council") {
            Body("Every role is a governed agent: before each operation the Phase 14 registry decides whether it is allowed. " +
                "No role can run shell commands or code, read secrets or holdout rows, place orders, promote strategies or override approvals.")
            Muted("A majority of agents is not proof. A debate never raises an evidence level.")
        }
    }
    sectionItems("roles", state.roles, "Requesting the council's roles…", "No role returned",
        "The backend returned no agent roles.", { it.isEmpty() }, c::loadRoles) { roles ->
        items(roles, key = { "role-${it.agentId}" }) { RolePanel(it) }
    }
}

@Composable
private fun RolePanel(r: RoleView) {
    TerminalPanel(title = r.name) {
        Row(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalAlignment = Alignment.CenterVertically) {
            Muted("${r.agentId} · v${r.version}")
            if (r.usesProviders) BadgeChip(Badge("may call a model", Tone.Advanced))
        }
        Body(r.description)
        Facts(r.limits + Fact("Governance", r.governance))
        Muted("Allowed: ${r.allowed.joinToString().ifEmpty { "nothing" }}")
        Muted("Forbidden: ${r.forbidden.joinToString()}")
    }
}

// ---------------------------------------------------------- Hypothesis Studio

private val studioTabs = listOf("Idea", "Studio", "Council", "History")

@Composable
fun IdeaScreen(ideaId: String, state: IdeaLabState, identity: Section<IdentityView>, c: IdeaLabController, nav: IdeaLabNav) {
    var tab by rememberSaveable { mutableIntStateOf(0) }
    LaunchedEffect(ideaId) { c.openIdea(ideaId) }
    LaunchedEffect(tab) {
        if (tab == 1) c.loadDatasets()
        if (tab == 2) c.loadProviders()
    }
    val detail = state.detail.takeIf { state.ideaId == ideaId } ?: Section(loading = true)
    InfinityShell(null, detail.data?.idea?.title ?: "Idea", identity, state.message, nav.base, c::dismissMessage) {
        item("tabs") { SubTabs(studioTabs, tab) { tab = it } }
        sectionItems("idea", detail, "Requesting the idea…", "Idea not found", "", { false }, { c.openIdea(ideaId, refresh = true) }) { d ->
            when (tab) {
                0 -> ideaItems(d, state, identity, c)
                1 -> studioItems(d, state, identity, c, nav)
                2 -> ideaCouncilItems(d, state, identity, c, nav)
                else -> historyItems(d)
            }
        }
    }
}

private fun LazyListScope.ideaItems(d: IdeaDetail, state: IdeaLabState, identity: Section<IdentityView>, c: IdeaLabController) {
    val i = d.idea
    item("idea-head") {
        TerminalPanel(title = i.title, accent = if (i.origin == "ai_suggested") Infinity.colors.amber else null) {
            Row(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalAlignment = Alignment.CenterVertically) {
                OriginBadge(i.origin)
                StatusBadge(i.status)
                Muted("version ${i.version} · by ${i.createdBy}")
            }
            Facts(listOf(Fact("Evidence level", i.evidenceLevel)))
            Muted(if (i.recordsIntact) "Stored records match their hashes (integrity only, not validity)."
            else "A stored record does not match its hash.")
            if (!i.recordsIntact) Body("The idea's records failed their integrity check.", Infinity.colors.red)
            if (i.originDetail.isNotEmpty()) {
                SubTitle("Where it came from")
                Facts(i.originDetail)
            }
            SubTitle("Current fields")
            Facts(i.fields)
        }
    }
    item("idea-actions") { IdeaActions(d, state, identity, c) }
}

@Composable
private fun IdeaActions(d: IdeaDetail, state: IdeaLabState, identity: Section<IdentityView>, c: IdeaLabController) {
    val i = d.idea
    val busy = "${IdeaLabController.ActionDecide}:${i.id}" in state.busy
    var reason by rememberSaveable(i.id) { mutableStateOf("") }
    var confirm by rememberSaveable { mutableStateOf<String?>(null) }
    val editingThis = state.editing?.ideaId == i.id
    TerminalPanel(title = "Decide") {
        val actions = IdeaVocabulary.actions(i.status)
        if (actions.isEmpty()) Muted("No action is available from ${i.status}.")
        else {
            Field("Reason (kept in the history)", reason, "decision-reason") { reason = it.take(500) }
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                actions.forEach { a ->
                    OutlinedButton(
                        onClick = { if (a == "reject" || a == "archive") confirm = a else c.decide(i.id, a, reason) },
                        enabled = !busy && identity.mayWrite(),
                        modifier = Modifier.heightIn(min = Infinity.spacing.touch).testTag("decide-$a"),
                    ) { Text(a.replaceFirstChar { it.uppercase() }) }
                }
            }
        }
        if (i.status != "archived" && !editingThis) {
            OutlinedButton(onClick = { c.editIdea(d) }, enabled = identity.mayWrite(), modifier = Modifier.fillMaxWidth().testTag("edit-idea")) {
                Text("Edit (saves a new version)")
            }
        }
    }
    if (editingThis) IdeaForm(state, identity, c)
    confirm?.let { a ->
        ConfirmDialog(
            title = "${a.replaceFirstChar { it.uppercase() }} this idea?",
            text = "The idea and every version stay stored; this records your decision" +
                (if (reason.isBlank()) "." else " with the reason: $reason"),
            confirm = "Yes, $a",
            onConfirm = { c.decide(i.id, a, reason) },
            onDismiss = { confirm = null },
        )
    }
}

private fun LazyListScope.studioItems(d: IdeaDetail, state: IdeaLabState, identity: Section<IdentityView>, c: IdeaLabController, nav: IdeaLabNav) {
    val id = d.idea.id
    item("studio-interpret") {
        val busy = "${IdeaLabController.ActionInterpret}:$id" in state.busy
        TerminalPanel(title = "1 · Interpretation") {
            Muted("The lab reads your wording and lists what it understood. Anything vague becomes a question to you, not a guess.")
            d.interpretation?.let { InterpretationView(it, state, c) } ?: Muted("Not interpreted yet.")
            Button(onClick = { c.interpret(id) }, enabled = !busy && identity.mayWrite(), modifier = Modifier.fillMaxWidth().testTag("interpret")) {
                Text(if (busy) "Interpreting…" else if (d.interpretation == null) "Interpret" else "Interpret again")
            }
        }
    }
    item("studio-candidates-head") {
        val busy = "${IdeaLabController.ActionCandidates}:$id" in state.busy
        TerminalPanel(title = "2 · Candidate hypotheses") {
            Muted("Candidates are untested restatements of your idea in testable form (evidence level 0).")
            Button(onClick = { c.proposeCandidates(id) }, enabled = !busy && identity.mayWrite(),
                modifier = Modifier.fillMaxWidth().testTag("candidates")) {
                Text(if (busy) "Generating…" else "Generate candidates")
            }
        }
    }
    items(d.candidates, key = { "cand-${it.recordId}" }) { cand -> CandidatePanel(id, cand, d.interpretation, state, identity, c) }
    item("studio-hyp-head") { SubTitle("3 · Formal hypotheses") }
    if (d.hypotheses.isEmpty()) item("studio-hyp-empty") { Muted("No candidate has been formalized yet.") }
    items(d.hypotheses, key = { "hyp-${it.recordId}" }) { h -> HypothesisStudioPanel(id, h, state, identity, c) }
    item("studio-prop-head") { SubTitle("4 · Research proposals") }
    if (d.proposals.isEmpty()) item("studio-prop-empty") { Muted("No proposal for this idea.") }
    items(d.proposals, key = { "sprop-${it.recordId}" }) { p ->
        TerminalPanel {
            RowLink(onClick = { nav.onProposal(p.recordId) }) {
                Body(p.question)
                StatusBadge(p.status)
            }
        }
    }
}

@Composable
private fun InterpretationView(i: Interpretation, state: IdeaLabState, c: IdeaLabController) {
    Facts(
        listOfNotNull(
            Fact("Variables", i.variables.joinToString().ifEmpty { "none recognised" }),
            Fact("Direction", i.direction ?: if (i.magnitudeOnly) "magnitude only (no direction)" else "not stated"),
            i.market?.let { Fact("Market", it) },
            i.timeframe?.let { Fact("Timeframe", it) },
            i.horizon?.let { Fact("Horizon", it) },
            Fact("Other instruments", i.otherInstruments.joinToString().ifEmpty { "none" }),
            Fact("Matching stored datasets", i.datasets.joinToString().ifEmpty { "none found" }),
        ) + i.flags,
    )
    if (i.note.isNotBlank()) Muted(i.note)
    if (i.clarifications.isNotEmpty()) {
        Text("Open questions", style = MaterialTheme.typography.titleSmall, color = Infinity.colors.amber)
        i.clarifications.forEach { q ->
            Body(q.question)
            Field("Your answer", state.answers[q.id].orEmpty(), "answer-${q.id}") { c.setAnswer(q.id, it) }
        }
    }
}

@Composable
private fun CandidatePanel(
    ideaId: String,
    cand: Candidate,
    interp: Interpretation?,
    state: IdeaLabState,
    identity: Section<IdentityView>,
    c: IdeaLabController,
) {
    val busy = "${IdeaLabController.ActionFormalize}:${cand.recordId}" in state.busy
    TerminalPanel(title = cand.category.replace('_', ' '), accent = if (cand.testableNow) null else Infinity.colors.amber) {
        Body(cand.statement)
        Muted("Your wording: “${cand.userWording}”")
        Facts(listOf(Fact("Why worth testing", cand.why), Fact("What would falsify it", cand.falsifies), Fact("Test", cand.tests)))
        Lines(cand.alternatives.map { "Alternative: $it" }, "No alternative explanation listed.")
        if (!cand.testableNow) {
            Body("Not testable by the current engines: ${cand.notTestableReason ?: "no engine"}.", Infinity.colors.amber)
            return@TerminalPanel
        }
        cand.clarificationsNeeded.forEach { qid ->
            val q = interp?.clarifications?.firstOrNull { it.id == qid }?.question ?: qid
            Body(q)
            Field("Your answer", state.answers[qid].orEmpty(), "cand-answer-$qid") { c.setAnswer(qid, it) }
        }
        Muted("Datasets to test on")
        val ds = state.datasets.data
        when {
            ds == null && state.datasets.problem != null -> Muted("Datasets could not be loaded: ${state.datasets.problem!!.detail}")
            ds == null -> Muted("Requesting accepted datasets…")
            ds.isEmpty() -> Muted("No accepted dataset is stored.")
            else -> ChoiceChips(ds, { it.label in state.chosenDatasets }, { "${it.instrument} ${it.timeframe} · ${it.rows} rows" }) {
                c.toggleDataset(it.label)
            }
        }
        Errors(state.formalizeErrors, "formalize-errors-${cand.recordId}")
        Button(onClick = { c.formalize(ideaId, cand) }, enabled = !busy && identity.mayWrite(),
            modifier = Modifier.fillMaxWidth().testTag("formalize-${cand.recordId}")) {
            Text(if (busy) "Formalizing…" else "Formalize as hypothesis")
        }
    }
}

@Composable
private fun HypothesisStudioPanel(ideaId: String, h: HypothesisView, state: IdeaLabState, identity: Section<IdentityView>, c: IdeaLabController) {
    val busy = "${IdeaLabController.ActionPropose}:${h.recordId}" in state.busy
    TerminalPanel {
        Body(h.question)
        Facts(h.facts)
        if (h.history.isNotEmpty()) {
            Muted("Transformation history")
            h.history.forEach { Muted("• $it") }
        }
        OutlinedButton(onClick = { c.propose(ideaId, h.recordId) }, enabled = !busy && identity.mayWrite(),
            modifier = Modifier.fillMaxWidth().testTag("propose-${h.recordId}")) {
            Text(if (busy) "Proposing…" else "Propose research (needs your approval to run)")
        }
    }
}

private fun LazyListScope.ideaCouncilItems(d: IdeaDetail, state: IdeaLabState, identity: Section<IdentityView>, c: IdeaLabController, nav: IdeaLabNav) {
    val id = d.idea.id
    item("council-start") {
        val busy = "${IdeaLabController.ActionReview}:$id" in state.busy
        var useProviders by rememberSaveable { mutableStateOf(false) }
        TerminalPanel(title = "Council review") {
            Muted("Twelve adversarial dimensions; every role's position, reasons and governance decisions are recorded. A majority is not proof.")
            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                Switch(checked = useProviders, onCheckedChange = { useProviders = it },
                    modifier = Modifier.testTag("use-providers").semantics { contentDescription = "Consult provider models" })
                Body("Consult provider models (counts against the budget; needs ai:invoke)")
            }
            if (useProviders) {
                val ov = state.providers.data
                val choices = ov?.providers.orEmpty().filter { it.configured }.flatMap { p ->
                    p.models.map { ai.thanos.domain.infinity.ModelChoice(p.id, it.modelId) }
                }
                when {
                    ov == null -> Muted(state.providers.problem?.detail ?: "Requesting providers…")
                    choices.isEmpty() -> Body("No provider is configured on the backend; a review with providers is not possible.", Infinity.colors.amber)
                    else -> ChoiceChips(choices, { it in state.participants }, { "${it.provider}/${it.model}" }) { c.toggleParticipant(it) }
                }
            }
            Button(onClick = { c.startReview(id, useProviders) }, enabled = !busy && identity.mayWrite(),
                modifier = Modifier.fillMaxWidth().testTag("start-review")) {
                Text(if (busy) "Submitting… waiting for the backend" else "Start council review")
            }
        }
    }
    item("sessions-head") { SubTitle("Reviews of this idea") }
    if (d.sessions.isEmpty()) item("sessions-empty") { Muted("No review yet.") }
    items(d.sessions, key = { "sess-$it" }) { sid ->
        TerminalPanel { RowLink(onClick = { nav.onSession(id, sid) }) { Body("Debate room · $sid") } }
    }
}

private fun LazyListScope.historyItems(d: IdeaDetail) {
    item("versions") {
        TerminalPanel(title = "Versions") {
            d.idea.versions.sortedByDescending { it.version }.forEach { v ->
                Body("v${v.version} · ${v.by}" + (if (v.note.isNotBlank()) " · ${v.note}" else ""))
                Muted(if (v.changed.isEmpty()) "first version" else "changed: ${v.changed.joinToString()}")
            }
            if (d.idea.original.isNotEmpty()) {
                SubTitle("Original wording (version 1)")
                Facts(d.idea.original)
            }
        }
    }
    item("decisions") {
        TerminalPanel(title = "Decisions") {
            if (d.idea.decisions.isEmpty()) Muted("No decision recorded.")
            d.idea.decisions.forEach { x ->
                Body("${x.action} · ${x.by}" + (x.from?.let { " · $it → ${x.to}" } ?: ""))
                if (x.reason.isNotBlank()) Muted(x.reason)
                x.workflowRunId?.let { Muted("workflow run $it") }
            }
        }
    }
    item("related") { RelatedPanel("Related knowledge", d.related, "No related record in the knowledge graph.") }
    item("similar") { RelatedPanel("Similar ideas", d.similar, "No similar idea.") }
    item("contradictions") { RelatedPanel("Contradictions", d.contradictions, "No recorded contradiction.") }
    item("past") { RelatedPanel("Earlier research on this", d.history, "No earlier research found.") }
}

@Composable
private fun RelatedPanel(title: String, rows: List<RelatedView>, empty: String) {
    TerminalPanel(title = title) {
        if (rows.isEmpty()) Muted(empty)
        rows.forEach { r ->
            Body(r.title)
            Muted("${r.recordId} · ${r.note}")
        }
    }
}

// -------------------------------------------------------------- Debate room

@Composable
fun DebateScreen(ideaId: String, sessionId: String, state: IdeaLabState, identity: Section<IdentityView>, c: IdeaLabController, nav: IdeaLabNav) {
    LaunchedEffect(sessionId) { c.openSession(ideaId, sessionId) }
    val section = state.session.takeIf { state.sessionId == sessionId } ?: Section(loading = true)
    InfinityShell(null, "Debate room", identity, state.message, nav.base, c::dismissMessage) {
        item("debate-note") { Muted("Positions are opinions. A majority is not proof and a debate never raises an evidence level.") }
        sectionItems("session", section, "Requesting the review…", "Review not found", "", { false }, { c.openSession(ideaId, sessionId) }) { s ->
            item("progress") {
                TerminalPanel(title = "Review $sessionId") {
                    Facts(
                        listOfNotNull(
                            Fact("Idea version", s.ideaVersion.toString()),
                            Fact("Roles reported", "${s.done} of ${s.total}"),
                            s.next?.let { Fact("Next role", it) },
                            Fact("Provider models", if (s.useProviders) s.participants.joinToString().ifEmpty { "none" } else "not consulted"),
                            s.runStatus?.let { Fact("Workflow run", "${s.runId ?: "?"} · $it") },
                        ),
                    )
                    if (!s.finished) Muted("The review runs in the workflow worker; this page refreshes while it is open.")
                    s.runId?.let { rid ->
                        OutlinedButton(onClick = { nav.base.onOpen(Target.Run(rid)) }, modifier = Modifier.fillMaxWidth()) {
                            Text("Open the run (pause, resume or cancel)")
                        }
                    }
                }
            }
            if (s.synthesis.isNotEmpty()) item("synthesis") { TerminalPanel(title = "Synthesis") { Facts(s.synthesis) } }
            items(s.contributions, key = { "contrib-${it.roleId}" }) { ContributionPanel(it) }
            items(s.debate, key = { "round-${it.round}-${it.kind}" }) { r ->
                TerminalPanel(title = "Round ${r.round} · ${r.kind.replace('_', ' ')}") {
                    r.entries.forEach { Body("• $it") }
                    r.notes.forEach { Muted(it) }
                }
            }
        }
    }
}

@Composable
private fun ContributionPanel(x: ContributionView) {
    val tone = IdeaVocabulary.positionTone(x.position)
    TerminalPanel(title = x.roleId.replace('_', ' '), accent = if (tone == Tone.Failure) Infinity.colors.red else null) {
        Row(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalAlignment = Alignment.CenterVertically) {
            BadgeChip(Badge(x.position.replace('_', ' '), tone))
            Muted("${x.agentId} · v${x.version}")
        }
        Lines(x.reasons, "No reason given.")
        if (x.concerns.isNotEmpty()) {
            Text("Concerns", style = MaterialTheme.typography.titleSmall, color = Infinity.colors.amber)
            x.concerns.forEach { Body("• $it") }
        }
        x.model?.let { m ->
            Facts(
                listOfNotNull(
                    Fact("Model use", m.status),
                    m.mode?.let { Fact("Mode", it) },
                    m.reason?.let { Fact("Reason", it) },
                    Fact("Consulted", m.consulted.joinToString().ifEmpty { "none" }),
                    Fact("Not consulted", m.notConsulted.joinToString().ifEmpty { "none" }),
                    Fact("Provider calls", "${x.providerCalls} (retries ${x.retries})"),
                ),
            )
            m.responses.forEach { Muted("› $it") }
        }
        x.failedCalls.forEach { Body("✕ $it", Infinity.colors.red) }
        if (x.governance.isNotEmpty()) {
            Muted("Governance decisions")
            x.governance.forEach { Muted("• $it") }
        }
    }
}

// ------------------------------------------------------- Research proposal

@Composable
fun ProposalScreen(proposalId: String, state: IdeaLabState, identity: Section<IdentityView>, c: IdeaLabController, nav: IdeaLabNav) {
    LaunchedEffect(proposalId) { c.openProposal(proposalId) }
    val section = state.proposal.takeIf { state.proposalId == proposalId } ?: Section(loading = true)
    InfinityShell(null, "Research proposal", identity, state.message, nav.base, c::dismissMessage) {
        sectionItems("proposal", section, "Requesting the proposal…", "Proposal not found", "", { false }, { c.openProposal(proposalId) }) { p ->
            item("proposal-body") { ProposalBody(p, state, identity, c, nav) }
        }
    }
}

@Composable
private fun ProposalBody(p: ProposalView, state: IdeaLabState, identity: Section<IdentityView>, c: IdeaLabController, nav: IdeaLabNav) {
    val busy = "${IdeaLabController.ActionProposal}:${p.recordId}" in state.busy
    var reason by rememberSaveable(p.recordId) { mutableStateOf("") }
    var confirm by rememberSaveable { mutableStateOf<Boolean?>(null) }
    TerminalPanel(title = p.question) {
        Row(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalAlignment = Alignment.CenterVertically) {
            StatusBadge(p.status)
            p.ideaTitle?.let { t -> p.ideaId?.let { iid -> OutlinedButton(onClick = { nav.onIdea(iid) }) { Text("Idea: $t") } } }
        }
        Body(p.rationale)
        Facts(p.facts + Fact("Provider cost", p.providerCost))
        p.lists.forEach { (title, lines) ->
            SubTitle(title)
            Lines(lines, "none")
        }
        p.hash?.let { Muted("Content hash $it: approval applies to exactly this content.") }
    }
    if (p.status == "awaiting_approval") {
        TerminalPanel(title = "Your decision", accent = Infinity.colors.amber) {
            Body("Approving starts one discovery cycle on the listed datasets before their registered holdouts. " +
                "Its results are candidates until M9 verifies them.")
            Field("Reason (kept in the history)", reason, "proposal-reason") { reason = it.take(500) }
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                Button(onClick = { confirm = true }, enabled = !busy && p.hash != null && identity.mayWrite(),
                    modifier = Modifier.weight(1f).testTag("approve-proposal")) { Text(if (busy) "Sending…" else "Approve") }
                OutlinedButton(onClick = { confirm = false }, enabled = !busy && p.hash != null && identity.mayWrite(),
                    modifier = Modifier.weight(1f).testTag("reject-proposal")) { Text("Reject") }
            }
        }
    } else {
        TerminalPanel(title = "Execution") {
            Facts(
                listOfNotNull(
                    p.workflowRunId?.let { Fact("Workflow run", it) },
                    p.runStatus?.let { Fact("Run status", it) },
                    p.cycleReportId?.let { Fact("Cycle report", it) },
                ).ifEmpty { listOf(Fact("Execution", "nothing was started")) },
            )
            p.workflowRunId?.let { rid ->
                OutlinedButton(onClick = { nav.base.onOpen(Target.Run(rid)) }, modifier = Modifier.fillMaxWidth()) {
                    Text("Open the run (pause, resume or cancel)")
                }
            }
            p.cycleReportId?.let { cid ->
                OutlinedButton(onClick = { nav.base.onOpen(Target.Cycle(cid)) }, modifier = Modifier.fillMaxWidth()) { Text("Open the cycle report") }
            }
        }
    }
    confirm?.let { approve ->
        ConfirmDialog(
            title = if (approve) "Approve and start research?" else "Reject this proposal?",
            text = if (approve) "One discovery cycle starts now as a workflow run. You can pause or cancel it from Activity. " +
                "Nothing it finds is evidence until M9 verification." else "Nothing will run. The proposal stays stored with your reason.",
            confirm = if (approve) "Approve and start" else "Reject proposal",
            onConfirm = { c.decideProposal(p, approve, reason) },
            onDismiss = { confirm = null },
        )
    }
}

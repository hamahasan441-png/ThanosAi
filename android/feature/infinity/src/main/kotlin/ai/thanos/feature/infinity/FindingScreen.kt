package ai.thanos.feature.infinity

import ai.thanos.core.design.infinity.Infinity
import ai.thanos.core.design.infinity.TerminalPanel
import ai.thanos.domain.infinity.ExecutionView
import ai.thanos.domain.infinity.FindingDetail
import ai.thanos.domain.infinity.InfinityController
import ai.thanos.domain.infinity.InfinityState
import ai.thanos.domain.infinity.InfinityVocabulary
import ai.thanos.domain.infinity.Target
import ai.thanos.domain.infinity.VerifyForm
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material3.Button
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.semantics.LiveRegionMode
import androidx.compose.ui.semantics.liveRegion
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp

/** The finding detail: the 16 sections the mapper builds from the record, its links and its verification reports. */
@Composable
fun FindingScreen(recordId: String, state: InfinityState, c: InfinityController, nav: InfinityNav) {
    LaunchedEffect(recordId) { c.openFinding(recordId) }
    var confirmVerify by rememberSaveable { mutableStateOf(false) }
    var confirmReproduce by rememberSaveable { mutableStateOf<String?>(null) }
    var showForm by rememberSaveable { mutableStateOf(false) }
    if (confirmVerify) {
        ConfirmDialog(
            "Evaluate on the untouched holdout?",
            "Holdout ${state.verifyForm.holdoutId.trim()} allows a fixed number of distinct configurations. A new configuration " +
                "spends one of them permanently and is logged; an exhausted holdout refuses further evaluations.",
            "Spend and verify",
            onConfirm = { c.startVerification(recordId) },
            onDismiss = { confirmVerify = false },
        )
    }
    confirmReproduce?.let { reportId ->
        ConfirmDialog(
            "Reproduce report $reportId?",
            "The backend re-runs the stored configuration and compares result hashes. It reads no new holdout configuration.",
            "Reproduce",
            onConfirm = { c.reproduce(reportId) },
            onDismiss = { confirmReproduce = null },
        )
    }
    val current = state.finding.takeIf { state.findingId == recordId } ?: ai.thanos.domain.infinity.Section(loading = true)
    InfinityShell(null, "Finding", state, nav, c::dismissMessage) {
        sectionItems("finding", current, "Requesting record $recordId, its links and verification reports…", "Not found",
            "The backend has no record $recordId.", { false }, { c.openFinding(recordId) }) { f ->
            item("head") { FindingHead(f, nav) }
            itemsIndexed(f.sections, key = { i, _ -> "sec-$i" }) { _, s -> DetailSectionView(s, nav.onOpen) }
            item("actions") {
                FindingActions(
                    f, state, c, showForm, { showForm = it },
                    onVerify = {
                        if (state.verifyForm.holdoutId.isNotBlank()) confirmVerify = true else c.startVerification(recordId)
                    },
                    onReproduce = { confirmReproduce = it },
                    onFollow = { nav.onOpen(Target.Verification(it)) },
                )
            }
        }
    }
}

@Composable
private fun FindingHead(f: FindingDetail, nav: InfinityNav) {
    TerminalPanel(accent = if (f.verified) Infinity.colors.emerald else null) {
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalAlignment = Alignment.CenterVertically) {
            BadgeChip(ai.thanos.domain.infinity.Badge(f.kind, ai.thanos.domain.infinity.Tone.Advanced))
            BadgeChip(f.grade)
            f.latestVerification?.let { BadgeChip(it.verdict) }
        }
        Text(f.title, style = MaterialTheme.typography.titleLarge, color = Infinity.colors.text)
        Mono(f.recordId, Infinity.colors.textMuted)
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            TextButton(onClick = { nav.onOpen(Target.Graph(f.recordId)) }) { Text("Explore in graph") }
            f.latestVerification?.let { v -> TextButton(onClick = { nav.onOpen(Target.Verification(v.runId)) }) { Text("Latest verification") } }
        }
    }
}

@Composable
private fun FindingActions(
    f: FindingDetail,
    state: InfinityState,
    c: InfinityController,
    showForm: Boolean,
    onShowForm: (Boolean) -> Unit,
    onVerify: () -> Unit,
    onReproduce: (String) -> Unit,
    onFollow: (String) -> Unit,
) {
    val identity = state.identity.data
    val mayWrite = identity?.canWriteResearch != false
    val verifying = "${InfinityController.ActionVerify}:${f.recordId}" in state.busy
    TerminalPanel(title = "Verify and reproduce") {
        if (!f.canVerify) Muted("This record kind is not a verifiable finding.")
        if (identity != null && !identity.canWriteResearch) Body("Your role has no research:write permission.", Infinity.colors.amber)
        if (f.canVerify) {
            OutlinedButton(onClick = { onShowForm(!showForm) }) { Text(if (showForm) "Hide verification settings" else "Verification settings") }
            if (showForm) VerifyFields(state.verifyForm, c)
            if (state.verifyErrors.isNotEmpty()) {
                Column(Modifier.semantics { liveRegion = LiveRegionMode.Polite }) {
                    state.verifyErrors.forEach { Text(it, color = Infinity.colors.red, style = MaterialTheme.typography.bodySmall) }
                }
            }
            Button(onClick = onVerify, enabled = mayWrite && !verifying, modifier = Modifier.fillMaxWidth().testTag("start-verify")) {
                Text(if (verifying) "Submitting… waiting for the backend" else "Start verification")
            }
            Muted("POST /infinity/verifications. The run is a Phase 10 workflow; stages appear as the worker records them.")
            // Present only after the backend accepted a start for this record in this session.
            state.startedVerifications[f.recordId]?.takeIf { it != f.latestVerification?.runId }?.let { id ->
                TextButton(onClick = { onFollow(id) }) { Text("Follow verification run $id") }
            }
        }
        f.latestVerification?.let { v ->
            val reproducing = "${InfinityController.ActionReproduce}:${v.reportId}" in state.busy
            OutlinedButton(onClick = { onReproduce(v.reportId) }, enabled = mayWrite && !reproducing, modifier = Modifier.fillMaxWidth()) {
                Text(if (reproducing) "Reproducing… waiting for the backend" else "Reproduce report ${v.reportId}")
            }
        }
    }
    if (f.kind == "equation") InventPanel(f, state, c, mayWrite)
}

/** M15: strategy invention from this finding. The M9 gate is the backend's; a refusal comes back with its reasons. */
@Composable
private fun InventPanel(f: FindingDetail, state: InfinityState, c: InfinityController, mayWrite: Boolean) {
    val inventing = "${InfinityController.ActionInvent}:${f.recordId}" in state.busy
    TerminalPanel(title = "Strategy DNA (M15)") {
        Muted("Invention needs an M9 verdict of robust_under_stress on a next_ret equation. The backend checks this and " +
            "refuses with its reasons otherwise; the refusal is recorded.")
        Muted("Candidates climb the Phase 08 ladder and stop at adversarial_survived. Nothing is promoted, registered " +
            "for Phase 13, evaluated on a holdout or traded from here.")
        Button(onClick = { c.invent(f.recordId) }, enabled = mayWrite && !inventing,
            modifier = Modifier.fillMaxWidth().testTag("start-invent")) {
            Text(if (inventing) "Submitting… waiting for the backend" else "Invent strategies")
        }
    }
}

@Composable
private fun VerifyFields(form: VerifyForm, c: InfinityController) {
    @Composable
    fun field(label: String, value: String, number: Boolean, set: (VerifyForm, String) -> VerifyForm) = OutlinedTextField(
        value = value,
        onValueChange = { v -> c.editVerifyForm { set(it, v.take(200)) } },
        label = { Text(label) },
        singleLine = true,
        keyboardOptions = KeyboardOptions(keyboardType = if (number) KeyboardType.Decimal else KeyboardType.Text),
        modifier = Modifier.fillMaxWidth(),
    )
    Muted("Defaults are the backend's VerifyConfigIn defaults. Blank optional fields are left to the backend.")
    field("Alpha (0–0.1]", form.alpha, true) { f, v -> f.copy(alpha = v) }
    field("Permutations (49–499)", form.permutations, true) { f, v -> f.copy(permutations = v) }
    field("Purged CV folds (3–10)", form.cvFolds, true) { f, v -> f.copy(cvFolds = v) }
    field("CV permutations (49–199)", form.cvPermutations, true) { f, v -> f.copy(cvPermutations = v) }
    field("Window (5–100)", form.window, true) { f, v -> f.copy(window = v) }
    field("Seed", form.seed, true) { f, v -> f.copy(seed = v) }
    field("Max rows (optional, 2000–200000)", form.maxRows, true) { f, v -> f.copy(maxRows = v) }
    field("Dataset override (optional, dataset_id@version)", form.dataset, false) { f, v -> f.copy(dataset = v) }
    field("Holdout id (optional; spends a configuration)", form.holdoutId, false) { f, v -> f.copy(holdoutId = v) }
}

/** The verification run page: backend stage names and statuses, run controls and the report sections. */
@Composable
fun VerificationScreen(runId: String, state: InfinityState, c: InfinityController, nav: InfinityNav) {
    LaunchedEffect(runId) { c.openVerification(runId) }
    var confirmCancel by rememberSaveable { mutableStateOf(false) }
    val current = state.verification.takeIf { state.verificationRunId == runId } ?: ai.thanos.domain.infinity.Section(loading = true)
    current.data?.execution?.let { ex ->
        if (confirmCancel) ConfirmDialog(
            "Cancel verification run?",
            "The backend stops run ${ex.runId} at its next step. Stages already recorded stay recorded.",
            "Cancel run",
            onConfirm = { c.control(ex.runId, "cancel") },
            onDismiss = { confirmCancel = false },
        )
    }
    InfinityShell(null, "Verification", state, nav, c::dismissMessage) {
        sectionItems("verification", current, "Requesting verification $runId…", "Not found",
            "The backend has no verification run $runId.", { false }, { c.openVerification(runId) }) { v ->
            item("head") {
                TerminalPanel(title = "Run $runId", accent = v.verdict?.let { toneColor(it.tone) }) {
                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalAlignment = Alignment.CenterVertically) {
                        v.verdict?.let { BadgeChip(it) } ?: BadgeChip(ai.thanos.domain.infinity.Badge("no verdict yet", ai.thanos.domain.infinity.Tone.Uncertain), pulsing = !v.done)
                        v.execution?.let { HealthChip(it.state) }
                    }
                    v.verdictMeaning?.let { Body(it) }
                    StageStrip(v.stages)
                    v.stages.forEach { s ->
                        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                            Mono(s.name, Infinity.colors.text)
                            Text(s.status.name.lowercase(), style = MaterialTheme.typography.bodySmall,
                                color = toneColor(InfinityVocabulary.stageTone(s.status)))
                        }
                    }
                    if (!v.done) Muted("The worker has not finished. This page refreshes while the run is active; no progress percentage is estimated.")
                    if (v.reasons.isNotEmpty()) {
                        Text("Why", style = MaterialTheme.typography.titleSmall, color = Infinity.colors.text)
                        v.reasons.forEach { Body("• $it") }
                    }
                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        v.recordId?.let { id -> TextButton(onClick = { nav.onOpen(Target.Finding(id)) }) { Text("Open finding") } }
                        OutlinedButton(onClick = { c.openVerification(runId) }, enabled = !current.loading) { Text("Refresh") }
                    }
                }
            }
            v.execution?.let { ex -> item("controls") { ExecutionControls(ex, state, c) { confirmCancel = true } } }
            itemsIndexed(v.sections, key = { i, _ -> "vs-$i" }) { _, s -> DetailSectionView(s, nav.onOpen) }
        }
    }
}

@Composable
private fun ExecutionControls(ex: ExecutionView, state: InfinityState, c: InfinityController, onCancel: () -> Unit) {
    val busy = "${InfinityController.ActionControl}:${ex.runId}" in state.busy
    val mayControl = state.identity.data?.canControlWorkflows != false
    TerminalPanel(title = "Workflow run") {
        Facts(listOf(ai.thanos.domain.infinity.Fact("Run", ex.runId), ai.thanos.domain.infinity.Fact("Status (backend)", ex.status)))
        if (!mayControl) Body("Your role has no workflow:write permission.", Infinity.colors.amber)
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            if (ex.canPause) OutlinedButton(onClick = { c.control(ex.runId, "pause") }, enabled = mayControl && !busy) { Text("Pause") }
            if (ex.canResume) OutlinedButton(onClick = { c.control(ex.runId, "resume") }, enabled = mayControl && !busy) { Text("Resume") }
            if (ex.canCancel) OutlinedButton(onClick = onCancel, enabled = mayControl && !busy) { Text("Cancel") }
        }
        if (busy) Muted("Waiting for the backend to confirm…")
    }
}

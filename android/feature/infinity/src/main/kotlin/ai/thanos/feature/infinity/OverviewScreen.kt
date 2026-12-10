package ai.thanos.feature.infinity

import ai.thanos.core.design.infinity.CountBars
import ai.thanos.core.design.infinity.Infinity
import ai.thanos.core.design.infinity.MetricTile
import ai.thanos.core.design.infinity.SectionTitle
import ai.thanos.core.design.infinity.StatusChip
import ai.thanos.core.design.infinity.TerminalPanel
import ai.thanos.domain.infinity.InfinityController
import ai.thanos.domain.infinity.InfinityState
import ai.thanos.domain.infinity.InfinityVocabulary
import ai.thanos.domain.infinity.RunRow
import ai.thanos.domain.infinity.Target
import ai.thanos.domain.infinity.Tone
import ai.thanos.domain.infinity.formatUtc
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.unit.dp

@OptIn(ExperimentalLayoutApi::class)
@Composable
fun OverviewScreen(state: InfinityState, c: InfinityController, nav: InfinityNav) {
    LaunchedEffect(Unit) { c.loadOverview() }
    InfinityShell(InfinitySection.Overview, "Command overview", state, nav, c::dismissMessage) {
        item("refresh") {
            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                OutlinedButton(onClick = c::loadOverview, enabled = !state.overview.loading, modifier = Modifier.testTag("refresh")) { Text("Refresh") }
                LoadedAt(state.overview.loadedAt)
            }
        }
        sectionItems("overview", state.overview, "Requesting /infinity/status and the evidence lists…",
            "Nothing to show", "The backend returned no overview.", { false }, c::loadOverview) { o ->
            item("health") {
                TerminalPanel(title = "System health") {
                    o.health.forEach { h ->
                        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                            Text(h.name, modifier = Modifier.weight(0.35f), color = Infinity.colors.text)
                            HealthChip(h.state)
                        }
                        Muted(h.detail)
                    }
                }
            }
            item("counts") {
                SectionTitle("Knowledge")
                FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    o.counts.forEach { MetricTile(it.label, it.value, Infinity.colors.cyan, Modifier.widthIn(min = 150.dp)) }
                    MetricTile(
                        "Open contradictions",
                        o.openContradictions.toString(),
                        if (o.openContradictions > 0) Infinity.colors.amber else Infinity.colors.cyan,
                        Modifier.widthIn(min = 150.dp),
                    )
                }
            }
            item("verdicts") {
                TerminalPanel(title = "Verification verdicts (latest 200 reports)") {
                    CountBars(o.verdicts.map { Triple(it.label, it.count, toneColor(it.tone)) }, "No verification report yet.")
                    OutlinedButton(onClick = { nav.onSection(InfinitySection.Evidence) }) { Text("Open evidence") }
                }
            }
            item("epistemic") {
                TerminalPanel(title = "Records by epistemic status") {
                    CountBars(o.classifications.map { Triple(it.label, it.count, toneColor(it.tone)) }, "The graph is empty.")
                }
            }
            if (o.holdouts.isNotEmpty()) item("holdouts") {
                TerminalPanel(title = "Untouched holdouts") {
                    Facts(o.holdouts)
                    Muted("Holdout observations never reach this device; only registration metadata and the access log.")
                }
            }
            item("recent-title") { SectionTitle("Recent activity") }
            if (o.recent.isEmpty()) item("recent-empty") { Muted("No recent cycle, verification, holdout access or run.") }
            items(o.recent, key = { "recent-${it.type}-${it.at}-${it.title.hashCode()}" }) { a ->
                RowLink(onClick = { a.target?.let(nav.onOpen) }) {
                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalAlignment = Alignment.CenterVertically) {
                        StatusChip(a.type, Infinity.colors.blue)
                        a.state?.let { BadgeChip(it) }
                        Muted(formatUtc(a.at))
                    }
                    Body(a.title)
                    listOfNotNull(a.instrument?.let { "instrument $it" }, a.cycle?.let { "cycle $it" })
                        .takeIf { it.isNotEmpty() }?.let { Muted(it.joinToString(" · ")) }
                }
            }
            item("capabilities") {
                TerminalPanel(title = "Capabilities (M1–M10)") { Facts(o.capabilities) }
            }
            if (o.notes.isNotEmpty()) item("notes") {
                TerminalPanel { o.notes.forEach { Muted(it) } }
            }
        }
    }
}

@Composable
fun ActivityScreen(state: InfinityState, c: InfinityController, nav: InfinityNav) {
    LaunchedEffect(Unit) {
        c.loadRuns()
        c.loadOverview()
    }
    var confirmCancel by rememberSaveable { mutableStateOf<String?>(null) }
    confirmCancel?.let { id ->
        ConfirmDialog(
            "Cancel run $id?",
            "The backend stops the run at its next step. Finished verification stages stay recorded and a resubmission resumes from them.",
            "Cancel run",
            onConfirm = { c.control(id, "cancel") },
            onDismiss = { confirmCancel = null },
        )
    }
    InfinityShell(InfinitySection.Activity, "Workflow center", state, nav, c::dismissMessage) {
        item("runs-head") {
            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                OutlinedButton(onClick = c::loadRuns, enabled = !state.runs.loading) { Text("Refresh") }
                LoadedAt(state.runs.loadedAt)
            }
            Muted("Infinity runs from /workflow-runs (infinity.cycle, infinity.verify, infinity.calibrate). " +
                "The backend reports step counts, not a percentage; no progress bar is drawn.")
        }
        sectionItems("runs", state.runs, "Requesting Infinity workflow runs…", "No Infinity runs",
            "Start a cycle in Discovery or a verification from a finding.", { it.isEmpty() }, c::loadRuns) { runs ->
            items(runs, key = { "run-${it.id}" }) { r ->
                RunPanel(r, state, c, onCancel = { confirmCancel = r.id })
            }
        }
        state.overview.data?.let { o ->
            item("recent-title") { SectionTitle("Recent research events") }
            items(o.recent.filter { it.type != "workflow run" }, key = { "act-${it.type}-${it.at}-${it.title.hashCode()}" }) { a ->
                RowLink(onClick = { a.target?.let(nav.onOpen) }) {
                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        StatusChip(a.type, Infinity.colors.blue)
                        a.state?.let { BadgeChip(it) }
                    }
                    Body(a.title)
                    Muted(formatUtc(a.at))
                }
            }
        }
    }
}

@Composable
private fun RunPanel(r: RunRow, state: InfinityState, c: InfinityController, onCancel: () -> Unit) {
    val busy = "${InfinityController.ActionControl}:${r.id}" in state.busy || state.identity.data?.canControlWorkflows == false
    TerminalPanel(accent = toneColor(InfinityVocabulary.healthTone(r.state))) {
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalAlignment = Alignment.CenterVertically) {
            Mono(r.workflowId)
            HealthChip(r.state)
        }
        Mono(r.id, Infinity.colors.textMuted)
        Facts(
            listOfNotNull(
                ai.thanos.domain.infinity.Fact("Status (backend)", r.status),
                ai.thanos.domain.infinity.Fact("Created", formatUtc(r.createdAt)),
                ai.thanos.domain.infinity.Fact("Started", formatUtc(r.startedAt)),
                ai.thanos.domain.infinity.Fact("Finished", formatUtc(r.finishedAt)),
            ) + r.stepCounts.map { ai.thanos.domain.infinity.Fact("steps ${it.label}", it.value) },
        )
        r.error?.let { Text(it, color = toneColor(Tone.Failure)) }
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            OutlinedButton(onClick = { c.selectRun(if (state.selectedRun == r.id) null else r.id) }) {
                Text(if (state.selectedRun == r.id) "Hide steps" else "Steps")
            }
            if (r.canPause) OutlinedButton(onClick = { c.control(r.id, "pause") }, enabled = !busy) { Text("Pause") }
            if (r.canResume) OutlinedButton(onClick = { c.control(r.id, "resume") }, enabled = !busy) { Text("Resume") }
            if (r.canCancel) OutlinedButton(onClick = onCancel, enabled = !busy) { Text("Cancel") }
        }
        if (state.selectedRun == r.id) {
            val st = state.steps
            when {
                st.loading -> Muted("Loading steps…")
                st.problem != null -> Text("${st.problem!!.title}: ${st.problem!!.detail}", color = toneColor(Tone.Failure))
                st.data.isNullOrEmpty() -> Muted("The backend reported no steps.")
                else -> st.data!!.forEach { Mono(it) }
            }
        }
    }
}

/** Where a recent-activity or link target leads. */
fun Target.describe(): String = when (this) {
    is Target.Finding -> "finding $recordId"
    is Target.Verification -> "verification $runId"
    is Target.Holdout -> "holdout $holdoutId"
    is Target.Run -> "run $runId"
    is Target.Cycle -> "cycle report $recordId"
    is Target.Graph -> "graph around $recordId"
}

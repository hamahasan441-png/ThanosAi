package ai.thanos.feature.infinity

import ai.thanos.core.design.infinity.Infinity
import ai.thanos.core.design.infinity.TerminalPanel
import ai.thanos.domain.infinity.Fact
import ai.thanos.domain.infinity.GateRow
import ai.thanos.domain.infinity.ImprovementDetail
import ai.thanos.domain.infinity.ImprovementRow
import ai.thanos.domain.infinity.InfinityController
import ai.thanos.domain.infinity.InfinityState
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.lazy.LazyListScope
import androidx.compose.material3.Button
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.unit.dp

private const val DiffLimit = 6_000

/** M16: self-improvement proposals. Read, gate and decide; the system never applies a patch. */
internal fun LazyListScope.improvements(state: InfinityState, c: InfinityController, selected: String?, onSelect: (String?) -> Unit) {
    item("im-intro") {
        TerminalPanel(title = "Self-improvement proposals (M16)") {
            Body("A proposal is a recorded change to the Infinity search code, checked against a fixed allowlist and " +
                "tested in the Docker sandbox on its base commit and after the patch.")
            Muted("Security, trading, permissions, settings, CI, migrations, the M9 gates, the holdout registry and " +
                "existing tests are refused by the backend. Without Docker the gate is blocked, which is not a pass.")
            Muted("Approval needs a passed gate and a different person from the proposer. Nothing is applied: a person " +
                "applies the approved patch with git and can undo it with the reverse patch.")
        }
    }
    sectionItems("im", state.improvements, "Requesting proposals…", "No proposals",
        "No self-improvement proposal is stored.", { it.rows.isEmpty() }, c::loadImprovements) { book ->
        if (!book.sourceConfigured) item("im-source") {
            TerminalPanel(accent = Infinity.colors.amber) {
                Body("The source checkout is not configured on the backend; new proposals are refused.", Infinity.colors.amber)
            }
        }
        if (book.sandboxRuntime != "docker") item("im-sandbox") {
            TerminalPanel(accent = Infinity.colors.amber) {
                Body("The sandbox runtime is ${book.sandboxRuntime.ifBlank { "unknown" }}: every gate will be blocked.", Infinity.colors.amber)
            }
        }
        book.rows.forEach { r ->
            item("im-${r.id}") {
                ProposalPanel(r, open = selected == r.id) { onSelect(if (selected == r.id) null else r.id) }
            }
            if (selected == r.id) {
                val d = state.improvement.data?.takeIf { it.row.id == r.id }
                item("im-detail-${r.id}") {
                    when {
                        d != null -> ProposalDetail(d, state, c)
                        state.improvement.problem != null -> TerminalPanel { Body(state.improvement.problem!!.detail, Infinity.colors.amber) }
                        else -> TerminalPanel { Muted("Requesting the proposal…") }
                    }
                }
            }
        }
        if (book.never.isNotEmpty()) item("im-never") { TerminalPanel { Muted("Never done here: ${book.never.joinToString()}.") } }
    }
}

@Composable
private fun ProposalPanel(r: ImprovementRow, open: Boolean, onToggle: () -> Unit) {
    val tone = when (r.state) {
        "refused", "evaluated_failed", "evaluated_error", "rejected" -> Infinity.colors.amber
        "evaluated_blocked", "proposed" -> Infinity.colors.textMuted
        else -> Infinity.colors.text
    }
    TerminalPanel(title = "${r.state.replace('_', ' ')} · ${r.title}", modifier = Modifier.testTag("proposal-${r.id}")) {
        Facts(listOf(
            Fact("Proposal", r.id),
            Fact("Author", "${r.author} (${r.authorKind})"),
            Fact("Base commit", r.baseCommit),
            Fact("Files", r.paths.joinToString().ifBlank { "none admitted" }),
        ))
        r.reasons.forEach { Body("• $it", tone) }
        OutlinedButton(onClick = onToggle, modifier = Modifier.heightIn(min = Infinity.spacing.touch).testTag("open-${r.id}")) {
            Text(if (open) "Hide details" else "Diff, gates and decision")
        }
    }
}

@Composable
private fun ProposalDetail(d: ImprovementDetail, state: InfinityState, c: InfinityController) {
    val id = d.row.id
    val gating = "${InfinityController.ActionGate}:$id" in state.busy
    val deciding = "${InfinityController.ActionDecide}:$id" in state.busy
    var reason by rememberSaveable(id) { mutableStateOf("") }
    var confirm by rememberSaveable(id) { mutableStateOf<String?>(null) }
    TerminalPanel(title = "Proposal $id") {
        if (!d.verified) Body("The record hash does not verify; do not act on it.", Infinity.colors.amber)
        Muted("Motivation: ${d.motivation}")
        if (d.blockingFindings > 0) Body("Static checks: ${d.blockingFindings} blocking finding(s).", Infinity.colors.amber)
        Text(
            d.diff.take(DiffLimit) + if (d.diff.length > DiffLimit) "\n… (truncated; read the full patch from the API)" else "",
            fontFamily = FontFamily.Monospace,
            style = MaterialTheme.typography.bodySmall,
            color = Infinity.colors.text,
            modifier = Modifier.testTag("diff-$id"),
        )
        if (d.gates.isEmpty()) Muted("No sandbox gate has run.")
        d.gates.forEach { GateLine(it) }
        d.decision?.let { dec ->
            Body("Decision: ${dec.decision} by ${dec.actor}: ${dec.reason}")
            dec.version?.let { Muted("Version $it. Not applied by the system: a person applies the patch.") }
        }
        if (d.mayEvaluate) {
            Button(onClick = { c.evaluateImprovement(id) }, enabled = !gating,
                modifier = Modifier.fillMaxWidth().testTag("gate-$id")) {
                Text(if (gating) "Submitting… waiting for the backend" else "Run the sandbox gate")
            }
        }
        if (d.mayReject) {
            OutlinedTextField(
                value = reason, onValueChange = { reason = it.take(2000) },
                label = { Text("Reason (kept with the decision)") },
                modifier = Modifier.fillMaxWidth().testTag("reason-$id"),
            )
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                OutlinedButton(onClick = { confirm = "approve" }, enabled = d.mayApprove && !deciding && reason.isNotBlank(),
                    modifier = Modifier.heightIn(min = Infinity.spacing.touch).testTag("approve-$id")) { Text("Approve") }
                OutlinedButton(onClick = { confirm = "reject" }, enabled = !deciding && reason.isNotBlank(),
                    modifier = Modifier.heightIn(min = Infinity.spacing.touch).testTag("reject-$id")) { Text("Reject") }
            }
            if (!d.mayApprove) Muted("Approval needs a passed sandbox gate on this diff.")
        }
    }
    confirm?.let { a ->
        ConfirmDialog(
            title = if (a == "approve") "Approve this proposal?" else "Reject this proposal?",
            text = if (a == "approve") "This records your approval and a version for the patch. Nothing is applied: a person " +
                "applies it with git. The backend refuses if you proposed it." else "The proposal stays on record as rejected.",
            confirm = if (a == "approve") "Yes, approve" else "Yes, reject",
            onConfirm = { c.decideImprovement(id, a, reason) },
            onDismiss = { confirm = null },
        )
    }
}

@Composable
private fun GateLine(g: GateRow) {
    val color = when (g.status) {
        "passed" -> Infinity.colors.text
        else -> Infinity.colors.amber
    }
    Body("Gate #${g.attempt}: ${g.status}${if (!g.ran) " (the sandbox did not run)" else ""} · ${g.runner}", color)
    g.reasons.take(20).forEach { Muted("• $it") }
}

package ai.thanos.feature.command

import ai.thanos.core.design.infinity.EmptyState
import ai.thanos.core.design.infinity.Infinity
import ai.thanos.core.design.infinity.LoadingLine
import ai.thanos.core.design.infinity.ScreenHeader
import ai.thanos.core.design.infinity.SectionTitle
import ai.thanos.core.design.infinity.TerminalPanel
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp

data class WorkflowItem(val id: String, val label: String, val enabled: Boolean)

data class WorkflowRunItem(
    val id: String,
    val label: String,
    val canPause: Boolean,
    val canResume: Boolean,
    val canCancel: Boolean,
)

data class WorkflowApprovalItem(val id: String, val label: String)

data class WorkflowsUiState(
    val loading: Boolean = true,
    val error: String? = null,
    val system: List<String> = emptyList(),
    val workflows: List<WorkflowItem> = emptyList(),
    val runs: List<WorkflowRunItem> = emptyList(),
    val selectedRun: String? = null,
    val steps: List<String> = emptyList(),
    val approvals: List<WorkflowApprovalItem> = emptyList(),
    val schedules: List<String> = emptyList(),
    val operator: String = "",
    val busy: Boolean = false,
    val message: String = "",
)

/** Callbacks for the workflow screen, grouped so the composable signature stays short. */
data class WorkflowsActions(
    val onRefresh: () -> Unit,
    val onOperator: (String) -> Unit,
    val onExecute: (String) -> Unit,
    val onSelectRun: (String) -> Unit,
    val onRunAction: (String, String) -> Unit,
    val onDecide: (String, Boolean) -> Unit,
)

@Composable
fun WorkflowsScreen(state: WorkflowsUiState, actions: WorkflowsActions, modifier: Modifier = Modifier) {
    val c = Infinity.colors
    Column(
        modifier = modifier
            .fillMaxSize()
            .background(c.background)
            .verticalScroll(rememberScrollState())
            .padding(16.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        ScreenHeader(
            title = "Workflows",
            eyebrow = "THANOS · AUTOMATION",
            detail = "Status comes from /api/v1/workflow-*. The API has no authentication yet: approval " +
                "decisions are accepted only from trusted networks, and the operator name below is " +
                "recorded as unauthenticated. Workflows cannot trade, place orders, or run shell commands.",
        )
        OutlinedButton(
            onClick = actions.onRefresh,
            enabled = !state.busy,
            modifier = Modifier.heightIn(min = Infinity.spacing.touch),
        ) { Text("Refresh") }
        if (state.message.isNotBlank()) {
            Text(text = state.message, style = MaterialTheme.typography.bodyMedium, color = c.text)
        }
        when {
            state.loading -> TerminalPanel {
                LoadingLine("Requesting workflow status. Nothing is listed until the response arrives.")
            }
            state.error != null -> TerminalPanel(accent = c.red) {
                Text(text = state.error, color = c.red, style = MaterialTheme.typography.bodyMedium)
            }
            else -> Sections(state, actions)
        }
    }
}

@Composable
private fun Sections(state: WorkflowsUiState, actions: WorkflowsActions) {
    val c = Infinity.colors
    val canAct = state.operator.isNotBlank() && !state.busy
    TerminalPanel(title = "Operator") {
        OutlinedTextField(
            value = state.operator,
            onValueChange = actions.onOperator,
            modifier = Modifier.fillMaxWidth(),
            label = { Text("Operator name (required for controls)") },
            singleLine = true,
        )
    }
    TerminalPanel(title = "System") {
        if (state.system.isEmpty()) Text("No system status was returned.", style = MaterialTheme.typography.bodyMedium, color = c.textMuted)
        state.system.forEach { Line(it) }
    }
    SectionTitle("Pending approvals")
    if (state.approvals.isEmpty()) Line("No pending approvals.")
    state.approvals.forEach { item ->
        TerminalPanel(accent = c.amber) {
            Line(item.label)
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                Button(onClick = { actions.onDecide(item.id, true) }, enabled = canAct) { Text("Approve") }
                OutlinedButton(onClick = { actions.onDecide(item.id, false) }, enabled = canAct) { Text("Reject") }
            }
        }
    }

    SectionTitle("Definitions")
    if (state.workflows.isEmpty()) Line("No workflows are defined.")
    state.workflows.forEach { item ->
        TerminalPanel {
            Line(item.label)
            OutlinedButton(onClick = { actions.onExecute(item.id) }, enabled = item.enabled && !state.busy) {
                Text("Run")
            }
        }
    }

    SectionTitle("Runs")
    if (state.runs.isEmpty()) Line("No runs.")
    state.runs.forEach { run ->
        TerminalPanel {
            Line(run.label)
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                OutlinedButton(onClick = { actions.onSelectRun(run.id) }) { Text("Steps") }
                if (run.canPause) {
                    OutlinedButton(onClick = { actions.onRunAction(run.id, "pause") }, enabled = canAct) { Text("Pause") }
                }
                if (run.canResume) {
                    OutlinedButton(onClick = { actions.onRunAction(run.id, "resume") }, enabled = canAct) { Text("Resume") }
                }
                if (run.canCancel) {
                    OutlinedButton(onClick = { actions.onRunAction(run.id, "cancel") }, enabled = canAct) { Text("Cancel") }
                }
            }
            if (state.selectedRun == run.id) {
                HorizontalDivider(color = c.line)
                state.steps.forEach { Line("  $it") }
            }
        }
    }

    SectionTitle("Schedules")
    if (state.schedules.isEmpty()) Line("No schedules.")
    state.schedules.forEach { TerminalPanel { Line(it) } }
}

@Composable
private fun Line(text: String) {
    Text(text = text, style = MaterialTheme.typography.bodyMedium, color = Infinity.colors.text)
}

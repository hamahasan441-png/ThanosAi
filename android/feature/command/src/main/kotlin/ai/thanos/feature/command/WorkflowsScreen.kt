package ai.thanos.feature.command

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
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
    Column(
        modifier = modifier
            .fillMaxSize()
            .verticalScroll(rememberScrollState())
            .padding(24.dp),
        verticalArrangement = Arrangement.spacedBy(10.dp),
    ) {
        Text(text = "Workflows", style = MaterialTheme.typography.headlineMedium)
        Text(
            text = "Status comes from /api/v1/workflow-*. The API has no authentication yet: approval " +
                "decisions are accepted only from trusted networks, and the operator name below is " +
                "recorded as unauthenticated. Workflows cannot trade, place orders, or run shell commands.",
            style = MaterialTheme.typography.bodyMedium,
        )
        OutlinedButton(onClick = actions.onRefresh, enabled = !state.busy) { Text("Refresh") }
        if (state.message.isNotBlank()) {
            Text(text = state.message, style = MaterialTheme.typography.bodyMedium)
        }
        when {
            state.loading -> Text(
                text = "Requesting workflow status. Nothing is listed until the response arrives.",
                style = MaterialTheme.typography.bodyMedium,
            )
            state.error != null -> Text(
                text = state.error,
                color = MaterialTheme.colorScheme.error,
                style = MaterialTheme.typography.bodyMedium,
            )
            else -> Sections(state, actions)
        }
    }
}

@Composable
private fun Sections(state: WorkflowsUiState, actions: WorkflowsActions) {
    Heading("System")
    state.system.forEach { Line(it) }

    OutlinedTextField(
        value = state.operator,
        onValueChange = actions.onOperator,
        modifier = Modifier.fillMaxWidth(),
        label = { Text("Operator name (required for controls)") },
        singleLine = true,
    )
    val canAct = state.operator.isNotBlank() && !state.busy

    Heading("Pending approvals")
    if (state.approvals.isEmpty()) Line("No pending approvals.")
    state.approvals.forEach { item ->
        Line(item.label)
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            Button(onClick = { actions.onDecide(item.id, true) }, enabled = canAct) { Text("Approve") }
            OutlinedButton(onClick = { actions.onDecide(item.id, false) }, enabled = canAct) { Text("Reject") }
        }
    }

    Heading("Definitions")
    if (state.workflows.isEmpty()) Line("No workflows are defined.")
    state.workflows.forEach { item ->
        Line(item.label)
        OutlinedButton(onClick = { actions.onExecute(item.id) }, enabled = item.enabled && !state.busy) {
            Text("Run")
        }
    }

    Heading("Runs")
    if (state.runs.isEmpty()) Line("No runs.")
    state.runs.forEach { run ->
        HorizontalDivider()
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
            state.steps.forEach { Line("  $it") }
        }
    }

    Heading("Schedules")
    if (state.schedules.isEmpty()) Line("No schedules.")
    state.schedules.forEach { Line(it) }
}

@Composable
private fun Heading(text: String) {
    Text(text = text, style = MaterialTheme.typography.titleMedium)
}

@Composable
private fun Line(text: String) {
    Text(text = text, style = MaterialTheme.typography.bodyMedium)
}

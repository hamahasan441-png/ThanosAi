package ai.thanos.feature.command

import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.unit.dp

val engineeringSections = listOf(
    "Projects", "Code", "Debug", "Tasks", "Review", "Test", "Git", "Sandbox",
)

data class PendingApproval(val id: String, val label: String)

data class EngineeringCenterUiState(
    val loading: Boolean = true,
    val offline: Boolean = false,
    val error: String? = null,
    val section: String = "Projects",
    val health: String = "",
    val sandboxBlocked: String? = null,
    val projects: List<String> = emptyList(),
    val selectedProject: String? = null,
    val request: String = "",
    val submitting: Boolean = false,
    val lastAction: String = "",
    val runs: List<String> = emptyList(),
    val approvals: List<PendingApproval> = emptyList(),
    val review: List<String> = emptyList(),
    val evidence: List<String> = emptyList(),
    val diff: String = "",
    val debugInput: String = "",
    val debugResult: List<String> = emptyList(),
    val git: List<String> = emptyList(),
    val workspaces: List<String> = emptyList(),
)

@Composable
fun EngineeringCenterScreen(
    state: EngineeringCenterUiState,
    onSection: (String) -> Unit,
    onRequest: (String) -> Unit,
    onSubmit: () -> Unit,
    onDebugInput: (String) -> Unit,
    onAnalyze: () -> Unit,
    onDecide: (String, Boolean) -> Unit,
    onRefresh: () -> Unit,
    modifier: Modifier = Modifier,
) {
    Column(
        modifier = modifier
            .fillMaxSize()
            .verticalScroll(rememberScrollState())
            .padding(24.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        Text(text = "Software Engineering", style = MaterialTheme.typography.headlineMedium)
        Text(
            text = "Data comes from /api/v1/engineering. Unexecuted tests are shown as not run.",
            style = MaterialTheme.typography.bodyMedium,
        )
        Row(modifier = Modifier.horizontalScroll(rememberScrollState())) {
            engineeringSections.forEach { name ->
                TextButton(onClick = { onSection(name) }) {
                    Text(if (name == state.section) "[$name]" else name)
                }
            }
        }
        when {
            state.loading -> Text("Requesting engineering status.")
            state.offline -> Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                Text(
                    text = "Offline: the backend did not answer. Nothing below is current.",
                    color = MaterialTheme.colorScheme.error,
                )
                OutlinedButton(onClick = onRefresh) { Text("Retry") }
            }
            state.error != null -> Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                Text(text = state.error, color = MaterialTheme.colorScheme.error)
                OutlinedButton(onClick = onRefresh) { Text("Retry") }
            }
            else -> Section(state, onRequest, onSubmit, onDebugInput, onAnalyze)
        }
        if (state.approvals.isNotEmpty() && !state.loading) {
            Text("Waiting for approval", style = MaterialTheme.typography.titleMedium)
            state.approvals.forEach { approval ->
                Text(approval.label, style = MaterialTheme.typography.bodyMedium)
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    Button(onClick = { onDecide(approval.id, true) }) { Text("Approve") }
                    OutlinedButton(onClick = { onDecide(approval.id, false) }) { Text("Reject") }
                }
            }
            Text(
                text = "Approvals are not authenticated in this build.",
                style = MaterialTheme.typography.bodySmall,
            )
        }
        if (state.lastAction.isNotBlank()) {
            Text(text = state.lastAction, style = MaterialTheme.typography.bodyMedium)
        }
    }
}

@Composable
private fun Lines(lines: List<String>, empty: String, mono: Boolean = false) {
    if (lines.isEmpty()) {
        Text(empty, style = MaterialTheme.typography.bodyMedium)
    }
    lines.forEach { line ->
        Text(
            text = line,
            style = MaterialTheme.typography.bodyMedium,
            fontFamily = if (mono) FontFamily.Monospace else null,
        )
    }
}

@Composable
private fun Section(
    state: EngineeringCenterUiState,
    onRequest: (String) -> Unit,
    onSubmit: () -> Unit,
    onDebugInput: (String) -> Unit,
    onAnalyze: () -> Unit,
) {
    when (state.section) {
        "Projects" -> {
            Text(state.health, style = MaterialTheme.typography.bodyMedium)
            Lines(state.projects, "No project is registered. Register one through the API.")
        }
        "Code" -> {
            Text(
                text = "Project: ${state.selectedProject ?: "none registered"}",
                style = MaterialTheme.typography.titleMedium,
            )
            OutlinedTextField(
                value = state.request,
                onValueChange = onRequest,
                modifier = Modifier.fillMaxWidth(),
                label = { Text("Engineering request") },
            )
            Button(
                onClick = onSubmit,
                enabled = state.selectedProject != null && state.request.isNotBlank() &&
                    !state.submitting,
            ) {
                Text(if (state.submitting) "Starting" else "Start run")
            }
            Text(
                text = "Runs work in a private clone. The source changes only after an approved apply.",
                style = MaterialTheme.typography.bodySmall,
            )
        }
        "Debug" -> {
            OutlinedTextField(
                value = state.debugInput,
                onValueChange = onDebugInput,
                modifier = Modifier.fillMaxWidth(),
                label = { Text("Paste an error or test output") },
                minLines = 4,
            )
            Button(onClick = onAnalyze, enabled = state.debugInput.isNotBlank()) {
                Text("Analyze")
            }
            Lines(state.debugResult, "No analysis yet.")
        }
        "Tasks" -> Lines(state.runs, "No engineering runs.")
        "Review" -> {
            Lines(state.review, "No review for the latest run.")
            if (state.diff.isNotBlank()) {
                Text("Diff", style = MaterialTheme.typography.titleMedium)
                Text(state.diff.take(6000), fontFamily = FontFamily.Monospace)
            }
        }
        "Test" -> Lines(state.evidence, "No test evidence for the latest run.")
        "Git" -> Lines(state.git, "No git data.", mono = true)
        "Sandbox" -> {
            state.sandboxBlocked?.let {
                Text(
                    text = "Blocked: $it. Tests are recorded as not run.",
                    color = MaterialTheme.colorScheme.error,
                )
            }
            Lines(state.workspaces, "No workspace.")
        }
    }
}

package ai.thanos.feature.command

import ai.thanos.core.design.infinity.AiCoreBadge
import ai.thanos.core.design.infinity.AiCoreState
import ai.thanos.core.design.infinity.Infinity
import ai.thanos.core.design.infinity.LoadingLine
import ai.thanos.core.design.infinity.ScreenHeader
import ai.thanos.core.design.infinity.TerminalPanel
import androidx.compose.foundation.background
import androidx.compose.foundation.horizontalScroll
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
    val c = Infinity.colors
    val core = when {
        state.offline -> AiCoreState.Offline
        state.submitting -> AiCoreState.Processing
        else -> AiCoreState.Idle
    }
    Column(
        modifier = modifier
            .fillMaxSize()
            .background(c.background)
            .verticalScroll(rememberScrollState())
            .padding(16.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        ScreenHeader(
            title = "Software Engineering",
            eyebrow = "THANOS · ENGINEERING WORKSPACE",
            detail = "Data comes from /api/v1/engineering. Unexecuted tests are shown as not run.",
            trailing = { AiCoreBadge(core) },
        )
        Row(modifier = Modifier.horizontalScroll(rememberScrollState())) {
            engineeringSections.forEach { name ->
                TextButton(onClick = { onSection(name) }, modifier = Modifier.heightIn(min = Infinity.spacing.touch)) {
                    Text(if (name == state.section) "[$name]" else name, color = if (name == state.section) c.cyan else c.textMuted)
                }
            }
        }
        when {
            state.loading -> TerminalPanel { LoadingLine("Requesting engineering status.") }
            state.offline -> TerminalPanel(accent = c.red) {
                Text(
                    text = "Offline: the backend did not answer. Nothing below is current.",
                    color = c.red,
                )
                OutlinedButton(onClick = onRefresh, modifier = Modifier.heightIn(min = Infinity.spacing.touch)) { Text("Retry") }
            }
            state.error != null -> TerminalPanel(accent = c.red) {
                Text(text = state.error, color = c.red)
                OutlinedButton(onClick = onRefresh, modifier = Modifier.heightIn(min = Infinity.spacing.touch)) { Text("Retry") }
            }
            else -> Section(state, onRequest, onSubmit, onDebugInput, onAnalyze)
        }
        if (state.approvals.isNotEmpty() && !state.loading) {
            TerminalPanel(title = "Waiting for approval", accent = c.amber) {
                state.approvals.forEach { approval ->
                    Text(approval.label, style = MaterialTheme.typography.bodyMedium, color = c.text)
                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        Button(onClick = { onDecide(approval.id, true) }) { Text("Approve") }
                        OutlinedButton(onClick = { onDecide(approval.id, false) }) { Text("Reject") }
                    }
                }
                Text(
                    text = "Approvals are not authenticated in this build.",
                    style = MaterialTheme.typography.bodySmall,
                    color = c.textMuted,
                )
            }
        }
        if (state.lastAction.isNotBlank()) {
            Text(text = state.lastAction, style = MaterialTheme.typography.bodyMedium, color = c.text)
        }
    }
}

@Composable
private fun Lines(lines: List<String>, empty: String, mono: Boolean = false) {
    val c = Infinity.colors
    TerminalPanel {
        if (lines.isEmpty()) {
            Text(empty, style = MaterialTheme.typography.bodyMedium, color = c.textMuted)
        }
        lines.forEach { line ->
            Text(
                text = line,
                style = MaterialTheme.typography.bodyMedium,
                color = c.text,
                fontFamily = if (mono) FontFamily.Monospace else null,
            )
        }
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
    val c = Infinity.colors
    when (state.section) {
        "Projects" -> {
            TerminalPanel(title = "Projects") {
                Text(state.health, style = MaterialTheme.typography.bodyMedium, color = c.text)
            }
            Lines(state.projects, "No project is registered. Register one through the API.")
        }
        "Code" -> TerminalPanel(title = "Engineering request") {
            Text(
                text = "Project: ${state.selectedProject ?: "none registered"}",
                style = MaterialTheme.typography.titleMedium,
                color = c.text,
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
                color = c.textMuted,
            )
        }
        "Debug" -> {
            TerminalPanel(title = "Debug input") {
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
            }
            Lines(state.debugResult, "No analysis yet.")
        }
        "Tasks" -> Lines(state.runs, "No engineering runs.")
        "Review" -> {
            Lines(state.review, "No review for the latest run.")
            if (state.diff.isNotBlank()) {
                TerminalPanel(title = "Diff") {
                    Text(state.diff.take(6000), fontFamily = FontFamily.Monospace, color = c.text)
                }
            }
        }
        "Test" -> Lines(state.evidence, "No test evidence for the latest run.")
        "Git" -> Lines(state.git, "No git data.", mono = true)
        "Sandbox" -> {
            state.sandboxBlocked?.let {
                TerminalPanel(accent = c.red) {
                    Text(
                        text = "Blocked: $it. Tests are recorded as not run.",
                        color = c.red,
                    )
                }
            }
            Lines(state.workspaces, "No workspace.")
        }
    }
}

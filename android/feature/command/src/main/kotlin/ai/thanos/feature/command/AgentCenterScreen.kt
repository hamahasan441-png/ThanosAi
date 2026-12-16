package ai.thanos.feature.command

import ai.thanos.core.design.infinity.AiCoreBadge
import ai.thanos.core.design.infinity.AiCoreState
import ai.thanos.core.design.infinity.Infinity
import ai.thanos.core.design.infinity.ScreenHeader
import ai.thanos.core.design.infinity.TerminalPanel
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.unit.dp

data class AgentCenterUiState(
    val loading: Boolean = true,
    val error: String? = null,
    val agents: List<String> = emptyList(),
    val langgraph: String = "",
    val runs: String = "",
    val approvals: String = "",
    val health: String = "",
    val lastRun: String = "",
    val objective: String = "",
    val submitting: Boolean = false,
)

@Composable
fun AgentCenterScreen(
    state: AgentCenterUiState,
    onObjective: (String) -> Unit,
    onSubmit: () -> Unit,
    modifier: Modifier = Modifier,
) {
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
            title = "Agent Center",
            eyebrow = "THANOS · AGENTS",
            detail = "Definitions come from GET /api/v1/agents. A failed request is shown as a failure.",
            trailing = { AiCoreBadge(if (state.submitting) AiCoreState.Processing else AiCoreState.Idle) },
        )
        TerminalPanel(title = "Catalog") {
            when {
                state.loading -> Text(
                    "Requesting the agent catalog. No agents are listed until the response arrives.",
                    style = MaterialTheme.typography.bodyMedium,
                    color = c.textMuted,
                )
                state.error != null -> Text(
                    text = state.error,
                    color = c.red,
                    style = MaterialTheme.typography.bodyMedium,
                    modifier = Modifier.testTag("agents-error"),
                )
                else -> {
                    Text("LangGraph: ${state.langgraph}", style = MaterialTheme.typography.titleMedium, color = c.text)
                    Text(state.health, style = MaterialTheme.typography.bodyMedium, color = c.textMuted)
                    state.agents.forEach { line -> Text(line, style = MaterialTheme.typography.bodyMedium, color = c.text) }
                    Text(state.runs, style = MaterialTheme.typography.bodyMedium, color = c.text)
                    Text(state.approvals, style = MaterialTheme.typography.bodyMedium, color = c.text)
                }
            }
        }
        TerminalPanel(title = "New run") {
            OutlinedTextField(
                value = state.objective,
                onValueChange = onObjective,
                modifier = Modifier.fillMaxWidth(),
                label = { Text("Objective") },
            )
            Button(
                onClick = onSubmit,
                enabled = state.objective.isNotBlank() && !state.submitting,
                modifier = Modifier.fillMaxWidth(),
            ) {
                Text(if (state.submitting) "Submitting" else "Submit run")
            }
            if (state.lastRun.isNotBlank()) {
                Text(state.lastRun, style = MaterialTheme.typography.bodyMedium, color = c.text)
            }
        }
    }
}

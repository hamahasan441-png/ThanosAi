package ai.thanos.feature.command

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
    Column(
        modifier = modifier
            .fillMaxSize()
            .verticalScroll(rememberScrollState())
            .padding(24.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        Text(text = "Agent Center", style = MaterialTheme.typography.headlineMedium)
        Text(
            text = "Definitions come from GET /api/v1/agents. A failed request is shown as a failure.",
            style = MaterialTheme.typography.bodyLarge,
        )
        when {
            state.loading -> Text(
                text = "Requesting the agent catalog. No agents are listed until the response arrives.",
                style = MaterialTheme.typography.bodyMedium,
            )
            state.error != null -> Text(
                text = state.error,
                color = MaterialTheme.colorScheme.error,
                style = MaterialTheme.typography.bodyMedium,
            )
            else -> {
                Text(text = "LangGraph: ${state.langgraph}", style = MaterialTheme.typography.titleMedium)
                Text(text = state.health, style = MaterialTheme.typography.bodyMedium)
                state.agents.forEach { line ->
                    Text(text = line, style = MaterialTheme.typography.bodyMedium)
                }
                Text(text = state.runs, style = MaterialTheme.typography.bodyMedium)
                Text(text = state.approvals, style = MaterialTheme.typography.bodyMedium)
            }
        }
        OutlinedTextField(
            value = state.objective,
            onValueChange = onObjective,
            modifier = Modifier.fillMaxWidth(),
            label = { Text("Objective") },
        )
        Button(onClick = onSubmit, enabled = state.objective.isNotBlank() && !state.submitting) {
            Text(if (state.submitting) "Submitting" else "Submit run")
        }
        if (state.lastRun.isNotBlank()) {
            Text(text = state.lastRun, style = MaterialTheme.typography.bodyMedium)
        }
    }
}

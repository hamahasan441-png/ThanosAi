package ai.thanos.feature.command

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp

data class MemoryCenterUiState(
    val loading: Boolean = true,
    val error: String? = null,
    val health: String = "",
    val memories: List<String> = emptyList(),
)

@Composable
fun MemoryCenterScreen(state: MemoryCenterUiState, modifier: Modifier = Modifier) {
    Column(
        modifier = modifier
            .fillMaxSize()
            .verticalScroll(rememberScrollState())
            .padding(24.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        Text(text = "Memory Center", style = MaterialTheme.typography.headlineMedium)
        Text(
            text = "Rows come from GET /api/v1/memory. Empty means the store returned none.",
            style = MaterialTheme.typography.bodyLarge,
        )
        when {
            state.loading -> Text(
                text = "Requesting memory health. No memories are listed yet.",
                style = MaterialTheme.typography.bodyMedium,
            )
            state.error != null -> Text(
                text = state.error,
                color = MaterialTheme.colorScheme.error,
                style = MaterialTheme.typography.bodyMedium,
            )
            else -> {
                Text(text = state.health, style = MaterialTheme.typography.bodyMedium)
                if (state.memories.isEmpty()) {
                    Text(
                        text = "No memories for this owner.",
                        style = MaterialTheme.typography.bodyMedium,
                    )
                }
                state.memories.forEach { line ->
                    Text(text = line, style = MaterialTheme.typography.bodyMedium)
                }
            }
        }
    }
}

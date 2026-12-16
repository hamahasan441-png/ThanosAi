package ai.thanos.feature.command

import ai.thanos.core.design.infinity.EmptyState
import ai.thanos.core.design.infinity.Infinity
import ai.thanos.core.design.infinity.LoadingLine
import ai.thanos.core.design.infinity.ScreenHeader
import ai.thanos.core.design.infinity.TerminalPanel
import androidx.compose.foundation.background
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
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.unit.dp

data class MemoryCenterUiState(
    val loading: Boolean = true,
    val error: String? = null,
    val health: String = "",
    val memories: List<String> = emptyList(),
)

@Composable
fun MemoryCenterScreen(state: MemoryCenterUiState, modifier: Modifier = Modifier) {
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
            title = "Memory Center",
            eyebrow = "THANOS · MEMORY",
            detail = "Rows come from GET /api/v1/memory. Empty means the store returned none.",
        )
        when {
            state.loading -> TerminalPanel { LoadingLine("Requesting memory health. No memories are listed yet.") }
            state.error != null -> TerminalPanel(accent = c.red) {
                Text(state.error, color = c.red, style = MaterialTheme.typography.bodyMedium, modifier = Modifier.testTag("memory-error"))
            }
            else -> {
                TerminalPanel(title = "Store") {
                    Text(state.health, style = MaterialTheme.typography.bodyMedium, color = c.text)
                }
                if (state.memories.isEmpty()) {
                    EmptyState("No memories for this owner.", "The store answered with an empty list.")
                } else {
                    TerminalPanel(title = "Memories") {
                        state.memories.forEach { line ->
                            Text(line, style = MaterialTheme.typography.bodyMedium, color = c.text)
                        }
                    }
                }
            }
        }
    }
}

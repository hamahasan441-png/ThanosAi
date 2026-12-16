package ai.thanos.feature.command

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
import androidx.compose.ui.unit.dp

data class ResearchCenterUiState(
    val loading: Boolean = true,
    val error: String? = null,
    val health: String = "",
)

@Composable
fun ResearchCenterScreen(state: ResearchCenterUiState, modifier: Modifier = Modifier) {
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
            title = "Research",
            eyebrow = "THANOS · WEB INTELLIGENCE",
            detail = "No sample sources are shown. A missing provider means no search hits.",
        )
        when {
            state.loading -> TerminalPanel { LoadingLine("Requesting web health.") }
            state.error != null -> TerminalPanel(accent = c.red) {
                Text(state.error, color = c.red, style = MaterialTheme.typography.bodyMedium)
            }
            else -> TerminalPanel(title = "Web health") {
                Text(state.health, style = MaterialTheme.typography.bodyMedium, color = c.text)
            }
        }
    }
}

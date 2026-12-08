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

data class ResearchCenterUiState(
    val loading: Boolean = true,
    val error: String? = null,
    val health: String = "",
)

@Composable
fun ResearchCenterScreen(state: ResearchCenterUiState, modifier: Modifier = Modifier) {
    Column(
        modifier = modifier
            .fillMaxSize()
            .verticalScroll(rememberScrollState())
            .padding(24.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        Text(text = "Research", style = MaterialTheme.typography.headlineMedium)
        Text(
            text = "No sample sources are shown. A missing provider means no search hits.",
            style = MaterialTheme.typography.bodyLarge,
        )
        when {
            state.loading -> Text(
                text = "Requesting web health.",
                style = MaterialTheme.typography.bodyMedium,
            )
            state.error != null -> Text(
                text = state.error,
                color = MaterialTheme.colorScheme.error,
                style = MaterialTheme.typography.bodyMedium,
            )
            else -> Text(text = state.health, style = MaterialTheme.typography.bodyMedium)
        }
    }
}

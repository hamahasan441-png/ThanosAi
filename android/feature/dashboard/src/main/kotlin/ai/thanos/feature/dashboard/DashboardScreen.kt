package ai.thanos.feature.dashboard

import ai.thanos.domain.DashboardUiState
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.Card
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp

@OptIn(ExperimentalLayoutApi::class)
@Composable
fun DashboardScreen(state: DashboardUiState, modifier: Modifier = Modifier, onOpen: (String) -> Unit = {}) {
    Column(
        modifier = modifier
            .fillMaxSize()
            .background(MaterialTheme.colorScheme.background)
            .padding(24.dp),
        verticalArrangement = Arrangement.spacedBy(16.dp),
    ) {
        Text(
            text = state.title,
            style = MaterialTheme.typography.headlineMedium,
            color = MaterialTheme.colorScheme.onBackground,
        )
        Text(
            text = state.phase,
            style = MaterialTheme.typography.titleMedium,
            color = MaterialTheme.colorScheme.onBackground,
        )
        Card {
            Column(
                modifier = Modifier.padding(16.dp),
                verticalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                Text(text = "Backend", style = MaterialTheme.typography.labelLarge)
                Text(text = state.backendStatus, style = MaterialTheme.typography.titleLarge)
                Text(text = state.detail, style = MaterialTheme.typography.bodyMedium)
            }
        }
        Card {
            Column(
                modifier = Modifier.padding(16.dp),
                verticalArrangement = Arrangement.spacedBy(4.dp),
            ) {
                Text(text = "Market research", style = MaterialTheme.typography.labelLarge)
                FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    ResearchLinks.forEach { link ->
                        TextButton(onClick = { onOpen(link) }) { Text(link) }
                    }
                }
            }
        }
    }
}

/** M26: home-screen links; each opens its Quant Lab section, or Infinity's Programmes tab. */
val ResearchLinks = listOf("Data", "Physics", "Liquidity", "Regimes", "Replay", "Programmes")

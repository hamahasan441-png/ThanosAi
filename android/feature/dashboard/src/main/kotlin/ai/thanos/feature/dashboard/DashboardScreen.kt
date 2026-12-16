package ai.thanos.feature.dashboard

import ai.thanos.core.design.infinity.ActionTile
import ai.thanos.core.design.infinity.Infinity
import ai.thanos.core.design.infinity.ScreenHeader
import ai.thanos.core.design.infinity.StatusChip
import ai.thanos.core.design.infinity.TerminalPanel
import ai.thanos.core.design.infinity.ThanosGlyphKind
import ai.thanos.domain.DashboardUiState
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

@Composable
fun DashboardScreen(state: DashboardUiState, modifier: Modifier = Modifier, onOpen: (String) -> Unit = {}) {
    val c = Infinity.colors
    Column(
        modifier = modifier
            .fillMaxSize()
            .background(c.background)
            .verticalScroll(rememberScrollState())
            .padding(16.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        ScreenHeader(title = state.title, eyebrow = "THANOS · DASHBOARD", detail = state.phase)
        TerminalPanel(title = "Backend") {
            StatusChip(state.backendStatus, if (state.backendStatus == "Reachable") c.emerald else c.amber)
            Text(state.detail, style = MaterialTheme.typography.bodyMedium, color = c.text)
        }
        TerminalPanel(title = "Market research") {
            ResearchLinks.forEach { link ->
                ActionTile(
                    title = link,
                    detail = if (link == "Programmes") "Infinity programmes" else "Quant Lab section",
                    icon = if (link == "Programmes") ThanosGlyphKind.Graph else ThanosGlyphKind.Data,
                    onClick = { onOpen(link) },
                    modifier = Modifier.testTag("research-link-$link"),
                )
            }
        }
    }
}

/** M26: home-screen links; each opens its Quant Lab section, or Infinity's Programmes tab. */
val ResearchLinks = listOf("Data", "Physics", "Liquidity", "Regimes", "Replay", "Programmes")

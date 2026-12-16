package ai.thanos.feature.command

import ai.thanos.core.design.infinity.Infinity
import ai.thanos.core.design.infinity.ScreenHeader
import ai.thanos.core.design.infinity.StatusChip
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

data class PendingSection(
    val title: String,
    val purpose: String,
    val status: String,
    val missing: String,
)

private val sections = mapOf(
    "chat" to PendingSection(
        title = "AI Chat",
        purpose = "Conversation surface for future streaming responses.",
        status = "Pending backend stream",
        missing = "No model provider is connected. No messages are stored.",
    ),
    "models" to PendingSection(
        title = "Model Center",
        purpose = "Select a model once the backend registry returns real metadata.",
        status = "Registry empty",
        missing = "IMPLEMENTED_PROVIDERS is empty. No false availability is shown.",
    ),
    "agents" to PendingSection(
        title = "Agent Center",
        purpose = "Inspect registered agents and their permissions.",
        status = "Served by AgentCenterScreen",
        missing = "This pending card is not the Agent Center route.",
    ),
    "cognition" to PendingSection(
        title = "Cognition Center",
        purpose = "Observe → Learn → Hypothesize → Experiment → Validate → Remember → Improve.",
        status = "Interface only",
        missing = "No local autonomous learning. Experiments require a future backend.",
    ),
    "research" to PendingSection(
        title = "Research Center",
        purpose = "Create research tasks and inspect cited sources.",
        status = "Not implemented",
        missing = "GET /api/v1/web/health reports the gap. No page is fetched.",
    ),
    "coding" to PendingSection(
        title = "Coding Center",
        purpose = "Propose repository changes after backend confirmation.",
        status = "No coding agent",
        missing = "A change is never marked successful before a recorded test.",
    ),
    "workflows" to PendingSection(
        title = "Workflow Center",
        purpose = "List scheduled jobs and approval gates.",
        status = "No worker",
        missing = "Redis is reserved. No jobs exist.",
    ),
    "memory" to PendingSection(
        title = "Memory Center",
        purpose = "Inspect and delete stored knowledge when a store exists.",
        status = "Served by MemoryCenterScreen",
        missing = "This pending card is not the Memory route.",
    ),
    "files" to PendingSection(
        title = "Multimodal Center",
        purpose = "Pick files for future analysis.",
        status = "Picker ready, analysis pending",
        missing = "No OCR or transcription is claimed.",
    ),
    "quant" to PendingSection(
        title = "Quant Lab",
        purpose = "Offline research and visual backtests. Not a live terminal.",
        status = "Served by QuantLabScreen",
        missing = "This pending card is not the Quant route.",
    ),
    "amqi" to PendingSection(
        title = "AMQI X",
        purpose = "Offline research director, graded knowledge library, null calibration.",
        status = "Served by the AMQI X section of QuantLabScreen",
        missing = "This pending card is not the AMQI route. No sentiment and no orders.",
    ),
    "system" to PendingSection(
        title = "System Center",
        purpose = "Show health only from real probes.",
        status = "Not probed",
        missing = "A missing check is not a healthy backend.",
    ),
    "settings" to PendingSection(
        title = "Settings",
        purpose = "Theme, language, and connection status.",
        status = "Local preferences later",
        missing = "No API secrets are displayed or stored.",
    ),
)

@Composable
fun PendingScreen(route: String, modifier: Modifier = Modifier) {
    val c = Infinity.colors
    val section = sections[route] ?: PendingSection(
        title = route,
        purpose = "Reserved destination.",
        status = "Not implemented",
        missing = "No data is invented for this route.",
    )
    Column(
        modifier = modifier
            .fillMaxSize()
            .background(c.background)
            .verticalScroll(rememberScrollState())
            .padding(16.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        ScreenHeader(
            title = section.title,
            eyebrow = "THANOS · RESERVED DESTINATION",
            detail = section.purpose,
        )
        TerminalPanel(accent = c.amber) {
            StatusChip(section.status, c.amber)
            Text(section.missing, style = MaterialTheme.typography.bodyMedium, color = c.text)
            Text(
                "No data is invented for this route.",
                style = MaterialTheme.typography.bodySmall,
                color = c.textMuted,
            )
        }
    }
}

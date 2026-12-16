package ai.thanos.feature.command

import ai.thanos.core.design.infinity.ActionTile
import ai.thanos.core.design.infinity.Infinity
import ai.thanos.core.design.infinity.TerminalPanel
import ai.thanos.core.design.infinity.ThanosGlyph
import ai.thanos.core.design.infinity.ThanosGlyphKind
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.ModalBottomSheet
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.unit.dp

// CP-057: global command access. Common actions are real navigation to
// existing screens. Free text goes to the real backend model gateway; when no
// provider is configured the backend's refusal is shown and the text is kept.

data class AppCommand(
    val id: String,
    val label: String,
    val detail: String,
    val route: String,
    val icon: ThanosGlyphKind,
)

val AppCommands: List<AppCommand> = listOf(
    AppCommand("command", "Open Command Center", "Overview, focus and latest report", "home", ThanosGlyphKind.Command),
    AppCommand("quant", "Open Quant Lab", "Backtests, datasets, feeds and AMQI X", "quant", ThanosGlyphKind.Data),
    AppCommand("lab", "Open Lab", "Run one historical test", "lab", ThanosGlyphKind.Lab),
    AppCommand("graph", "Open Knowledge Galaxy", "Infinity knowledge graph", "infinity/graph", ThanosGlyphKind.Graph),
    AppCommand("improve", "Open Improve", "Hypotheses, failures and proposals", "improve", ThanosGlyphKind.Improve),
    AppCommand("intelligence", "Open Market Intelligence", "Chart intelligence and research", "intelligence", ThanosGlyphKind.Search),
    AppCommand("trading", "Open Trading Center (paper only)", "Paper trading and read-only MT5 telemetry", "trading", ThanosGlyphKind.Trading),
    AppCommand("security", "Open Security Center", "Access, audit and governance", "security", ThanosGlyphKind.Shield),
    AppCommand("workflows", "Open Workflows", "Workflow runs, approvals and schedules", "workflows", ThanosGlyphKind.Workflow),
    AppCommand("agents", "Open Agent Center", "Agent catalog and runs", "agents", ThanosGlyphKind.Agents),
    AppCommand("memory", "Open Memory Center", "Stored memories", "memory", ThanosGlyphKind.Memory),
    AppCommand("research", "Open Research Center", "Web research health", "research", ThanosGlyphKind.Research),
    AppCommand("engineering", "Open Engineering", "Software engineering workspace", "coding", ThanosGlyphKind.Engineering),
    AppCommand("ideas", "Open Idea Lab", "My ideas, council and proposals", "infinity/ideas", ThanosGlyphKind.Improve),
    AppCommand("evidence", "Open Evidence", "Verification reports and holdouts", "infinity/evidence", ThanosGlyphKind.Shield),
    AppCommand("settings", "Open Settings", "Provider keys, data export and backend status", "settings", ThanosGlyphKind.Settings),
    AppCommand("more", "Open all screens", "Every destination", "more", ThanosGlyphKind.More),
)

/** Filters the real destinations by label, detail or id; a blank query lists all. */
fun filterCommands(query: String): List<AppCommand> {
    val q = query.trim().lowercase()
    if (q.isEmpty()) return AppCommands
    return AppCommands.filter {
        it.label.lowercase().contains(q) || it.detail.lowercase().contains(q) || it.id.contains(q)
    }
}

data class CommandAccessState(
    val query: String = "",
    val busy: Boolean = false,
    val answer: String? = null,
    val provider: String = "",
    val model: String = "",
    val error: String = "",
    val recent: List<String> = emptyList(),
)

class CommandAccessActions(
    val onQuery: (String) -> Unit = {},
    val onSubmit: () -> Unit = {},
    val onCancel: () -> Unit = {},
    val onClear: () -> Unit = {},
)

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun CommandAccessSheet(
    state: CommandAccessState,
    actions: CommandAccessActions,
    onOpenRoute: (String) -> Unit,
    onClose: () -> Unit,
    modifier: Modifier = Modifier,
) {
    val c = Infinity.colors
    ModalBottomSheet(
        onDismissRequest = onClose,
        containerColor = c.panel,
        contentColor = c.text,
    ) {
        CommandAccessContent(state, actions, onOpenRoute, onClose, modifier)
    }
}

@Composable
fun CommandAccessContent(
    state: CommandAccessState,
    actions: CommandAccessActions,
    onOpenRoute: (String) -> Unit,
    onClose: () -> Unit,
    modifier: Modifier = Modifier,
) {
    val c = Infinity.colors
    Column(
        modifier
            .fillMaxWidth()
            .testTag("command-sheet")
            .verticalScroll(rememberScrollState())
            .padding(horizontal = 16.dp)
            .padding(bottom = 24.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            ThanosGlyph(ThanosGlyphKind.Search, tint = c.cyan, modifier = Modifier.size(20.dp))
            Text(
                "Command access",
                style = MaterialTheme.typography.titleMedium,
                color = c.text,
                modifier = Modifier.weight(1f).semantics { heading() },
            )
            IconButton(onClick = onClose, modifier = Modifier.testTag("command-close")) {
                ThanosGlyph(ThanosGlyphKind.Close, contentDescription = "Close command access", tint = c.textMuted)
            }
        }
        OutlinedTextField(
            value = state.query,
            onValueChange = actions.onQuery,
            modifier = Modifier.fillMaxWidth().testTag("command-input"),
            label = { Text("Ask THANOS or type a screen name") },
            placeholder = { Text("For example: Quant Lab") },
            singleLine = true,
            enabled = !state.busy,
            keyboardOptions = KeyboardOptions(imeAction = ImeAction.Send),
            keyboardActions = KeyboardActions(onSend = { actions.onSubmit() }),
            trailingIcon = {
                if (state.busy) {
                    IconButton(onClick = actions.onCancel, modifier = Modifier.testTag("command-cancel")) {
                        ThanosGlyph(ThanosGlyphKind.Close, contentDescription = "Cancel request", tint = c.textMuted)
                    }
                } else {
                    IconButton(
                        onClick = actions.onSubmit,
                        enabled = state.query.isNotBlank(),
                        modifier = Modifier.testTag("command-send"),
                    ) {
                        ThanosGlyph(
                            ThanosGlyphKind.Send,
                            contentDescription = "Send request",
                            tint = if (state.query.isNotBlank()) c.cyan else c.textMuted,
                        )
                    }
                }
            },
        )
        if (state.busy) {
            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                CircularProgressIndicator(Modifier.size(16.dp), strokeWidth = 2.dp, color = c.cyan)
                Text("Waiting for the backend…", style = MaterialTheme.typography.bodySmall, color = c.textMuted, modifier = Modifier.weight(1f))
                TextButton(onClick = actions.onCancel, modifier = Modifier.testTag("command-cancel-text")) { Text("Cancel") }
            }
        }
        if (state.error.isNotBlank()) {
            TerminalPanel(accent = c.amber, modifier = Modifier.testTag("command-error")) {
                Text(state.error, style = MaterialTheme.typography.bodySmall, color = c.amber)
                Text("Your text is kept. Edit it or try again.", style = MaterialTheme.typography.bodySmall, color = c.textMuted)
            }
        }
        state.answer?.let { answer ->
            TerminalPanel(title = "Answer", accent = c.cyan, modifier = Modifier.testTag("command-answer")) {
                Text(answer, style = MaterialTheme.typography.bodyMedium, color = c.text)
                val meta = listOf(state.provider, state.model).filter { it.isNotBlank() }.joinToString(" · ")
                if (meta.isNotBlank()) Text("Answered by $meta", style = MaterialTheme.typography.labelSmall, color = c.textMuted)
                Text("Read-only answer. No action was executed.", style = MaterialTheme.typography.labelSmall, color = c.amber)
            }
        }
        if (state.query.isBlank() && state.recent.isNotEmpty()) {
            Text("Recent", style = MaterialTheme.typography.titleSmall, color = c.textMuted)
            state.recent.forEach { r ->
                TextButton(
                    onClick = { actions.onQuery(r) },
                    modifier = Modifier.heightIn(min = Infinity.spacing.touch),
                ) { Text(r, style = MaterialTheme.typography.bodySmall) }
            }
        }
        Text(
            if (state.query.isBlank()) "Common actions" else "Matching screens",
            style = MaterialTheme.typography.titleSmall,
            color = c.textMuted,
        )
        val matches = filterCommands(state.query)
        if (matches.isEmpty()) {
            Text(
                "No screen matches. Press send to ask THANOS; the request goes to the backend model gateway.",
                style = MaterialTheme.typography.bodySmall,
                color = c.textMuted,
            )
        }
        matches.take(8).forEach { cmd ->
            ActionTile(
                title = cmd.label,
                detail = cmd.detail,
                icon = cmd.icon,
                onClick = { onOpenRoute(cmd.route); onClose() },
                modifier = Modifier.testTag("command-${cmd.id}"),
            )
        }
        Text(
            "Commands only open screens or ask the model gateway. THANOS cannot trade or change settings from this bar.",
            style = MaterialTheme.typography.labelSmall,
            color = c.textMuted,
        )
    }
}

package ai.thanos.feature.command

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.ScrollableTabRow
import androidx.compose.material3.Tab
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.semantics.LiveRegionMode
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.liveRegion
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp

/** The sections the Phase 13 prompt lists, in its order. */
val TradingSections = listOf(
    "A. Trading Overview",
    "B. MT5 Connection",
    "C. Account Information",
    "D. Market Watch",
    "E. Symbols and Specifications",
    "F. Live Bid/Ask Telemetry",
    "G. Tick and Spread Monitor",
    "H. Strategy Library",
    "I. Strategy Eligibility",
    "J. Paper Trading",
    "K. Open Paper Positions",
    "L. Trade History",
    "M. Risk Dashboard",
    "N. Portfolio Exposure",
    "O. Execution Simulator",
    "P. Experiment and Validation Reports",
    "Q. Trading Journal",
    "R. Alerts and Kill Switch",
    "S. System Health",
)

/** Where a section's data comes from; shown above every section. */
fun sectionSource(section: String): String = when (section.take(1)) {
    "B", "C", "D", "E", "F", "G" -> "Source: MT5 terminal via the read-only bridge (live telemetry)"
    "J", "K", "L", "N" -> "Source: paper engine (simulated fills on historical or MT5 bars)"
    "O" -> "Source: execution simulator on a stored historical dataset"
    "H", "I", "P" -> "Source: research registry (historical validation)"
    else -> "Source: THANOS backend"
}

data class PaperAccountItem(
    val id: String,
    val line: String,
    val feed: String,
    val report: List<String>,
    val actions: List<String>,
)

data class StrategyItem(val version: String, val line: String)

data class SimulateForm(
    val dataset: String = "",
    val signalIndex: String = "500",
    val direction: Int = 1,
    val volume: String = "1.0",
    val stopDistance: String = "",
    val targetDistance: String = "",
)

data class TradingUiState(
    val section: String = TradingSections.first(),
    // loading | offline | error | empty | partial | ready
    val view: String = "loading",
    val error: String? = null,
    val configured: Boolean = false,
    val overview: List<String> = emptyList(),
    val connection: List<String> = emptyList(),
    val mt5Connected: Boolean = false,
    val account: List<String> = emptyList(),
    val marketWatch: List<String> = emptyList(),
    val symbols: List<String> = emptyList(),
    val telemetry: List<String> = emptyList(),
    val ticks: List<String> = emptyList(),
    val strategies: List<StrategyItem> = emptyList(),
    val selectedStrategy: String? = null,
    val eligibility: List<String> = emptyList(),
    val accounts: List<PaperAccountItem> = emptyList(),
    val positions: List<String> = emptyList(),
    val trades: List<String> = emptyList(),
    val risk: List<String> = emptyList(),
    val exposure: List<String> = emptyList(),
    val simulate: SimulateForm = SimulateForm(),
    val simulation: List<String> = emptyList(),
    val experiments: List<String> = emptyList(),
    val journal: List<String> = emptyList(),
    val alerts: List<String> = emptyList(),
    val kill: List<String> = emptyList(),
    val killEngaged: Boolean = false,
    val killReason: String = "",
    val health: List<String> = emptyList(),
    val message: String = "",
)

class TradingActions(
    val onSection: (String) -> Unit = {},
    val onRefresh: () -> Unit = {},
    val onStrategy: (String) -> Unit = {},
    val onPaper: (String, String) -> Unit = { _, _ -> },
    val onSimulateForm: (SimulateForm) -> Unit = {},
    val onSimulate: () -> Unit = {},
    val onKillReason: (String) -> Unit = {},
    val onKill: (Boolean) -> Unit = {},
)

private val Warn = Color(0xFFB3261E)
private val PaperTint = Color(0xFFFFF3C4)
private val Mono = FontFamily.Monospace

@Composable
fun TradingCenterScreen(state: TradingUiState, actions: TradingActions) {
    Column(
        modifier = Modifier.fillMaxSize().padding(16.dp).verticalScroll(rememberScrollState()),
        verticalArrangement = Arrangement.spacedBy(8.dp),
    ) {
        Text("Trading Center", style = MaterialTheme.typography.headlineSmall, modifier = Modifier.semantics { heading() })
        // Always visible: this build has no order path to a broker.
        Text(
            "PAPER TRADING ONLY - live trading disabled",
            fontWeight = FontWeight.Bold,
            modifier = Modifier.fillMaxWidth().background(PaperTint).padding(8.dp)
                .semantics { contentDescription = "Paper trading only. Live trading is disabled." },
        )
        ScrollableTabRow(selectedTabIndex = TradingSections.indexOf(state.section).coerceAtLeast(0), edgePadding = 0.dp) {
            TradingSections.forEach { name ->
                Tab(
                    selected = name == state.section,
                    onClick = { actions.onSection(name) },
                    text = { Text(name) },
                )
            }
        }
        Text(sectionSource(state.section), style = MaterialTheme.typography.bodySmall)
        TradingNotice(state)
        OutlinedButton(onClick = actions.onRefresh) { Text("Refresh") }
        if (state.message.isNotEmpty()) {
            Text(state.message, modifier = Modifier.semantics { liveRegion = LiveRegionMode.Polite })
        }
        if (state.view == "offline" || (state.view == "error" && state.overview.isEmpty())) return@Column
        when (state.section.take(1)) {
            "A" -> Lines(state.overview)
            "B" -> Lines(state.connection, "No terminal has reported. Nothing is assumed about a connection.")
            "C" -> Lines(state.account, "No account data: the terminal has not sent any.")
            "D" -> Lines(state.marketWatch, "No quotes received.")
            "E" -> Lines(state.symbols, "No symbol specifications received.")
            "F" -> Lines(state.telemetry, "No live telemetry received.")
            "G" -> Lines(state.ticks, "No ticks received.")
            "H" -> StrategyLibrary(state, actions)
            "I" -> Lines(state.eligibility, "Choose a strategy in H. Strategy Library.")
            "J" -> PaperSection(state, actions)
            "K" -> Lines(state.positions, "No open paper positions.")
            "L" -> Lines(state.trades, "No paper trades yet.")
            "M" -> Lines(state.risk)
            "N" -> Lines(state.exposure, "No paper account to measure exposure for.")
            "O" -> SimulatorSection(state, actions)
            "P" -> Lines(state.experiments, "No experiment has been recorded.")
            "Q" -> Lines(state.journal)
            "R" -> KillSection(state, actions)
            "S" -> Lines(state.health)
        }
    }
}

@Composable
private fun TradingNotice(state: TradingUiState) {
    val text = when (state.view) {
        "loading" -> "Loading trading data"
        "offline" -> "Backend unreachable. Nothing is shown rather than a guess."
        "error" -> state.error ?: "The backend refused the request."
        "partial" -> "Some trading data could not be loaded; what is shown is incomplete."
        else -> if (!state.configured && state.overview.isNotEmpty()) "Trading is not configured on the backend." else return
    }
    Text(
        text,
        color = if (state.view == "loading" || state.view == "partial") Color.Unspecified else Warn,
        modifier = Modifier.semantics { liveRegion = LiveRegionMode.Polite },
    )
}

@Composable
private fun Lines(lines: List<String>, empty: String = "Nothing to show.") {
    if (lines.isEmpty()) {
        Text(empty)
        return
    }
    lines.forEach { line ->
        val alarm = line.contains("STALE") || line.contains("ALERT") || line.contains("ENGAGED") ||
            line.contains("BROKEN") || line.contains("HALTED") || line.contains("SUSPECT") ||
            line.contains("MISMATCH") || line.contains("REJECTED")
        Text(line, fontFamily = Mono, style = MaterialTheme.typography.bodySmall, color = if (alarm) Warn else Color.Unspecified)
    }
}

@Composable
private fun StrategyLibrary(state: TradingUiState, actions: TradingActions) {
    if (state.strategies.isEmpty()) {
        Text("No strategy package has been registered.")
        return
    }
    Text("Validation runs on historical data; a passed ladder is not a live permission.", style = MaterialTheme.typography.bodySmall)
    state.strategies.forEach { s ->
        TextButton(onClick = { actions.onStrategy(s.version) }) {
            Text((if (s.version == state.selectedStrategy) "> " else "") + s.line, fontFamily = Mono)
        }
    }
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun PaperSection(state: TradingUiState, actions: TradingActions) {
    if (state.accounts.isEmpty()) {
        Text("No paper account. Accounts are created through the API for paper_eligible strategies only.")
        return
    }
    state.accounts.forEach { a ->
        Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
            Text(a.line, fontFamily = Mono, color = if (a.line.contains("HALTED")) Warn else Color.Unspecified)
            Text("Data: ${a.feed}", style = MaterialTheme.typography.bodySmall)
            Lines(a.report)
            FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                a.actions.forEach { action ->
                    OutlinedButton(
                        onClick = { actions.onPaper(a.id, action) },
                        modifier = Modifier.semantics { contentDescription = "$action paper account ${a.id.take(8)}" },
                    ) { Text(action.replaceFirstChar { it.uppercase() }) }
                }
            }
        }
    }
}

@Composable
private fun SimulatorSection(state: TradingUiState, actions: TradingActions) {
    val f = state.simulate
    Text("Simulated fill on a stored dataset. Nothing is sent to a broker.", style = MaterialTheme.typography.bodySmall)
    OutlinedTextField(f.dataset, { actions.onSimulateForm(f.copy(dataset = it)) }, label = { Text("Dataset (id@version)") }, modifier = Modifier.fillMaxWidth())
    OutlinedTextField(f.signalIndex, { actions.onSimulateForm(f.copy(signalIndex = it)) }, label = { Text("Signal bar index") })
    OutlinedTextField(f.volume, { actions.onSimulateForm(f.copy(volume = it)) }, label = { Text("Volume (lots)") })
    OutlinedTextField(f.stopDistance, { actions.onSimulateForm(f.copy(stopDistance = it)) }, label = { Text("Stop distance (price)") })
    OutlinedTextField(f.targetDistance, { actions.onSimulateForm(f.copy(targetDistance = it)) }, label = { Text("Target distance (optional)") })
    OutlinedButton(onClick = { actions.onSimulateForm(f.copy(direction = -f.direction)) }) {
        Text(if (f.direction == 1) "Direction: long" else "Direction: short")
    }
    Button(onClick = actions.onSimulate, enabled = f.dataset.isNotBlank() && f.stopDistance.isNotBlank()) { Text("Simulate") }
    Lines(state.simulation, "No simulation run yet.")
}

@Composable
private fun KillSection(state: TradingUiState, actions: TradingActions) {
    Lines(state.alerts, "No alerts.")
    Text("Kill switch", style = MaterialTheme.typography.titleMedium, modifier = Modifier.semantics { heading() })
    Lines(state.kill)
    OutlinedTextField(
        value = state.killReason,
        onValueChange = actions.onKillReason,
        label = { Text("Reason (required, journalled)") },
        modifier = Modifier.fillMaxWidth(),
    )
    val ready = state.killReason.trim().length >= 3
    if (state.killEngaged) {
        OutlinedButton(onClick = { actions.onKill(false) }, enabled = ready) { Text("Release global kill switch") }
    } else {
        Button(
            onClick = { actions.onKill(true) },
            enabled = ready,
            modifier = Modifier.semantics { contentDescription = "Engage global kill switch: halts every paper account" },
        ) { Text("Engage global kill switch") }
    }
    Text("Accepted only from a trusted network; the backend refuses it otherwise.", style = MaterialTheme.typography.bodySmall)
}

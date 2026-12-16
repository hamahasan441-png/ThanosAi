package ai.thanos.feature.command

import ai.thanos.core.design.infinity.ActionTile
import ai.thanos.core.design.infinity.AiCoreBadge
import ai.thanos.core.design.infinity.AiCoreState
import ai.thanos.core.design.infinity.CommandDimens
import ai.thanos.core.design.infinity.ScreenHeader
import ai.thanos.core.design.infinity.ThanosCore
import ai.thanos.core.design.infinity.ThanosGlyphKind
import ai.thanos.core.design.infinity.aiCoreColor
import ai.thanos.core.design.infinity.commandBadgeScale
import ai.thanos.core.design.infinity.commandCardRise
import ai.thanos.core.design.infinity.commandRateLimitShake
import ai.thanos.core.design.infinity.commandTabEnter
import ai.thanos.core.design.infinity.deriveAiCoreState
import ai.thanos.core.design.infinity.rememberEquityDrawProgress
import ai.thanos.core.design.infinity.EquityChart
import ai.thanos.core.design.infinity.Infinity
import ai.thanos.core.design.infinity.InfinityColors
import ai.thanos.core.design.infinity.JobCard
import ai.thanos.core.design.infinity.MetricCard
import ai.thanos.core.design.infinity.ResultCard
import ai.thanos.core.design.infinity.StatusChip
import ai.thanos.core.design.infinity.TerminalPanel
import ai.thanos.core.design.infinity.VerdictTone
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.unit.dp

// WP0/WP6/WP9: THANOS Command screen. All numbers come from the backend
// (focus, stored report counts, latest report, backend state). Nothing is
// invented on the phone; live trading stays off and NOT LIVE is always shown.

data class CommandLatestReport(
    val testId: String,
    val symbol: String,
    val timeframe: String,
    val window: String,
    val verdict: String,
    val maxDrawdown: String,
    val winRate: String,
    val trades: String,
)

data class CommandHomeState(
    // running | starting | failed | offline
    val backend: String = "starting",
    val backendDetail: String = "",
    val targets: List<String> = emptyList(),
    val robust: Int = 0,
    val rejected: Int = 0,
    val running: Int = 0,
    val latest: CommandLatestReport? = null,
    val modelsConfigured: Boolean = true,
    val rateLimited: Pair<String, String?>? = null,
    val message: String = "",
    val loaded: Boolean = false,
    val offline: Boolean = false,
)

class CommandHomeActions(
    val onRefresh: () -> Unit = {},
    val onRun: () -> Unit = {},
    val onMore: () -> Unit = {},
    val onSettings: () -> Unit = {},
    val onOpenModels: () -> Unit = {},
    val onOpenReport: (String) -> Unit = {},
    val onSetFocus: () -> Unit = {},
    val onOpenQuant: () -> Unit = {},
    val onOpenLab: () -> Unit = {},
    val onOpenGraph: () -> Unit = {},
    val onOpenImprove: () -> Unit = {},
    val onOpenResearch: () -> Unit = {},
)

/** One retry-aware line for a rate limit: it always names the provider and the wait. */
fun rateLimitText(provider: String, retryAfter: String?): String {
    val wait = retryAfter?.takeIf { it.isNotBlank() } ?: "not given"
    return "$provider is rate limited. Retry after $wait."
}

/** A single CTA chain is shown when no model is available. */
fun noModelsText(hasAnyKey: Boolean): String = if (hasAnyKey) {
    "No models available. Discover models for your provider, then choose one."
} else {
    "No models available. Add a provider key, then discover and choose a model."
}

@Composable
fun CommandStatusChip(backend: String, detail: String, modifier: Modifier = Modifier) {
    val c = Infinity.colors
    val (label, color) = when (backend) {
        "running" -> "Backend running" to c.cyan
        "starting" -> "Backend starting" to c.amber
        "failed" -> "Backend not answering" to c.red
        else -> "Backend offline" to c.red
    }
    StatusChip(label, color, modifier.testTag("backend-chip"), pulsing = backend == "starting")
    if (backend == "failed" && detail.isNotBlank()) {
        Text(detail, style = MaterialTheme.typography.labelSmall, color = c.red, modifier = Modifier.testTag("backend-chip-detail"))
    }
}

@Composable
fun CommandHomeScreen(state: CommandHomeState, actions: CommandHomeActions, modifier: Modifier = Modifier) {
    val c = Infinity.colors
    Column(
        modifier.commandTabEnter("home").fillMaxSize().background(c.background).verticalScroll(rememberScrollState())
            .padding(CommandDimens.screen),
        verticalArrangement = Arrangement.spacedBy(CommandDimens.cardGap),
    ) {
        val core = deriveAiCoreState(state.backend, state.running, state.offline, state.rateLimited != null)
        TerminalPanel(accent = aiCoreColor(core), modifier = Modifier.testTag("command-core")) {
            Row(
                Modifier.fillMaxWidth(),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(CommandDimens.cardGap),
            ) {
                ThanosCore(core, size = 84.dp, showLabel = false, modifier = Modifier.testTag("command-core-visual"))
                Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                    Text("THANOS Command", style = MaterialTheme.typography.headlineSmall, color = c.text,
                        modifier = Modifier.semantics { heading() })
                    Text(core.label, style = MaterialTheme.typography.titleSmall, color = aiCoreColor(core),
                        modifier = Modifier.testTag("command-core-label"))
                    Text(core.description, style = MaterialTheme.typography.bodySmall, color = c.textMuted)
                }
            }
            Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                TextButton(onClick = actions.onMore, modifier = Modifier.heightIn(min = Infinity.spacing.touch).testTag("more-button")) { Text("More") }
                TextButton(onClick = actions.onSettings, modifier = Modifier.heightIn(min = Infinity.spacing.touch).testTag("settings-button")) { Text("Settings") }
            }
        }
        CommandStatusChip(state.backend, state.backendDetail)
        // Focus chip (gold = CTA / focus).
        Row(verticalAlignment = androidx.compose.ui.Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            val focus = if (state.targets.isEmpty()) "No focus" else state.targets.joinToString(" · ")
            StatusChip("Focus: $focus", c.amber, Modifier.testTag("focus-chip"))
            TextButton(onClick = actions.onSetFocus) { Text("Set focus") }
        }
        state.rateLimited?.let { (provider, retry) ->
            TerminalPanel(accent = c.amber, modifier = Modifier.commandRateLimitShake(state.rateLimited)) {
                Text(rateLimitText(provider, retry), color = c.amber, modifier = Modifier.testTag("rate-limit"))
                Text("The badge shakes once; it does not loop.", style = MaterialTheme.typography.labelSmall, color = c.textMuted)
            }
        }
        if (!state.modelsConfigured) {
            TerminalPanel(accent = c.cyan) {
                Text(noModelsText(false), color = c.text, modifier = Modifier.testTag("no-models"))
                Button(
                    onClick = actions.onOpenModels,
                    modifier = Modifier.fillMaxWidth().heightIn(min = CommandDimens.cta).testTag("models-cta"),
                ) { Text("Open provider keys and models") }
            }
        }
        if (state.message.isNotBlank()) {
            Text(state.message, color = c.textMuted, style = MaterialTheme.typography.bodySmall, modifier = Modifier.testTag("command-message"))
        }
        if (state.offline) {
            TerminalPanel(accent = c.red) {
                Text("Backend not answering. Nothing is shown rather than a guess.", color = c.red, modifier = Modifier.testTag("offline"))
                OutlinedButton(onClick = actions.onRefresh, modifier = Modifier.heightIn(min = Infinity.spacing.touch)) { Text("Retry") }
            }
        }
        Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(CommandDimens.cardGap)) {
            MetricCard("Robust", state.robust.toString(), "Stored reports", Modifier.weight(1f).commandCardRise(0).testTag("count-robust"), c.emerald)
            MetricCard("Rejected", state.rejected.toString(), "Stored reports", Modifier.weight(1f).commandCardRise(1).testTag("count-rejected"), c.red)
            MetricCard("Running", state.running.toString(), "Jobs now", Modifier.weight(1f).commandCardRise(2).testTag("count-running"), c.cyan)
        }
        Button(
            onClick = actions.onRun,
            modifier = Modifier.fillMaxWidth().heightIn(min = CommandDimens.cta).testTag("run-button"),
        ) { Text("Run focus: acquire, follow, programme") }
        Text("NOT LIVE · historical research only. Live trading is hard-disabled.", style = MaterialTheme.typography.labelSmall, color = c.amber,
            modifier = Modifier.testTag("not-live"))
        TerminalPanel(title = "Shortcuts") {
            ActionTile("Quant Lab", "Backtests, datasets, feeds and AMQI X", ThanosGlyphKind.Data, actions.onOpenQuant, Modifier.testTag("shortcut-quant"))
            ActionTile("Lab", "Run one historical test", ThanosGlyphKind.Lab, actions.onOpenLab, Modifier.testTag("shortcut-lab"))
            ActionTile("Research", "Infinity research and programmes", ThanosGlyphKind.Research, actions.onOpenResearch, Modifier.testTag("shortcut-research"))
            ActionTile("Strategy experiments", "Hypotheses, failures and proposals", ThanosGlyphKind.Improve, actions.onOpenImprove, Modifier.testTag("shortcut-improve"))
            ActionTile("Knowledge Galaxy", "Explore the knowledge graph", ThanosGlyphKind.Graph, actions.onOpenGraph, Modifier.testTag("shortcut-graph"))
        }
        state.latest?.let { r ->
            Text("Latest report", style = MaterialTheme.typography.titleSmall, color = c.text)
            val tone = when {
                r.verdict.contains("PAPER ELIGIBLE", ignoreCase = true) -> VerdictTone.Robust
                r.verdict.contains("HISTORICAL", ignoreCase = true) -> VerdictTone.Neutral
                else -> VerdictTone.Rejected
            }
            ResultCard(
                symbol = r.symbol, timeframe = r.timeframe, window = r.window, verdict = r.verdict.ifBlank { "HISTORICAL ONLY" },
                maxDrawdown = r.maxDrawdown, winRate = r.winRate, trades = r.trades, tone = tone,
                onClick = { actions.onOpenReport(r.testId) },
            )
        }
        if (state.loaded && state.latest == null && !state.offline) {
            TerminalPanel {
                Text("No test report yet.", style = MaterialTheme.typography.titleSmall, color = c.textMuted)
                Text("Open Lab, choose an instrument and strategy, and run one historical test. The report is stored and hashed.",
                    style = MaterialTheme.typography.bodySmall, color = c.textMuted)
                Button(onClick = actions.onRun, modifier = Modifier.heightIn(min = Infinity.spacing.touch)) { Text("Run the focus") }
            }
        }
    }
}

// --------------------------------------------------------------- Lab & Result
data class CommandLabForm(
    val instruments: List<String> = listOf("BTCUSDT", "EURUSD", "XAUUSD"),
    val instrument: String = "BTCUSDT",
    val timeframe: String = "M5",
    val window: String = "1y",
    val depth: String = "quick",
    val strategyKind: String = "spec",
    val strategyValue: String = "",
    val ideaCandidateId: String = "",
)

data class CommandLabState(
    val form: CommandLabForm = CommandLabForm(),
    val tests: List<QuantTestItem> = emptyList(),
    val selectedTestId: String? = null,
    val report: TestReportUi? = null,
    val submitting: Boolean = false,
    val message: String = "",
    val offline: Boolean = false,
)

data class QuantTestItem(
    val id: String,
    val title: String,
    val stage: String,
    val state: String,
    val progress: Double?,
    val detail: String,
)

data class TestReportUi(
    val view: TestReportUiView,
)

/** Plain display bag for the report; avoids JSON and DTO types crossing into the screen. */
data class TestReportUiView(
    val testId: String = "",
    val reportHash: String = "",
    val deterministicHash: String = "",
    val symbol: String = "",
    val timeframe: String = "",
    val window: String = "",
    val verdict: String = "HISTORICAL ONLY",
    val dataLines: List<String> = emptyList(),
    val performanceLines: List<String> = emptyList(),
    val riskLines: List<String> = emptyList(),
    val costLines: List<String> = emptyList(),
    val stressLines: List<String> = emptyList(),
    val limitationLines: List<String> = emptyList(),
    val equity: List<Pair<Int, Double>> = emptyList(),
    val priceBars: List<AiBar> = emptyList(),
    val priceMarks: List<AiMark> = emptyList(),
    val priceDescription: String = "",
    val histogram: List<Pair<String, Double>> = emptyList(),
    val regimeNote: String = "",
    val maxDrawdown: String = "-",
    val winRate: String = "-",
    val trades: String = "-",
    val source: String = "unknown",
    val singleSource: Boolean? = null,
) {
    val notLive: Boolean get() = true
    fun shareText(): String = buildString {
        appendLine("$symbol $timeframe $window")
        appendLine(verdict.ifBlank { "HISTORICAL ONLY" })
        appendLine("NOT LIVE")
        appendLine("Max DD $maxDrawdown · Win rate $winRate · $trades trades")
        appendLine("Source: $source" + when (singleSource) {
            true -> " (single source)"
            false -> " (crosschecked)"
            null -> ""
        })
        appendLine("Report hash ${reportHash.take(16).ifBlank { "n/a" }}")
        append("Historical simulation only. Not live trading.")
    }
}

data class AiBar(val index: Int, val open: Double, val high: Double, val low: Double, val close: Double)
data class AiMark(val index: Int, val price: Double, val entry: Boolean, val long: Boolean)

class CommandLabActions(
    val onForm: (CommandLabForm) -> Unit = {},
    val onSubmit: () -> Unit = {},
    val onOpenTest: (String) -> Unit = {},
    val onRefresh: () -> Unit = {},
    val onReproduce: (String) -> Unit = {},
    val onBack: () -> Unit = {},
    val onShare: (TestReportUiView) -> Unit = {},
)

@Composable
fun CommandLabScreen(state: CommandLabState, actions: CommandLabActions, modifier: Modifier = Modifier) {
    val c = Infinity.colors
    Column(
        modifier.fillMaxSize().background(c.background).verticalScroll(rememberScrollState())
            .padding(CommandDimens.screen),
        verticalArrangement = Arrangement.spacedBy(CommandDimens.cardGap),
    ) {
        val labCore = when {
            state.offline -> AiCoreState.Offline
            state.submitting || state.tests.any { it.state == "running" || it.state == "processing" } -> AiCoreState.Processing
            else -> AiCoreState.Idle
        }
        ScreenHeader(
            title = "Lab",
            eyebrow = "THANOS · TEST BENCH",
            detail = "Test one instrument, timeframe and window. The report is immutable and hashed; live trading stays off.",
            trailing = { AiCoreBadge(labCore, modifier = Modifier.testTag("lab-core")) },
        )
        if (state.message.isNotBlank()) Text(state.message, color = c.textMuted, modifier = Modifier.testTag("lab-message"))
        if (state.offline) {
            TerminalPanel(accent = c.red) {
                Text("Backend not answering. Nothing is shown rather than a guess.", color = c.red)
                OutlinedButton(onClick = actions.onRefresh) { Text("Retry") }
            }
        }
        val f = state.form
        TerminalPanel(title = "New test") {
            Text("Instrument", style = MaterialTheme.typography.labelSmall, color = c.textMuted)
            CommandChoiceChips(f.instruments, { it == f.instrument }, { it }) { actions.onForm(f.copy(instrument = it)) }
            Text("Timeframe", style = MaterialTheme.typography.labelSmall, color = c.textMuted)
            CommandChoiceChips(listOf("M1", "M5", "M15", "H1", "H4", "D1"), { it == f.timeframe }, { it }) { actions.onForm(f.copy(timeframe = it)) }
            Text("Window", style = MaterialTheme.typography.labelSmall, color = c.textMuted)
            CommandChoiceChips(listOf("30d", "6m", "1y"), { it == f.window }, { it }) { actions.onForm(f.copy(window = it)) }
            Text("Depth", style = MaterialTheme.typography.labelSmall, color = c.textMuted)
            CommandChoiceChips(listOf("quick", "full"), { it == f.depth }, { it }) { actions.onForm(f.copy(depth = it)) }
            Text("Strategy", style = MaterialTheme.typography.labelSmall, color = c.textMuted)
            CommandChoiceChips(listOf("spec", "dna", "idea"), { it == f.strategyKind }, { it }) { actions.onForm(f.copy(strategyKind = it)) }
            when (f.strategyKind) {
                "spec" -> OutlinedTextField(
                    value = f.strategyValue, onValueChange = { actions.onForm(f.copy(strategyValue = it)) },
                    label = { Text("Strategy spec (JSON, Phase 08)") }, modifier = Modifier.fillMaxWidth().testTag("strategy-spec"),
                    textStyle = MaterialTheme.typography.bodySmall,
                )
                "dna" -> OutlinedTextField(
                    value = f.strategyValue, onValueChange = { actions.onForm(f.copy(strategyValue = it)) },
                    label = { Text("Strategy DNA id") }, singleLine = true, modifier = Modifier.fillMaxWidth().testTag("strategy-dna"),
                )
                else -> OutlinedTextField(
                    value = f.ideaCandidateId, onValueChange = { actions.onForm(f.copy(ideaCandidateId = it)) },
                    label = { Text("Idea Lab candidate id (formalize first)") }, singleLine = true,
                    modifier = Modifier.fillMaxWidth().testTag("strategy-idea"),
                )
            }
            Button(
                onClick = actions.onSubmit,
                enabled = !state.submitting && testRequestValid(f),
                modifier = Modifier.fillMaxWidth().heightIn(min = CommandDimens.cta).testTag("run-test"),
            ) { Text(if (state.submitting) "Submitting… waiting for the backend" else "Run historical test") }
            if (!testRequestValid(f)) {
                Text(validationMessage(f), style = MaterialTheme.typography.labelSmall, color = c.amber, modifier = Modifier.testTag("lab-validation"))
            }
        }
        if (state.tests.isEmpty()) {
            TerminalPanel {
                Text("No tests yet.", style = MaterialTheme.typography.titleSmall, color = c.textMuted)
                Text("Run one test above. Without a strategy the request gives a data report only.", style = MaterialTheme.typography.bodySmall, color = c.textMuted)
            }
        }
        state.tests.forEach { t ->
            JobCard(
                title = t.title, stage = t.stage, detail = t.detail.ifBlank { t.id }, state = t.state,
                fraction = t.progress?.toFloat(), modifier = Modifier.testTag("test-${t.id}"),
            )
            OutlinedButton(onClick = { actions.onOpenTest(t.id) }, modifier = Modifier.heightIn(min = Infinity.spacing.touch)) {
                Text("Open report")
            }
        }
    }
}

fun testRequestValid(f: CommandLabForm): Boolean = when (f.strategyKind) {
    "spec" -> f.strategyValue.isBlank() || f.strategyValue.trimStart().startsWith("{")
    "dna" -> f.strategyValue.isNotBlank()
    "idea" -> f.ideaCandidateId.isNotBlank()
    else -> false
}

fun validationMessage(f: CommandLabForm): String = when (f.strategyKind) {
    "spec" -> "A spec must be a JSON object (start with { ) or blank for a data report."
    "dna" -> "Enter a Strategy DNA id."
    "idea" -> "Enter an Idea Lab candidate id. An unformalized candidate is refused with formalize_first."
    else -> "Choose a strategy source."
}

/** Master plan §6 report order: data, performance, risk, costs, stress, charts, verdict. */
@Composable
fun ResultDetailScreen(
    view: TestReportUiView,
    actions: CommandLabActions,
    modifier: Modifier = Modifier,
    onShareCard: (@Composable (TestReportUiView) -> Unit)? = null,
) {
    val c = Infinity.colors
    Column(
        modifier.fillMaxSize().background(c.background).verticalScroll(rememberScrollState())
            .padding(CommandDimens.screen),
        verticalArrangement = Arrangement.spacedBy(CommandDimens.cardGap),
    ) {
        Row(verticalAlignment = androidx.compose.ui.Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            TextButton(onClick = actions.onBack, modifier = Modifier.heightIn(min = Infinity.spacing.touch)) { Text("← Back") }
            Text("${view.symbol} ${view.timeframe} ${view.window}", style = MaterialTheme.typography.titleMedium, color = c.text,
                modifier = Modifier.weight(1f).testTag("result-title"))
        }
        Text("NOT LIVE · historical simulation only", color = c.amber, style = MaterialTheme.typography.labelSmall,
            modifier = Modifier.testTag("result-not-live"))
        StatusChip(view.verdict.ifBlank { "HISTORICAL ONLY" }, if (view.verdictTone() == "robust") c.emerald else c.amber,
            Modifier.testTag("result-verdict"))
        Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(CommandDimens.cardGap)) {
            MetricCard("Max drawdown", view.maxDrawdown, "Simulated", Modifier.weight(1f).testTag("dd-card"), c.red)
            MetricCard("Win rate", view.winRate, "Simulated", Modifier.weight(1f).testTag("win-card"), c.text)
            MetricCard("Trades", view.trades, "Simulated", Modifier.weight(1f).testTag("trades-card"), c.text)
        }
        ReportSection("1. Data", view.dataLines, "data")
        ReportSection("2. Performance", view.performanceLines, "performance")
        ReportSection("3. Risk", view.riskLines, "risk")
        ReportSection("4. Costs", view.costLines, "costs")
        ReportSection("5. Stress", view.stressLines, "stress")
        TerminalPanel(title = "6. Charts", modifier = Modifier.testTag("section-charts")) {
            if (view.equity.size >= 2) {
                val draw = rememberEquityDrawProgress(view.reportHash)
                EquityChart(view.equity, Modifier.testTag("equity-chart"), progress = draw)
                ai.thanos.core.design.infinity.DrawdownChart(view.equity, Modifier.testTag("drawdown-chart"))
            } else {
                Text("No equity points in this report.", style = MaterialTheme.typography.bodySmall, color = c.textMuted)
            }
            if (view.priceBars.isNotEmpty()) {
                val bars = view.priceBars.map { ai.thanos.core.design.infinity.PriceBar(it.index, it.open, it.high, it.low, it.close) }
                val marks = view.priceMarks.map { ai.thanos.core.design.infinity.PriceMark(it.index, it.price, it.entry, it.long) }
                ai.thanos.core.design.infinity.PriceEntriesChart(bars, marks, view.priceDescription, Modifier.testTag("price-chart"))
            } else {
                Text(view.priceDescription, style = MaterialTheme.typography.bodySmall, color = c.textMuted)
            }
            if (view.histogram.isNotEmpty()) {
                ai.thanos.core.design.infinity.Histogram(view.histogram, "Return histogram (bins from report)", Modifier.testTag("histogram"))
            }
            Text(view.regimeNote, style = MaterialTheme.typography.bodySmall, color = c.textMuted, modifier = Modifier.testTag("regime-note"))
        }
        TerminalPanel(title = "7. Verdict", accent = c.amber, modifier = Modifier.testTag("section-verdict")) {
            Text(view.verdict.ifBlank { "HISTORICAL ONLY" }, color = c.text, style = MaterialTheme.typography.titleMedium)
            Text("NOT LIVE", color = c.amber, style = MaterialTheme.typography.titleSmall)
            Text("Report hash ${view.reportHash.take(16).ifBlank { "n/a" }}", style = MaterialTheme.typography.bodySmall, color = c.textMuted)
            Text("Deterministic hash ${view.deterministicHash.take(16).ifBlank { "n/a" }}", style = MaterialTheme.typography.bodySmall, color = c.textMuted)
            if (view.limitationLines.isNotEmpty()) {
                Text("Limitations", style = MaterialTheme.typography.titleSmall, color = c.text)
                view.limitationLines.forEach { Text("• $it", style = MaterialTheme.typography.bodySmall, color = c.textMuted) }
            }
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                OutlinedButton(onClick = { actions.onReproduce(view.testId) }, enabled = view.testId.isNotBlank(),
                    modifier = Modifier.heightIn(min = Infinity.spacing.touch).testTag("reproduce-button")) { Text("Reproduce") }
                Button(onClick = { actions.onShare(view) }, modifier = Modifier.heightIn(min = CommandDimens.cta).testTag("share-button")) { Text("Share PNG") }
            }
        }
        onShareCard?.invoke(view)
    }
}

private fun TestReportUiView.verdictTone(): String = when {
    verdict.contains("PAPER ELIGIBLE", ignoreCase = true) -> "robust"
    verdict.contains("HISTORICAL", ignoreCase = true) -> "neutral"
    else -> "rejected"
}

@Composable
private fun ReportSection(title: String, lines: List<String>, tag: String) {
    val c = Infinity.colors
    TerminalPanel(title = title, modifier = Modifier.testTag("section-$tag")) {
        if (lines.isEmpty()) {
            Text("No fields were recorded for this section.", style = MaterialTheme.typography.bodySmall, color = c.textMuted)
        } else {
            lines.forEach { Text(it, style = MaterialTheme.typography.bodySmall, color = c.text) }
        }
    }
}

/** The shareable result card: rendered to PNG and sent with ACTION_SEND; FLAG_SECURE stays. */
@Composable
fun ResultShareCard(view: TestReportUiView) {
    val c = Infinity.colors
    TerminalPanel(accent = c.cyan, modifier = Modifier.testTag("share-card")) {
        Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
            Text("${view.symbol} ${view.timeframe} ${view.window}",
                style = MaterialTheme.typography.titleMedium, color = c.text)
            Text(view.verdict.ifBlank { "HISTORICAL ONLY" }, style = MaterialTheme.typography.titleSmall, color = c.emerald)
            Text("NOT LIVE", style = MaterialTheme.typography.titleSmall, color = c.amber)
            Text("Max DD ${view.maxDrawdown} · Win rate ${view.winRate} · ${view.trades} trades",
                style = MaterialTheme.typography.bodySmall, color = c.text)
            Text("Source ${view.source}" + when (view.singleSource) {
                true -> " · single source"
                false -> " · crosschecked"
                null -> ""
            }, style = MaterialTheme.typography.bodySmall, color = c.text)
            Text("Report hash ${view.reportHash.take(16).ifBlank { "n/a" }}", style = MaterialTheme.typography.bodySmall, color = c.textMuted)
            Text("Historical simulation only.", style = MaterialTheme.typography.labelSmall, color = c.textMuted)
        }
    }
}

// ---------------------------------------------------------------- Improve tab
data class CommandImproveState(
    val failures: List<String> = emptyList(),
    val negativeKnowledge: List<String> = emptyList(),
    val eligibleParents: List<String> = emptyList(),
    val openProposals: List<String> = emptyList(),
    val canMutate: Boolean = false,
    val gateReason: String = "",
    val notes: List<String> = emptyList(),
    val proposalText: String = "",
    val submitting: Boolean = false,
    val message: String = "",
    val loaded: Boolean = false,
)

class CommandImproveActions(
    val onProposalText: (String) -> Unit = {},
    val onSubmitProposal: () -> Unit = {},
    val onMutate: () -> Unit = {},
    val onRefresh: () -> Unit = {},
)

@Composable
fun CommandImproveScreen(state: CommandImproveState, actions: CommandImproveActions, modifier: Modifier = Modifier) {
    val c = Infinity.colors
    Column(
        modifier.fillMaxSize().background(c.background).verticalScroll(rememberScrollState())
            .padding(CommandDimens.screen),
        verticalArrangement = Arrangement.spacedBy(CommandDimens.cardGap),
    ) {
        ScreenHeader(
            title = "Improve",
            eyebrow = "THANOS · STRATEGY EVOLUTION",
            detail = "Hypotheses, failures and controlled experiments. The system never applies a patch.",
            trailing = { AiCoreBadge(AiCoreState.Idle, modifier = Modifier.testTag("improve-core")) },
        )
        Text("NOT LIVE · the system never applies a patch. Approval is a person's decision.", color = c.amber,
            style = MaterialTheme.typography.titleSmall, modifier = Modifier.testTag("improve-not-live"))
        if (state.message.isNotBlank()) Text(state.message, color = c.textMuted, modifier = Modifier.testTag("improve-message"))
        TerminalPanel(title = "Send a hypothesis") {
            OutlinedTextField(
                value = state.proposalText, onValueChange = actions.onProposalText,
                label = { Text("Your hypothesis (plain text)") },
                modifier = Modifier.fillMaxWidth().testTag("improve-proposal-text"),
            )
            Button(
                onClick = actions.onSubmitProposal,
                enabled = !state.submitting && state.proposalText.isNotBlank(),
                modifier = Modifier.fillMaxWidth().heightIn(min = CommandDimens.cta).testTag("improve-submit"),
            ) { Text("Send hypothesis to Idea Lab") }
            Text("It enters Idea Lab, is formalized to a spec, then runs on the same test ladder.", style = MaterialTheme.typography.bodySmall, color = c.textMuted)
        }
        TerminalPanel(title = "Mutation from robust parents only", accent = if (state.canMutate) c.cyan else c.amber) {
            Button(
                onClick = actions.onMutate,
                enabled = state.canMutate && !state.submitting,
                modifier = Modifier.fillMaxWidth().heightIn(min = CommandDimens.cta).testTag("mutate-button"),
            ) { Text(if (state.canMutate) "Mutate a robust parent" else "Mutate (no robust parent)") }
            if (!state.canMutate) {
                Text(state.gateReason.ifBlank { "No robust parent exists yet; mutation needs one that passed the M15 gate." },
                    color = c.amber, style = MaterialTheme.typography.bodySmall, modifier = Modifier.testTag("mutate-gate"))
            }
            state.eligibleParents.forEach { Text("• $it", style = MaterialTheme.typography.bodySmall, color = c.text) }
        }
        TerminalPanel(title = "Failures and negative knowledge") {
            if (!state.loaded) Text("Loading…", style = MaterialTheme.typography.bodySmall, color = c.textMuted)
            else if (state.failures.isEmpty() && state.negativeKnowledge.isEmpty()) {
                Text("No failures recorded yet.", style = MaterialTheme.typography.bodySmall, color = c.textMuted)
            }
            state.failures.forEach { Text("Failure: $it", style = MaterialTheme.typography.bodySmall, color = c.red) }
            state.negativeKnowledge.forEach { Text("Negative: $it", style = MaterialTheme.typography.bodySmall, color = c.textMuted) }
        }
        TerminalPanel(title = "Open improvement proposals (M16)") {
            if (state.openProposals.isEmpty()) Text("No open proposal.", style = MaterialTheme.typography.bodySmall, color = c.textMuted)
            state.openProposals.forEach { Text("• $it", style = MaterialTheme.typography.bodySmall, color = c.text) }
        }
        state.notes.forEach { Text(it, style = MaterialTheme.typography.bodySmall, color = c.textMuted) }
        OutlinedButton(onClick = actions.onRefresh, modifier = Modifier.heightIn(min = Infinity.spacing.touch)) { Text("Refresh") }
    }
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun CommandChoiceChips(
    options: List<String>,
    selected: (String) -> Boolean,
    label: (String) -> String,
    onClick: (String) -> Unit,
) {
    androidx.compose.foundation.layout.FlowRow(
        Modifier.fillMaxWidth(),
        horizontalArrangement = Arrangement.spacedBy(6.dp),
    ) {
        options.forEach { option ->
            androidx.compose.material3.AssistChip(
                onClick = { onClick(option) },
                label = { Text(label(option)) },
                modifier = Modifier.heightIn(min = Infinity.spacing.touch)
                    .testTag(if (selected(option)) "choice-selected-${label(option)}" else "choice-${label(option)}"),
            )
        }
    }
}

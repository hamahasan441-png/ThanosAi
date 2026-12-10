package ai.thanos.feature.infinity

import ai.thanos.core.design.infinity.BarChart
import ai.thanos.core.design.infinity.BudgetMeter
import ai.thanos.core.design.infinity.DataStyle
import ai.thanos.core.design.infinity.EmptyState
import ai.thanos.core.design.infinity.FactRow
import ai.thanos.core.design.infinity.Infinity
import ai.thanos.core.design.infinity.IntervalChart
import ai.thanos.core.design.infinity.LoadingLine
import ai.thanos.core.design.infinity.ProblemBanner
import ai.thanos.core.design.infinity.ShareMeter
import ai.thanos.core.design.infinity.StatusChip
import ai.thanos.core.design.infinity.TerminalPanel
import ai.thanos.domain.infinity.Badge
import ai.thanos.domain.infinity.ChartSpec
import ai.thanos.domain.infinity.DetailSection
import ai.thanos.domain.infinity.Fact
import ai.thanos.domain.infinity.HealthState
import ai.thanos.domain.infinity.InfinityVocabulary
import ai.thanos.domain.infinity.Problem
import ai.thanos.domain.infinity.ProblemKind
import ai.thanos.domain.infinity.Section
import ai.thanos.domain.infinity.Target
import ai.thanos.domain.infinity.Tone
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyListScope
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.FilterChip
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.unit.dp

/** The palette colour of a semantic tone. Emerald appears only through Tone.Verified. */
@Composable
fun toneColor(tone: Tone): Color {
    val c = Infinity.colors
    return when (tone) {
        Tone.Neutral -> c.neutral
        Tone.Info -> c.cyan
        Tone.Advanced -> c.violet
        Tone.Verified -> c.emerald
        Tone.Uncertain -> c.amber
        Tone.Failure -> c.red
    }
}

@Composable
fun BadgeChip(b: Badge, pulsing: Boolean = false) = StatusChip(b.text, toneColor(b.tone), pulsing = pulsing)

@Composable
fun HealthChip(state: HealthState) = StatusChip(
    state.name.lowercase().replace('_', ' '),
    toneColor(InfinityVocabulary.healthTone(state)),
    pulsing = state == HealthState.Running,
)

@OptIn(ExperimentalLayoutApi::class)
@Composable
fun Badges(badges: List<Badge>) {
    if (badges.isEmpty()) return
    FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
        badges.forEach { BadgeChip(it) }
    }
}

@Composable
fun Facts(facts: List<Fact>) = facts.forEach { FactRow(it.label, it.value) }

@Composable
fun Muted(text: String) = Text(text, style = MaterialTheme.typography.bodySmall, color = Infinity.colors.textMuted)

@Composable
fun Body(text: String, color: Color = Infinity.colors.text) = Text(text, style = MaterialTheme.typography.bodyMedium, color = color)

@Composable
fun Mono(text: String, color: Color = Infinity.colors.text) = Text(text, style = DataStyle, color = color)

/** A tappable row with a 48 dp target. */
@Composable
fun RowLink(onClick: () -> Unit, content: @Composable () -> Unit) {
    Column(
        Modifier
            .fillMaxWidth()
            .heightIn(min = Infinity.spacing.touch)
            .clickable(role = Role.Button, onClick = onClick)
            .padding(vertical = 6.dp),
        verticalArrangement = Arrangement.spacedBy(4.dp),
    ) { content() }
}

fun problemTone(p: Problem): Tone = when (p.kind) {
    ProblemKind.Offline, ProblemKind.RateLimited, ProblemKind.NotConfigured -> Tone.Uncertain
    else -> Tone.Failure
}

/**
 * Renders one independently loaded section: loading, problem (with stale data
 * kept), empty or content. Every screen goes through this so no screen can
 * show an empty list as if it were data.
 */
fun <T> LazyListScope.sectionItems(
    key: String,
    section: Section<T>,
    loadingText: String,
    emptyTitle: String,
    emptyDetail: String,
    isEmpty: (T) -> Boolean,
    onRetry: () -> Unit,
    content: LazyListScope.(T) -> Unit,
) {
    section.problem?.let { p ->
        item("$key-problem") {
            ProblemBanner(p.title, p.detail, toneColor(problemTone(p)), onRetry.takeIf { p.kind != ProblemKind.SignedOut }, stale = section.data != null)
        }
    }
    val data = section.data
    when {
        data == null && section.loading -> item("$key-loading") { LoadingLine(loadingText) }
        data == null && section.problem == null -> item("$key-idle") { LoadingLine(loadingText) }
        data == null -> Unit
        isEmpty(data) -> item("$key-empty") { EmptyState(emptyTitle, emptyDetail) }
        else -> {
            if (section.loading) item("$key-refresh") { LoadingLine("Refreshing…") }
            content(data)
        }
    }
}

@Composable
fun ChartView(spec: ChartSpec) {
    when (spec) {
        is ChartSpec.Interval -> IntervalChart(spec.label, spec.estimate, spec.lo, spec.hi, spec.nullLevel, spec.unit)
        is ChartSpec.Bars -> BarChart(spec.label, spec.bars, spec.reference, spec.unit)
        is ChartSpec.Share -> ShareMeter(spec.label, spec.value, spec.threshold)
        is ChartSpec.Budget -> BudgetMeter(spec.label, spec.used, spec.total)
    }
}

@Composable
fun DetailSectionView(s: DetailSection, onOpen: (Target) -> Unit) {
    TerminalPanel(title = s.title, accent = if (s.warnings.isNotEmpty()) Infinity.colors.amber else null) {
        s.warnings.forEach { Text("⚠ $it", style = MaterialTheme.typography.bodySmall, color = Infinity.colors.amber) }
        Badges(s.badges)
        s.paragraphs.forEach { Body(it) }
        Facts(s.facts)
        s.charts.forEach { ChartView(it) }
        s.links.forEach { (label, target) ->
            TextButton(onClick = { onOpen(target) }) { Text(label) }
        }
        if (s.facts.isEmpty() && s.paragraphs.isEmpty() && s.charts.isEmpty() && s.badges.isEmpty()) {
            Muted("The backend returned nothing for this section.")
        }
    }
}

@Composable
fun <T> ChoiceChips(options: List<T>, selected: (T) -> Boolean, label: (T) -> String, onToggle: (T) -> Unit) {
    @OptIn(ExperimentalLayoutApi::class)
    FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        options.forEach { o ->
            FilterChip(selected = selected(o), onClick = { onToggle(o) }, label = { Text(label(o)) })
        }
    }
}

/** A confirmation for actions that cancel work or spend a protected budget. */
@Composable
fun ConfirmDialog(title: String, text: String, confirm: String, onConfirm: () -> Unit, onDismiss: () -> Unit) {
    AlertDialog(
        onDismissRequest = onDismiss,
        title = { Text(title) },
        text = { Text(text) },
        confirmButton = { TextButton(onClick = { onConfirm(); onDismiss() }) { Text(confirm) } },
        dismissButton = { TextButton(onClick = onDismiss) { Text("Keep") } },
    )
}

@Composable
fun LoadedAt(at: Long?) {
    if (at == null) return
    val secs = ((System.currentTimeMillis() - at) / 1000).coerceAtLeast(0)
    Row(verticalAlignment = Alignment.CenterVertically, modifier = Modifier.semantics(mergeDescendants = true) {}) {
        Muted("Received ${if (secs < 60) "${secs}s" else "${secs / 60} min"} ago")
    }
}

/** Sub-sections inside one primary section; a row of chips with 48 dp targets. */
@Composable
fun SubTabs(options: List<String>, selected: Int, onSelect: (Int) -> Unit) {
    @OptIn(ExperimentalLayoutApi::class)
    FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        options.forEachIndexed { i, o ->
            FilterChip(
                selected = i == selected,
                onClick = { onSelect(i) },
                label = { Text(o) },
                modifier = Modifier.heightIn(min = Infinity.spacing.touch).testTag("tab-$o"),
            )
        }
    }
}

/** A list of short strings, or a muted line when empty. */
@Composable
fun Lines(items: List<String>, empty: String) {
    if (items.isEmpty()) Muted(empty) else items.forEach { Body("• $it") }
}

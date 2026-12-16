package ai.thanos.feature.infinity

import ai.thanos.core.design.infinity.AiCoreBadge
import ai.thanos.core.design.infinity.Infinity
import ai.thanos.core.design.infinity.StatusChip
import ai.thanos.core.design.infinity.ThanosGlyph
import ai.thanos.core.design.infinity.ThanosGlyphKind
import ai.thanos.core.design.infinity.deriveAiCoreStateForRuns
import ai.thanos.domain.infinity.IdentityView
import ai.thanos.domain.infinity.InfinityState
import ai.thanos.domain.infinity.Message
import ai.thanos.domain.infinity.Section
import ai.thanos.domain.infinity.Target
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyListScope
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.NavigationRail
import androidx.compose.material3.NavigationRailItem
import androidx.compose.material3.ScrollableTabRow
import androidx.compose.material3.Tab
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.semantics.LiveRegionMode
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.liveRegion
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.unit.dp

/** The primary sections of the command center (M12 added the Idea Lab and Providers). */
enum class InfinitySection(val route: String, val label: String, val glyph: String) {
    Overview("infinity/overview", "Overview", "◎"),
    Ideas("infinity/ideas", "Idea Lab", "✎"),
    Discovery("infinity/discovery", "Discovery", "✦"),
    Research("infinity/research", "Research", "⌁"),
    Evidence("infinity/evidence", "Evidence", "▣"),
    Graph("infinity/graph", "Knowledge Graph", "⬡"),
    Activity("infinity/activity", "Activity", "≋"),
    Live("infinity/live", "Live", "◉"),
    Providers("infinity/providers", "Providers", "⇄"),
}

/** CP-057: one line-icon family replaces the mixed Unicode glyphs. */
fun sectionIcon(s: InfinitySection): ThanosGlyphKind = when (s) {
    InfinitySection.Overview -> ThanosGlyphKind.Command
    InfinitySection.Ideas -> ThanosGlyphKind.Improve
    InfinitySection.Discovery -> ThanosGlyphKind.Search
    InfinitySection.Research -> ThanosGlyphKind.Research
    InfinitySection.Evidence -> ThanosGlyphKind.Shield
    InfinitySection.Graph -> ThanosGlyphKind.Graph
    InfinitySection.Activity -> ThanosGlyphKind.Workflow
    InfinitySection.Live -> ThanosGlyphKind.Data
    InfinitySection.Providers -> ThanosGlyphKind.Agents
}

/** Navigation callbacks; the app module owns the NavController. */
data class InfinityNav(
    val onSection: (InfinitySection) -> Unit,
    val onOpen: (Target) -> Unit,
    val onBack: () -> Unit,
)

/**
 * Header, section switcher and message line around a screen. Phones get a
 * scrollable tab row; widths of 600 dp and more get a navigation rail and a
 * centred column.
 */
@Composable
fun InfinityShell(
    current: InfinitySection?,
    title: String,
    state: InfinityState,
    nav: InfinityNav,
    onDismissMessage: () -> Unit,
    content: LazyListScope.() -> Unit,
) = InfinityShell(
    current = current,
    title = title,
    identity = state.identity,
    message = state.message,
    runs = state.runs.data.orEmpty().map { it.workflowId to it.state.name },
    nav = nav,
    onDismissMessage = onDismissMessage,
    content = content,
)

/** The shell for screens with their own message line (the Idea Lab). */
@Composable
fun InfinityShell(
    current: InfinitySection?,
    title: String,
    identity: Section<IdentityView>,
    message: Message?,
    nav: InfinityNav,
    onDismissMessage: () -> Unit,
    content: LazyListScope.() -> Unit,
) = InfinityShell(current, title, identity, message, emptyList(), nav, onDismissMessage, content)

/** CP-057: [runs] feeds the AI core badge from real workflow states; empty means Idle. */
@Composable
fun InfinityShell(
    current: InfinitySection?,
    title: String,
    identity: Section<IdentityView>,
    message: Message?,
    runs: List<Pair<String, String>>,
    nav: InfinityNav,
    onDismissMessage: () -> Unit,
    content: LazyListScope.() -> Unit,
) {
    val c = Infinity.colors
    BoxWithConstraints(Modifier.fillMaxSize().background(c.background)) {
        val wide = maxWidth >= 600.dp
        Row(Modifier.fillMaxSize()) {
            if (wide) {
                NavigationRail(containerColor = c.void) {
                    InfinitySection.entries.forEach { s ->
                        NavigationRailItem(
                            selected = s == current,
                            onClick = { nav.onSection(s) },
                            icon = { ThanosGlyph(sectionIcon(s), modifier = Modifier.size(22.dp)) },
                            label = { Text(s.label, style = MaterialTheme.typography.labelSmall) },
                            modifier = Modifier.testTag("section-${s.name}"),
                        )
                    }
                }
            }
            Column(Modifier.fillMaxSize()) {
                Header(title, identity, current == null, runs, nav)
                if (!wide) {
                    ScrollableTabRow(
                        selectedTabIndex = current?.ordinal ?: 0,
                        edgePadding = 8.dp,
                        containerColor = c.void,
                        contentColor = c.cyan,
                    ) {
                        InfinitySection.entries.forEach { s ->
                            Tab(
                                selected = s == current,
                                onClick = { nav.onSection(s) },
                                text = { Text(s.label, style = MaterialTheme.typography.labelMedium) },
                                modifier = Modifier.testTag("section-${s.name}"),
                            )
                        }
                    }
                }
                HorizontalDivider(color = c.line)
                message?.let { MessageLine(it, onDismissMessage) }
                Box(Modifier.fillMaxSize(), contentAlignment = Alignment.TopCenter) {
                    LazyColumn(
                        Modifier.widthIn(max = 1040.dp).fillMaxWidth(),
                        contentPadding = PaddingValues(Infinity.spacing.l),
                        verticalArrangement = Arrangement.spacedBy(Infinity.spacing.m),
                        content = content,
                    )
                }
            }
        }
    }
}

@Composable
private fun Header(
    title: String,
    id: Section<IdentityView>,
    detail: Boolean,
    runs: List<Pair<String, String>>,
    nav: InfinityNav,
) {
    val c = Infinity.colors
    Column(
        Modifier.fillMaxWidth().background(c.void).padding(horizontal = 16.dp, vertical = 10.dp),
        verticalArrangement = Arrangement.spacedBy(6.dp),
    ) {
        Row(
            Modifier.fillMaxWidth(),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(10.dp),
        ) {
            if (detail) TextButton(onClick = nav.onBack) { Text("← Back") }
            Column(Modifier.weight(1f)) {
                Text("THANOS · INFINITY", style = MaterialTheme.typography.labelSmall, color = c.cyan)
                Text(title, style = MaterialTheme.typography.titleMedium, color = c.text, modifier = Modifier.semantics { heading() })
            }
            AiCoreBadge(deriveAiCoreStateForRuns(runs), modifier = Modifier.testTag("infinity-core"))
        }
        Row(
            Modifier.fillMaxWidth(),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(8.dp),
        ) {
            when {
                id.data != null -> StatusChip(id.data!!.name + (id.data!!.role?.let { " · $it" } ?: ""), c.blue)
                id.problem != null -> StatusChip("signed out", c.amber)
            }
            StatusChip("research only", c.violet)
        }
    }
}

@Composable
private fun MessageLine(m: Message, onDismiss: () -> Unit) {
    Row(
        Modifier.fillMaxWidth().background(Infinity.colors.panelRaised).padding(horizontal = 16.dp, vertical = 6.dp)
            .semantics { liveRegion = LiveRegionMode.Polite },
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Text(m.text, style = MaterialTheme.typography.bodySmall, color = toneColor(m.tone), modifier = Modifier.weight(1f))
        TextButton(onClick = onDismiss) { Text("Dismiss") }
    }
}

package ai.thanos.feature.infinity

import ai.thanos.core.design.infinity.Infinity
import ai.thanos.core.design.infinity.TerminalPanel
import ai.thanos.domain.infinity.Fact
import ai.thanos.domain.infinity.GraphNode
import ai.thanos.domain.infinity.GraphView
import ai.thanos.domain.infinity.InfinityController
import ai.thanos.domain.infinity.InfinityState
import ai.thanos.domain.infinity.InfinityVocabulary
import ai.thanos.domain.infinity.Target
import ai.thanos.domain.infinity.formatNumberOrDash
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.gestures.detectTransformGestures
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.lazy.LazyListScope
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material3.Button
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.drawText
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.rememberTextMeasurer
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import kotlin.math.PI
import kotlin.math.cos
import kotlin.math.hypot
import kotlin.math.sin

/** Above this many nodes the canvas drops labels; the list below always has them. */
private const val LabelLimit = 40

@Composable
fun GraphScreen(state: InfinityState, c: InfinityController, nav: InfinityNav) {
    var selected by rememberSaveable { mutableStateOf<String?>(null) }
    InfinityShell(InfinitySection.Graph, "Knowledge graph", state, nav, c::dismissMessage) {
        item("search") {
            TerminalPanel(title = "Search the graph") {
                Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    OutlinedTextField(
                        value = state.searchQuery,
                        onValueChange = c::onSearchQuery,
                        label = { Text("Subject, feature or instrument") },
                        singleLine = true,
                        keyboardOptions = KeyboardOptions(imeAction = ImeAction.Search),
                        keyboardActions = KeyboardActions(onSearch = { c.search() }),
                        modifier = Modifier.weight(1f).testTag("graph-search"),
                    )
                    Button(onClick = c::search, enabled = state.searchQuery.isNotBlank() && !state.searchHits.loading) { Text("Search") }
                }
                Muted("GET /infinity/search ranks records by text similarity; pick one to explore its neighbourhood.")
            }
        }
        if (state.searchHits.data != null || state.searchHits.loading || state.searchHits.problem != null) {
            sectionItems("hits", state.searchHits, "Searching…", "No match", "Try an instrument, a feature name or a method.",
                { it.isEmpty() }, c::search) { hits ->
                items(hits, key = { "hit-${it.recordId}" }) { h ->
                    RowLink(onClick = { selected = null; c.openGraph(h.recordId) }) {
                        Row(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalAlignment = Alignment.CenterVertically) {
                            BadgeChip(ai.thanos.domain.infinity.Badge(h.kind, ai.thanos.domain.infinity.Tone.Advanced))
                            BadgeChip(InfinityVocabulary.grade(h.grade))
                            Muted("similarity ${formatNumberOrDash(h.similarity)}")
                        }
                        Body(h.title)
                    }
                }
            }
        }
        val root = state.graphRoot
        if (root == null) {
            item("no-root") { Muted("Search, or open a finding and choose \"Explore in graph\", to pick a starting record.") }
        } else {
            item("depth") {
                Text("Neighbourhood depth (backend caps at ${InfinityController.MaxDepth} and 200 nodes)",
                    style = MaterialTheme.typography.titleSmall, color = Infinity.colors.text)
                ChoiceChips((0..InfinityController.MaxDepth).toList(), { it == state.graphDepth }, { "depth $it" }) {
                    c.openGraph(root, it)
                }
            }
            sectionItems("graph", state.graph, "Requesting the neighbourhood of $root…", "Nothing linked",
                "The record has no stored links at this depth.", { it.nodes.isEmpty() }, { c.openGraph(root) }) { g ->
                graphItems(g, selected, { selected = it }, c, nav)
            }
        }
    }
}

private fun LazyListScope.graphItems(
    g: GraphView,
    selected: String?,
    onSelect: (String?) -> Unit,
    c: InfinityController,
    nav: InfinityNav,
) {
    item("canvas") {
        TerminalPanel {
            if (g.truncated) Text("The backend truncated this neighbourhood at 200 nodes.", color = Infinity.colors.amber,
                style = MaterialTheme.typography.bodySmall)
            GraphCanvas(g, selected, onSelect)
            Muted("Pinch to zoom, drag to pan, tap a node to select it. Rings are link distance from the root.")
        }
    }
    g.nodes.firstOrNull { it.id == selected }?.let { n ->
        item("selected") {
            TerminalPanel(title = n.title, accent = Infinity.colors.cyan) {
                Facts(listOf(Fact("Record", n.id), Fact("Kind", n.kind), Fact("Grade", n.grade.ifEmpty { "—" }),
                    Fact("Epistemic status", n.epistemic.ifEmpty { "—" }), Fact("Distance from root", n.distance.toString())))
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    Button(onClick = { nav.onOpen(Target.Finding(n.id)) }) { Text("Open detail") }
                    if (n.id != g.root) OutlinedButton(onClick = { onSelect(null); c.openGraph(n.id) }) { Text("Expand from here") }
                }
            }
        }
    }
    item("list-title") { Text("Nodes (${g.nodes.size}) and links (${g.edges.size})", style = MaterialTheme.typography.titleSmall,
        color = Infinity.colors.text) }
    items(g.nodes.sortedWith(compareBy({ it.distance }, { it.kind })), key = { "node-${it.id}" }) { n ->
        RowLink(onClick = { onSelect(n.id) }) {
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalAlignment = Alignment.CenterVertically) {
                Mono("d${n.distance}", Infinity.colors.textMuted)
                BadgeChip(ai.thanos.domain.infinity.Badge(n.kind, ai.thanos.domain.infinity.Tone.Advanced))
                if (n.grade.isNotEmpty()) BadgeChip(InfinityVocabulary.grade(n.grade))
            }
            Body(n.title)
        }
    }
    if (g.edges.isNotEmpty()) item("edges") {
        TerminalPanel(title = "Links") {
            val title = g.nodes.associate { it.id to it.title.take(40) }
            g.edges.take(200).forEach { e -> Mono("${title[e.parent] ?: e.parent} —${e.relation}→ ${title[e.child] ?: e.child}") }
        }
    }
}

/** Rings by distance from the root; positions depend only on the returned nodes. */
private fun layout(g: GraphView): Map<String, Offset> {
    val ring = 120f
    val out = HashMap<String, Offset>()
    g.nodes.groupBy { it.distance }.forEach { (d, nodes) ->
        if (d == 0) nodes.forEach { out[it.id] = Offset.Zero }
        else nodes.sortedBy { it.id }.forEachIndexed { i, n ->
            val a = 2 * PI * i / nodes.size + d * 0.4
            out[n.id] = Offset((cos(a) * ring * d).toFloat(), (sin(a) * ring * d).toFloat())
        }
    }
    return out
}

@Composable
private fun GraphCanvas(g: GraphView, selected: String?, onSelect: (String?) -> Unit) {
    val colors = Infinity.colors
    val pos = remember(g) { layout(g) }
    val tones = g.nodes.associate { it.id to toneColor(InfinityVocabulary.grade(it.grade).tone) }
    var scale by remember(g) { mutableFloatStateOf(1f) }
    var pan by remember(g) { mutableStateOf(Offset.Zero) }
    val measurer = rememberTextMeasurer()
    val labelStyle = TextStyle(color = colors.textMuted, fontSize = 10.sp)
    val nodesById: Map<String, GraphNode> = remember(g) { g.nodes.associateBy { it.id } }
    Canvas(
        Modifier
            .fillMaxWidth()
            .height(420.dp)
            .testTag("graph-canvas")
            .semantics { contentDescription = "Graph of ${g.nodes.size} records and ${g.edges.size} links around ${g.root}. The list below holds the same nodes." }
            .pointerInput(g) {
                detectTransformGestures { _, p, zoom, _ ->
                    scale = (scale * zoom).coerceIn(0.3f, 4f)
                    pan += p
                }
            }
            .pointerInput(g, scale, pan) {
                detectTapGestures { tap ->
                    val center = Offset(size.width / 2f, size.height / 2f)
                    val world = (tap - center - pan) / scale
                    val hit = pos.minByOrNull { (_, o) -> hypot(o.x - world.x, o.y - world.y) }
                    onSelect(hit?.takeIf { hypot(it.value.x - world.x, it.value.y - world.y) * scale < 28f }?.key)
                }
            },
    ) {
        val center = Offset(size.width / 2f, size.height / 2f) + pan
        fun screen(id: String) = pos[id]?.let { center + it * scale }
        val maxD = g.nodes.maxOfOrNull { it.distance } ?: 0
        for (d in 1..maxD) drawCircle(colors.line, radius = 120f * d * scale, center = center, style = Stroke(1f))
        g.edges.forEach { e ->
            val a = screen(e.parent)
            val b = screen(e.child)
            if (a != null && b != null) drawLine(colors.line.copy(alpha = 0.9f), a, b, strokeWidth = 1.5f)
        }
        g.nodes.forEach { n ->
            val p = screen(n.id) ?: return@forEach
            val r = if (n.id == g.root) 11f else 7f
            drawCircle(tones[n.id] ?: colors.neutral, radius = r, center = p)
            if (n.id == selected) drawCircle(colors.cyan, radius = r + 6f, center = p, style = Stroke(2f))
            if (g.nodes.size <= LabelLimit || n.id == selected || n.id == g.root) {
                val text = nodesById[n.id]?.title?.take(28).orEmpty()
                if (text.isNotEmpty()) drawText(measurer, text, p + Offset(r + 4f, -6f), labelStyle)
            }
        }
    }
}

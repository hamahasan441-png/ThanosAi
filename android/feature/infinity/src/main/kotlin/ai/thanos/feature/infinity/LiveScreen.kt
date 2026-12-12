package ai.thanos.feature.infinity

import ai.thanos.core.design.infinity.FactRow
import ai.thanos.core.design.infinity.Infinity
import ai.thanos.core.design.infinity.StatusChip
import ai.thanos.core.design.infinity.TerminalPanel
import ai.thanos.domain.infinity.Connection
import ai.thanos.domain.infinity.IdentityView
import ai.thanos.domain.infinity.Lane
import ai.thanos.domain.infinity.LiveSnapshot
import ai.thanos.domain.infinity.Observation
import ai.thanos.domain.infinity.ObservatoryController
import ai.thanos.domain.infinity.ObservatoryState
import ai.thanos.domain.infinity.Section
import ai.thanos.domain.infinity.Target
import ai.thanos.domain.infinity.formatUtc
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.FilterChip
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableLongStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.semantics.LiveRegionMode
import androidx.compose.ui.semantics.liveRegion
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.delay

/** Device time, refreshed once a second, so "x s ago" and staleness move without new data. */
@Composable
fun rememberNowMs(): Long {
    var now by remember { mutableLongStateOf(System.currentTimeMillis()) }
    LaunchedEffect(Unit) {
        while (true) {
            delay(1_000)
            now = System.currentTimeMillis()
        }
    }
    return now
}

private fun ago(seconds: Double?): String = when {
    seconds == null -> "—"
    seconds < 60 -> "${seconds.toLong()} s ago"
    seconds < 3600 -> "${(seconds / 60).toLong()} min ago"
    else -> "${(seconds / 3600).toLong()} h ago"
}

@Composable
private fun laneColor(lane: Lane?): Color {
    val c = Infinity.colors
    return when (lane) {
        Lane.Work -> c.cyan
        Lane.Agents -> c.violet
        Lane.Experiments -> c.blue
        Lane.Evidence -> c.neutral
        Lane.Decisions -> c.amber
        Lane.Data -> c.text
        Lane.Programs -> c.emerald
        null -> c.textMuted
    }
}

/**
 * M17 Live Cognition Observatory: what THANOS is doing now, as the backend
 * recorded it. The live mark is shown only while a stream is open and a frame
 * arrived in the last 45 s; otherwise the screen says what it is showing and
 * how old it is. Nothing here starts, stops or changes work.
 */
@Composable
fun LiveScreen(
    state: ObservatoryState,
    identity: Section<IdentityView>,
    c: ObservatoryController,
    nav: InfinityNav,
    nowMs: Long,
) {
    InfinityShell(InfinitySection.Live, "Live cognition observatory", identity, null, nav, {}) {
        item("live-connection") { ConnectionPanel(state, nowMs) }
        if (state.sources.any { it.value != "ok" }) {
            item("live-sources") {
                TerminalPanel(title = "Sources not shown", accent = Infinity.colors.amber) {
                    state.sources.filter { it.value != "ok" }.forEach { (k, v) -> FactRow(k, v.replace('_', ' ')) }
                    Muted("A source that is not configured or not permitted adds nothing to the feed; it is not shown as empty activity.")
                }
            }
        }
        sectionItems("live-snapshot", state.snapshot, "Requesting the current state…", "No state", "The backend returned no state.",
            { false }, c::refreshSnapshot) { snap ->
            item("live-workers") { WorkersPanel(snap) }
            item("live-runs") { RunsPanel(snap, nav) }
            item("live-knowledge") { KnowledgePanel(snap) }
        }
        item("live-controls") { Controls(state, c) }
        val visible = state.visible
        if (visible.isEmpty()) {
            item("live-empty") {
                TerminalPanel {
                    Body("Nothing recorded yet in the selected lanes.")
                    Muted("Items appear when a workflow moves, an agent acts or a record is written. The feed is never filled with examples.")
                }
            }
        } else {
            items(visible, key = { "obs-${it.id}" }) { o -> ObservationRow(o, nav) }
        }
    }
}

@Composable
private fun ConnectionPanel(s: ObservatoryState, nowMs: Long) {
    val col = Infinity.colors
    val live = ObservatoryController.isLive(s, nowMs)
    val silentS = s.lastSignalMs?.let { (nowMs - it) / 1000 }
    val (label, color, line) = when (val conn = s.connection) {
        is Connection.Live -> if (live) {
            Triple("live", col.cyan, "Stream open for ${(nowMs - conn.sinceMs).coerceAtLeast(0) / 1000} s · last frame ${silentS ?: 0} s ago")
        } else {
            Triple("silent", col.amber, "The stream is open but nothing arrived for ${silentS ?: "?"} s; not shown as live.")
        }
        is Connection.Connecting -> Triple("connecting", col.neutral,
            if (conn.attempt == 0) "Opening the stream…" else "Reconnecting (after ${conn.attempt} failure(s))…")
        is Connection.Retrying -> Triple("offline", col.amber,
            "${conn.problem.title}: ${conn.problem.detail}. Retry ${conn.attempt} in ${conn.waitS} s. " +
                if (conn.polled) "One feed request still succeeded; the items below are from it." else "The feed request failed too.")
        is Connection.Stopped -> Triple("stopped", col.red, "${conn.problem.title}: ${conn.problem.detail}")
        Connection.Idle -> Triple("not connected", col.neutral, "The stream runs only while this screen is visible.")
    }
    TerminalPanel(title = "Connection", accent = color) {
        Row(
            Modifier.semantics { liveRegion = LiveRegionMode.Polite }.testTag("live-status"),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(8.dp),
        ) {
            StatusChip(label, color, pulsing = live)
            StatusChip("live trading disabled", col.violet)
        }
        Body(line)
        FactRow("Server time", formatUtc(s.serverTime))
        FactRow("Items received", s.received.toString())
        Muted("Items appear about two seconds after the backend commits them, so none is skipped.")
    }
}

@Composable
private fun WorkersPanel(s: LiveSnapshot) {
    val c = Infinity.colors
    TerminalPanel(title = "Workers · ${s.aliveWorkers} alive of ${s.workers.size}") {
        if (s.sources["workflows"] != null && s.sources["workflows"] != "ok") {
            Muted("Workflow state is ${s.sources["workflows"]!!.replace('_', ' ')}.")
        } else if (s.workers.isEmpty()) {
            Muted("No worker has registered. Queued work waits until one starts.")
        }
        s.workers.forEach { w ->
            Row(Modifier.testTag("worker-${w.id}"), verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                StatusChip(if (w.alive) "alive" else "stale", if (w.alive) c.cyan else c.amber)
                Mono(w.hostname.ifBlank { w.id }, c.text)
                Muted("${w.status} · heartbeat ${ago(w.heartbeatAgeS)}")
            }
        }
        if (s.executionsByStatus.isNotEmpty()) {
            Muted(s.executionsByStatus.entries.sortedBy { it.key }.joinToString(" · ") { "${it.key} ${it.value}" })
        }
    }
}

@Composable
private fun RunsPanel(s: LiveSnapshot, nav: InfinityNav) {
    TerminalPanel(title = "Active runs · ${s.activeRuns.size}") {
        if (s.activeRuns.isEmpty()) Muted("No run is active.")
        s.activeRuns.forEach { r ->
            RowLink({ nav.onOpen(Target.Run(r.executionId)) }) {
                Body("${r.workflowId} · ${r.status}")
                Muted("${r.executionId} · last change ${ago(r.ageS)}")
            }
        }
    }
}

@Composable
private fun KnowledgePanel(s: LiveSnapshot) {
    TerminalPanel(title = "Knowledge written in the last hour") {
        if (s.recordsLastHour == null) {
            Muted("The knowledge store is ${(s.sources["knowledge"] ?: "not configured").replace('_', ' ')}.")
        } else {
            FactRow("Records", s.recordsLastHour.toString())
            Lane.entries.forEach { l -> s.byLaneLastHour[l]?.let { FactRow(l.label, it.toString()) } }
            FactRow("Latest record", ago(s.latestRecordAgeS))
        }
    }
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun Controls(s: ObservatoryState, c: ObservatoryController) {
    TerminalPanel(title = "Lanes") {
        FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
            Lane.entries.forEach { l ->
                FilterChip(
                    selected = l in s.lanes,
                    onClick = { c.toggleLane(l) },
                    label = { Text("${l.label} ${s.countIn(l)}") },
                    modifier = Modifier.heightIn(min = Infinity.spacing.touch).testTag("lane-${l.wire}"),
                )
            }
        }
        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            if (s.lanes.size < Lane.entries.size) TextButton(onClick = c::showAllLanes) { Text("All lanes") }
            OutlinedButton(onClick = { c.setPaused(!s.paused) }, modifier = Modifier.testTag("live-pause")) {
                Text(if (s.paused) "Resume (${s.pending.size} new)" else "Pause feed")
            }
        }
        if (s.paused) Muted("Paused: new items are kept and shown when you resume. The stream stays open.")
    }
}

@Composable
private fun ObservationRow(o: Observation, nav: InfinityNav) {
    val target = o.executionId?.let { Target.Run(it) } ?: o.recordId?.let { Target.Graph(it) }
    val body: @Composable () -> Unit = {
        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            StatusChip(o.lane?.label ?: o.laneWire, laneColor(o.lane))
            Muted(formatUtc(o.at))
            o.status?.let { Muted(it) }
        }
        Body(o.title)
        o.details.take(4).forEach { FactRow(it.label, it.value) }
        if (o.detailWithheld) Muted("Detail withheld: larger than the feed sends.")
    }
    TerminalPanel(modifier = Modifier.testTag("obs-${o.id}")) {
        if (target != null) RowLink({ nav.onOpen(target) }) { body() } else body()
    }
}

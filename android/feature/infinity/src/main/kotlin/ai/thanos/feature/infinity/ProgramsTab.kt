package ai.thanos.feature.infinity

import ai.thanos.core.design.infinity.Infinity
import ai.thanos.core.design.infinity.TerminalPanel
import ai.thanos.domain.infinity.Fact
import ai.thanos.domain.infinity.InfinityController
import ai.thanos.domain.infinity.InfinityState
import ai.thanos.domain.infinity.InfinityVocabulary
import ai.thanos.domain.infinity.ProgramRequest
import ai.thanos.domain.infinity.ProgramRound
import ai.thanos.domain.infinity.ProgramView
import ai.thanos.domain.infinity.formatUtc
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.lazy.LazyListScope
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material3.Button
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp

/** M25: autonomous research programmes over one live feed. Nothing here promotes a strategy or places an order. */
internal fun LazyListScope.programs(state: InfinityState, c: InfinityController, selected: String?, onSelect: (String?) -> Unit) {
    item("pg-intro") {
        TerminalPanel(title = "Research programmes (M25)") {
            Body("A programme follows one live feed. On each new feed snapshot it runs a budgeted cycle, pre-registers " +
                "the candidates, waits for later bars, registers a forward holdout over them and verifies each " +
                "candidate once.")
            Muted("Cycles count against the same compute quota as your own. The next round starts only after a person " +
                "retires the round's holdout. A verdict describes these candidates on this feed's bars: it is not a " +
                "law, not a trading signal, and nothing is promoted or traded.")
        }
    }
    item("pg-new") { NewProgramPanel(state, c) }
    sectionItems("pg", state.programs, "Requesting programmes…", "No programmes",
        "No research programme is stored. Start one on a feed from Quant Lab → Live data.",
        { it.rows.isEmpty() }, c::loadPrograms) { book ->
        book.rows.forEach { p ->
            item("pg-${p.id}") {
                ProgramPanel(p, open = selected == p.id) { onSelect(if (selected == p.id) null else p.id) }
            }
            if (selected == p.id) {
                val d = state.program.data?.takeIf { it.id == p.id }
                item("pg-detail-${p.id}") {
                    when {
                        d != null -> ProgramDetail(d, state, c)
                        state.program.problem != null -> TerminalPanel { Body(state.program.problem!!.detail, Infinity.colors.amber) }
                        else -> TerminalPanel { Muted("Requesting the programme…") }
                    }
                }
            }
        }
    }
}

@Composable
private fun NewProgramPanel(state: InfinityState, c: InfinityController) {
    var feed by rememberSaveable { mutableStateOf("") }
    var candidates by rememberSaveable { mutableStateOf("3") }
    var holdout by rememberSaveable { mutableStateOf("500") }
    var rounds by rememberSaveable { mutableStateOf("10") }
    val busy = InfinityController.ActionProgramCreate in state.busy
    TerminalPanel(title = "New programme") {
        OutlinedTextField(
            value = feed, onValueChange = { feed = it.take(40) }, singleLine = true,
            label = { Text("Feed id (qf_…)") }, modifier = Modifier.fillMaxWidth().testTag("pg-feed"),
        )
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            NumberField("Candidates", candidates, "pg-candidates", Modifier.weight(1f)) { candidates = it }
            NumberField("Holdout rows", holdout, "pg-holdout", Modifier.weight(1f)) { holdout = it }
            NumberField("Rounds", rounds, "pg-rounds", Modifier.weight(1f)) { rounds = it }
        }
        Muted("Kinds: the backend's single-feed defaults. Cross-asset questions need other datasets and are refused.")
        Button(
            onClick = {
                c.createProgram(ProgramRequest(feed, candidates.toIntOrNull() ?: 0, holdout.toIntOrNull() ?: 0,
                    rounds.toIntOrNull() ?: 0))
            },
            enabled = !busy && feed.isNotBlank(),
            modifier = Modifier.fillMaxWidth().testTag("pg-create"),
        ) { Text(if (busy) "Submitting… waiting for the backend" else "Create programme") }
    }
}

@Composable
private fun NumberField(label: String, value: String, tag: String, modifier: Modifier, onChange: (String) -> Unit) =
    OutlinedTextField(
        value = value, onValueChange = { v -> onChange(v.filter(Char::isDigit).take(5)) }, singleLine = true,
        label = { Text(label) }, keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Number),
        modifier = modifier.testTag(tag),
    )

private fun phaseText(p: ProgramView): String = when (p.phase) {
    "research" -> "waiting for a new feed snapshot to research"
    "waiting" -> "candidates pre-registered; waiting for ${p.holdoutRows} later bars"
    "verifying" -> "verifying the candidates on the forward holdout"
    "awaiting_retirement" -> "round closed; a person must retire the holdout before the next round"
    "finished" -> "finished"
    else -> p.phase
}

@Composable
private fun ProgramPanel(p: ProgramView, open: Boolean, onToggle: () -> Unit) {
    val tone = if (p.status == "active") Infinity.colors.text else Infinity.colors.textMuted
    TerminalPanel(title = "${p.status} · ${p.instrument} ${p.timeframe} · ${p.phase.replace('_', ' ')}",
        modifier = Modifier.testTag("program-${p.id}")) {
        Body(phaseText(p), tone)
        Facts(listOf(
            Fact("Programme", p.id),
            Fact("Feed", p.feedId),
            Fact("Rounds closed", "${p.roundsClosed} of at most ${p.maxRounds}"),
            Fact("Kinds", p.kinds.joinToString().ifBlank { "backend defaults" }),
            Fact("Per round", "${p.candidatesPerRound} candidate(s), forward holdout ≥ ${p.holdoutRows} bars"),
        ))
        OutlinedButton(onClick = onToggle, modifier = Modifier.heightIn(min = Infinity.spacing.touch).testTag("open-${p.id}")) {
            Text(if (open) "Hide rounds" else "Rounds, verdicts and controls")
        }
    }
}

@Composable
private fun ProgramDetail(p: ProgramView, state: InfinityState, c: InfinityController) {
    val busy = "${InfinityController.ActionProgram}:${p.id}" in state.busy
    var confirmStop by rememberSaveable(p.id) { mutableStateOf(false) }
    TerminalPanel(title = "Programme ${p.id}") {
        if (p.rounds.isEmpty()) Muted("No round yet: the programme waits for the feed's next snapshot.")
        p.rounds.forEach { RoundView(it) }
        if (p.steps.isNotEmpty()) {
            Muted("Recent steps (newest first):")
            p.steps.forEach { s ->
                Muted("• ${s.runId} · ${s.status}" + (s.action?.let { " · $it" } ?: "") + (s.reason?.let { " · $it" } ?: ""))
            }
        }
        p.limitations.forEach { Muted("Limitation: $it") }
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            if (p.mayStep) OutlinedButton(onClick = { c.stepProgram(p.id) }, enabled = !busy,
                modifier = Modifier.heightIn(min = Infinity.spacing.touch).testTag("pg-step-${p.id}")) { Text("Step now") }
            if (p.mayPause) OutlinedButton(onClick = { c.controlProgram(p.id, "pause") }, enabled = !busy,
                modifier = Modifier.heightIn(min = Infinity.spacing.touch).testTag("pg-pause-${p.id}")) { Text("Pause") }
            if (p.mayResume) OutlinedButton(onClick = { c.controlProgram(p.id, "resume") }, enabled = !busy,
                modifier = Modifier.heightIn(min = Infinity.spacing.touch).testTag("pg-resume-${p.id}")) { Text("Resume") }
            if (p.mayStop) OutlinedButton(onClick = { confirmStop = true }, enabled = !busy,
                modifier = Modifier.heightIn(min = Infinity.spacing.touch).testTag("pg-stop-${p.id}")) { Text("Stop") }
        }
        if (busy) Muted("Submitting… waiting for the backend.")
    }
    if (confirmStop) {
        ConfirmDialog(
            title = "Stop this programme?",
            text = "Stopping is final: the programme runs no further round. Its records, pre-registrations and " +
                "verdicts stay on record.",
            confirm = "Yes, stop",
            onConfirm = { c.controlProgram(p.id, "stop"); confirmStop = false },
            onDismiss = { confirmStop = false },
        )
    }
}

@Composable
private fun RoundView(r: ProgramRound) {
    Body("Round ${r.round} · ${r.phase}" + (r.outcome?.let { " · $it" } ?: ""))
    Facts(listOfNotNull(
        r.snapshot?.let { Fact("Researched", it) },
        r.researchEnd?.let { Fact("Research ends", formatUtc(it.toDouble())) },
        r.holdoutStart?.let { Fact("Forward holdout from", formatUtc(it.toDouble())) },
        r.holdoutDataset?.let { Fact("Holdout snapshot", it) },
        r.holdoutId?.let { Fact("Holdout", "$it (${r.holdoutStatus ?: "status unknown"})") },
    ))
    r.reason?.let { Muted("Reason: $it") }
    if (r.candidates.isNotEmpty()) Muted("Pre-registered before the later bars existed:")
    r.candidates.forEach { k -> Muted("• ${k.subject.ifBlank { k.recordId }} (${k.method}, ${k.grade})") }
    r.verdicts.forEach { v ->
        BadgeChip(InfinityVocabulary.verdict(v.verdict))
        val subject = r.candidates.firstOrNull { it.recordId == v.recordId }?.subject?.takeIf { it.isNotBlank() }
        Mono(subject?.let { "$it · ${v.recordId}" } ?: v.recordId)
        InfinityVocabulary.verdictMeaning[v.verdict]?.let { Muted(it) }
        v.reasons.forEach { Muted("  – $it") }
        v.holdout?.let { Muted("  holdout read: $it") }
    }
}

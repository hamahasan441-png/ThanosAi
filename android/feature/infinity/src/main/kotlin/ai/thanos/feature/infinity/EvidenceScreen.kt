package ai.thanos.feature.infinity

import ai.thanos.core.design.infinity.BudgetMeter
import ai.thanos.core.design.infinity.CountBars
import ai.thanos.core.design.infinity.Infinity
import ai.thanos.core.design.infinity.IntervalChart
import ai.thanos.core.design.infinity.TerminalPanel
import ai.thanos.domain.infinity.ClaimView
import ai.thanos.domain.infinity.ContradictionRow
import ai.thanos.domain.infinity.Fact
import ai.thanos.domain.infinity.HoldoutView
import ai.thanos.domain.infinity.InfinityController
import ai.thanos.domain.infinity.InfinityState
import ai.thanos.domain.infinity.InfinityVocabulary
import ai.thanos.domain.infinity.StageCell
import ai.thanos.domain.infinity.StageStatus
import ai.thanos.domain.infinity.Target
import ai.thanos.domain.infinity.Tone
import ai.thanos.domain.infinity.VerificationRow
import ai.thanos.domain.infinity.formatUtc
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.unit.dp

private val evidenceTabs = listOf("Verifications", "Holdouts", "Contradictions", "Calibration", "Methods")

@Composable
fun EvidenceScreen(state: InfinityState, c: InfinityController, nav: InfinityNav) {
    var tab by rememberSaveable { mutableIntStateOf(0) }
    LaunchedEffect(tab) {
        when (tab) {
            0 -> c.loadVerifications()
            1 -> c.loadHoldouts()
            2 -> c.loadContradictions()
            3 -> c.loadCalibrations()
            else -> c.loadMethods()
        }
    }
    InfinityShell(InfinitySection.Evidence, "Evidence & verification", state, nav, c::dismissMessage) {
        item("tabs") { SubTabs(evidenceTabs, tab) { tab = it } }
        when (tab) {
            0 -> {
                item("verdicts") {
                    val names = state.evidenceVocabulary?.verdictNames ?: InfinityVocabulary.verdictMeaning.keys.toList()
                    ChoiceChips(listOf<String?>(null) + names, { it == state.verdictFilter }, { it ?: "all verdicts" }) { c.loadVerifications(it) }
                    state.verdictFilter?.let { v -> InfinityVocabulary.verdictMeaning[v]?.let { Muted(it) } }
                }
                sectionItems("ver", state.verifications, "Requesting verification reports…", "No verification report",
                    "Start a verification from a finding's detail page.", { it.isEmpty() }, { c.loadVerifications() }) { rows ->
                    state.evidenceVocabulary?.let { v ->
                        item("stage-legend") {
                            Muted("Stages, in backend order: ${v.stageNames.joinToString(" → ")}")
                            if (v.templateStageNames.isNotEmpty()) {
                                Muted("Template verifier (model_test records): ${v.templateStageNames.joinToString(" → ")}")
                            }
                        }
                    }
                    items(rows, key = { "ver-${it.reportId}" }) { VerificationRowView(it, nav) }
                }
            }
            1 -> {
                item("ho-intro") {
                    Muted("Registration metadata and the access log only. Holdout observations never leave the backend; " +
                        "this app has no call that reads or registers them.")
                }
                sectionItems("ho", state.holdouts, "Requesting holdout registrations…", "No holdout registered",
                    "Holdouts are registered through the backend API before verification.", { it.isEmpty() }, c::loadHoldouts) { hs ->
                    items(hs, key = { "ho-${it.id}" }) { HoldoutPanel(it) }
                }
            }
            2 -> {
                item("ct-intro") {
                    Muted("Contradictions stay open until new evidence settles them. This app never resolves, hides or merges one.")
                }
                sectionItems("ct", state.contradictions, "Requesting contradictions…", "No contradiction recorded",
                    "No two stored claims about the same subject disagree.", { it.isEmpty() }, c::loadContradictions) { rows ->
                    items(rows, key = { "ct-${it.recordId}" }) { ContradictionPanel(it, nav) }
                }
            }
            3 -> sectionItems("cal", state.calibrations, "Requesting calibration reports…", "No calibration report",
                "Calibration runs planted and null scenarios through the verifier.", { it.isEmpty() }, c::loadCalibrations) { rows ->
                items(rows, key = { "cal-${it.reportId}" }) { r ->
                    TerminalPanel(title = "Calibration ${r.reportId}") {
                        Row(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalAlignment = Alignment.CenterVertically) {
                            BadgeChip(r.passed)
                            Muted(formatUtc(r.at))
                        }
                        Facts(r.config)
                        Text("Scenarios", style = MaterialTheme.typography.titleSmall, color = Infinity.colors.text)
                        Facts(r.scenarios)
                    }
                }
            }
            else -> sectionItems("meth", state.methods, "Requesting method performance…", "No method record",
                "Method performance accumulates as findings are verified.", { it.isEmpty() }, c::loadMethods) { rows ->
                items(rows, key = { "m-${it.method}" }) { m ->
                    TerminalPanel(title = m.method) {
                        Facts(m.facts)
                        val mean = m.rateMean
                        val lo = m.rateLo
                        val hi = m.rateHi
                        if (mean != null && lo != null && hi != null) {
                            IntervalChart("Reproduction rate, 90% interval", mean, lo, hi, null, "share")
                        } else {
                            Muted("No reproduction-rate interval returned.")
                        }
                        CountBars(m.verdicts.map { Triple(it.label, it.count, toneColor(it.tone)) }, "No verdict yet.")
                    }
                }
            }
        }
    }
}

/** One cell per backend stage, coloured by status, read aloud as "stage: status". */
@Composable
fun StageStrip(stages: List<StageCell>) {
    val label = stages.joinToString { "${it.name}: ${it.status.name.lowercase()}" }
    Row(
        Modifier.semantics(mergeDescendants = true) { contentDescription = "Stages. $label" },
        horizontalArrangement = Arrangement.spacedBy(3.dp),
    ) {
        stages.forEach { s ->
            val color = toneColor(InfinityVocabulary.stageTone(s.status))
            val shape = RoundedCornerShape(2.dp)
            Box(
                Modifier.width(22.dp).height(10.dp).let {
                    if (s.status == StageStatus.NotApplicable || s.status == StageStatus.Pending) it.border(1.dp, color, shape)
                    else it.background(color, shape)
                },
            )
        }
    }
}

@Composable
private fun VerificationRowView(r: VerificationRow, nav: InfinityNav) {
    TerminalPanel {
        RowLink(onClick = { nav.onOpen(Target.Verification(r.runId)) }) {
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalAlignment = Alignment.CenterVertically) {
                BadgeChip(r.verdict)
                Muted(r.grade)
                if (r.method == "template") Muted(InfinityVocabulary.verificationMethod(r.method))
            }
            Body(r.subject)
            StageStrip(r.stages)
            Muted("${formatUtc(r.at)} · run ${r.runId}")
        }
        androidx.compose.material3.TextButton(onClick = { nav.onOpen(Target.Finding(r.recordId)) }) { Text("Open finding ${r.recordId}") }
    }
}

@Composable
fun HoldoutPanel(h: HoldoutView) {
    TerminalPanel(title = "${h.instrument} ${h.timeframe}", accent = toneColor(InfinityVocabulary.holdoutTone(h.state))) {
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            BadgeChip(ai.thanos.domain.infinity.Badge(h.state.name.lowercase(), InfinityVocabulary.holdoutTone(h.state)))
            if (h.protected) BadgeChip(ai.thanos.domain.infinity.Badge("protected", Tone.Advanced))
        }
        BudgetMeter("Configurations evaluated", h.used, h.budget)
        Facts(
            listOf(
                Fact("Holdout id", h.id),
                Fact("Dataset", h.dataset),
                Fact("Holdout starts", formatUtc(h.holdoutStart.toDouble())),
                Fact("Holdout rows", h.holdoutRows.toString()),
                Fact("Research rows", h.researchRows.toString()),
                Fact("Remaining configurations", h.left.toString()),
                Fact("Last access", formatUtc(h.lastAccess)),
                Fact("Content hash", h.contentHash.take(16)),
                Fact("Registration hash", h.recordHash.take(16)),
                Fact("Purpose", h.purpose),
                Fact("Registered", "${h.registeredBy} · ${formatUtc(h.registeredAt)}"),
            ),
        )
        if (h.invalidations.isNotEmpty()) {
            Text("Invalidated", style = MaterialTheme.typography.titleSmall, color = Infinity.colors.red)
            h.invalidations.forEach { Body("• $it") }
        }
        Text("Access history (${h.accesses.size})", style = MaterialTheme.typography.titleSmall, color = Infinity.colors.text)
        if (h.accesses.isEmpty()) Muted("Never accessed.")
        h.accesses.forEach { a ->
            Mono("${formatUtc(a.at)}  ${a.outcome}${if (a.repeat) " (repeat config)" else ""}  ${a.actor}  ${a.queryHash.take(12)}")
        }
    }
}

@Composable
private fun ContradictionPanel(r: ContradictionRow, nav: InfinityNav) {
    TerminalPanel(accent = Infinity.colors.amber) {
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            BadgeChip(ai.thanos.domain.infinity.Badge(r.resolution, Tone.Uncertain))
            if (r.scopeDependent) BadgeChip(ai.thanos.domain.infinity.Badge("scope-dependent", Tone.Advanced))
        }
        Body(r.subject)
        Muted(r.reason)
        ClaimBlock("Earlier claim", r.earlier, nav)
        ClaimBlock("Later claim", r.later, nav)
    }
}

@Composable
private fun ClaimBlock(title: String, cl: ClaimView, nav: InfinityNav) {
    RowLink(onClick = { nav.onOpen(Target.Finding(cl.recordId)) }) {
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalAlignment = Alignment.CenterVertically) {
            Text(title, style = MaterialTheme.typography.titleSmall, color = Infinity.colors.text)
            BadgeChip(ai.thanos.domain.infinity.Badge(cl.conclusion, InfinityVocabulary.conclusion(cl.conclusion)))
            cl.sign?.let { Muted("sign $it") }
        }
        Muted(cl.scope)
        Mono(cl.recordId, Infinity.colors.textMuted)
    }
}

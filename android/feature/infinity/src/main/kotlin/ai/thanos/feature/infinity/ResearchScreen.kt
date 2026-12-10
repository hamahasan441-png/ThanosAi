package ai.thanos.feature.infinity

import ai.thanos.core.design.infinity.Infinity
import ai.thanos.core.design.infinity.TerminalPanel
import ai.thanos.domain.infinity.HypothesisRow
import ai.thanos.domain.infinity.InfinityController
import ai.thanos.domain.infinity.InfinityState
import ai.thanos.domain.infinity.InfinityVocabulary
import androidx.compose.foundation.lazy.LazyListScope
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue

private val researchTabs = listOf("Cross-asset", "Regime", "Anomaly")

fun isCrossAsset(h: HypothesisRow) = h.kind == "cross_asset" || h.relation?.source?.startsWith("xa.") == true
fun isRegime(h: HypothesisRow) = h.relation?.let { it.source.startsWith("regime.") || it.conditionFeature != null } == true
fun isAnomaly(h: HypothesisRow) = h.relation?.source?.startsWith("anomaly.") == true

/**
 * Cross-asset, regime and anomaly results. Built only from hypotheses and
 * cycle reports the backend stores; what the backend does not expose (a
 * regime timeline, an anomaly event list) is stated as unavailable.
 */
@Composable
fun ResearchScreen(state: InfinityState, c: InfinityController, nav: InfinityNav) {
    var tab by rememberSaveable { mutableIntStateOf(0) }
    var sortByQ by rememberSaveable { mutableStateOf(true) }
    LaunchedEffect(Unit) {
        c.loadHypotheses(null)
        c.loadCycles()
    }
    InfinityShell(InfinitySection.Research, "Research modules", state, nav, c::dismissMessage) {
        item("tabs") { SubTabs(researchTabs, tab) { tab = it } }
        if (state.hypothesisFilter != null) item("filter-note") {
            TerminalPanel(accent = Infinity.colors.amber) {
                Muted("Hypotheses are filtered to ${state.hypothesisFilter}.")
                OutlinedButton(onClick = { c.loadHypotheses(null) }) { Text("Show all") }
            }
        }
        when (tab) {
            0 -> crossAsset(state, c, nav, sortByQ) { sortByQ = it }
            1 -> regime(state, c, nav, sortByQ) { sortByQ = it }
            else -> anomaly(state, c, nav, sortByQ) { sortByQ = it }
        }
    }
}

private fun List<HypothesisRow>.sorted(byQ: Boolean) =
    if (byQ) sortedWith(compareBy(nullsLast()) { it.cycleQ }) else sortedWith(compareBy(nullsLast()) { it.primaryP })

private fun LazyListScope.sortRow(byQ: Boolean, onSort: (Boolean) -> Unit) = item("sort") {
    ChoiceChips(listOf(true, false), { it == byQ }, { if (it) "sort by cycle FDR q" else "sort by primary p" }) { onSort(it) }
}

private fun LazyListScope.hypothesisList(
    key: String,
    state: InfinityState,
    c: InfinityController,
    nav: InfinityNav,
    byQ: Boolean,
    onSort: (Boolean) -> Unit,
    emptyDetail: String,
    keep: (HypothesisRow) -> Boolean,
) {
    sectionItems(key, state.hypotheses, "Requesting hypotheses…", "No result of this kind", emptyDetail,
        { hs -> hs.none(keep) }, { c.loadHypotheses() }) { hs ->
        sortRow(byQ, onSort)
        items(hs.filter(keep).sorted(byQ), key = { "$key-${it.recordId}" }) { HypothesisPanel(it, nav) }
    }
}

private fun LazyListScope.crossAsset(state: InfinityState, c: InfinityController, nav: InfinityNav, byQ: Boolean, onSort: (Boolean) -> Unit) {
    item("xa-intro") {
        TerminalPanel(title = "Cross-asset dependence") {
            Body(InfinityVocabulary.kindMeaning.getValue("cross_asset"))
            Muted("Alignment: shared bar-open timestamps (UTC epoch seconds) of the same timeframe. A source bar that " +
                "is missing stays missing; nothing is forward-filled. A survivor must also carry information beyond the " +
                "target's own state (conditional MI) and pass the cross_asset_beyond_own gate when verified.")
            Muted("Not exposed by the backend: per-alignment overlap and missing-bar counts beyond the clock check below, " +
                "and aligned price series. No such chart is drawn.")
        }
    }
    sectionItems("xa-clock", state.cycles, "Requesting cycle clock checks…", "No cross-asset cycle", "Run a cycle with the cross_asset kind.",
        { cy -> cy.none { it.clock.isNotEmpty() || it.refused.isNotEmpty() } }, c::loadCycles) { cycles ->
        cycles.filter { it.clock.isNotEmpty() || it.refused.isNotEmpty() }.forEach { cy ->
            item("xa-cy-${cy.recordId}") {
                TerminalPanel(title = "Cycle ${cy.cycleId} · ${cy.dataset}") {
                    if (cy.refused.isNotEmpty()) {
                        Text("Refused alignments", style = MaterialTheme.typography.titleSmall, color = Infinity.colors.amber)
                        cy.refused.forEach { Body("• $it") }
                    }
                    cy.clock.forEach { ClockPanel(it) }
                }
            }
        }
    }
    hypothesisList("xa", state, c, nav, byQ, onSort, "No cross-asset hypothesis is stored.", ::isCrossAsset)
}

private fun LazyListScope.regime(state: InfinityState, c: InfinityController, nav: InfinityNav, byQ: Boolean, onSort: (Boolean) -> Unit) {
    item("rg-intro") {
        TerminalPanel(title = "Regime-conditional relations") {
            Body(InfinityVocabulary.kindMeaning.getValue("regime"))
            Muted("Methods: causal rolling rules (regime.vol, regime.trend, regime.vr) and an HMM fitted on research rows " +
                "only and forward-filtered (regime.hmm). Cycle results are descriptive on the research region; only a " +
                "verification with the untouched holdout is out-of-sample.")
            Text("Regime timeline unavailable", style = MaterialTheme.typography.titleSmall, color = Infinity.colors.amber)
            Muted("No endpoint returns timestamped regime states, transition matrices or persistence, so no timeline " +
                "is drawn. What is shown is the condition each relation was tested under.")
        }
    }
    hypothesisList("rg", state, c, nav, byQ, onSort, "No regime hypothesis is stored.", ::isRegime)
}

private fun LazyListScope.anomaly(state: InfinityState, c: InfinityController, nav: InfinityNav, byQ: Boolean, onSort: (Boolean) -> Unit) {
    item("an-intro") {
        TerminalPanel(title = "Anomaly features") {
            Body(InfinityVocabulary.kindMeaning.getValue("anomaly"))
            Muted("Features: causal robust z-scores (anomaly.abs_ret_z, range_z, volume_z, gap_z) and an isolation-forest " +
                "score fitted on research rows only (anomaly.iforest). These are inputs to a dependence test, not signals.")
            Text("How to read an anomaly", style = MaterialTheme.typography.titleSmall, color = Infinity.colors.text)
            Muted("• Statistical outlier: a bar far from its causal rolling median; it may be real market activity.")
            Muted("• Data-quality issue: missing bars, repeated or misaligned timestamps, non-positive prices; the data-quality " +
                "assessment flags these when a dataset is ingested, and critical issues keep it from being accepted.")
            Muted("• Regime transition: a cluster of outliers where volatility shifts; see the Regime tab.")
            Muted("• Market event: an external cause; the backend has no event feed, so no event is attributed.")
            Text("Anomaly event list unavailable", style = MaterialTheme.typography.titleSmall, color = Infinity.colors.amber)
            Muted("No endpoint returns individual anomalous bars; only the relations tested on anomaly features are shown.")
        }
    }
    hypothesisList("an", state, c, nav, byQ, onSort, "No anomaly hypothesis is stored.", ::isAnomaly)
}

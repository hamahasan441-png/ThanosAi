package ai.thanos.feature.infinity

import ai.thanos.core.design.infinity.Infinity
import ai.thanos.core.design.infinity.TerminalPanel
import ai.thanos.domain.infinity.Badge
import ai.thanos.domain.infinity.Fact
import ai.thanos.domain.infinity.IdeaLabController
import ai.thanos.domain.infinity.IdeaLabState
import ai.thanos.domain.infinity.IdeaVocabulary
import ai.thanos.domain.infinity.IdentityView
import ai.thanos.domain.infinity.ProviderModelView
import ai.thanos.domain.infinity.ProviderView
import ai.thanos.domain.infinity.RouteView
import ai.thanos.domain.infinity.Section
import ai.thanos.domain.infinity.Tone
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.Button
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.unit.dp

/**
 * Provider intelligence: what the backend has configured, what each model is
 * declared or verified to do, and what a route would choose and why. Nothing
 * here is shown as online unless a probe passed, and no price is shown
 * without its source and date.
 */
@Composable
fun ProvidersScreen(state: IdeaLabState, identity: Section<IdentityView>, c: IdeaLabController, nav: InfinityNav) {
    LaunchedEffect(Unit) { c.loadProviders(); c.loadSelection() }
    var probe by rememberSaveable { mutableStateOf<Pair<String, String>?>(null) }
    InfinityShell(InfinitySection.Providers, "Provider intelligence", identity, state.message, nav, c::dismissMessage) {
        item("providers-note") {
            Muted("Status comes from configuration and the last probe this backend ran. “Configured, not live-tested” means " +
                "a key is set but no request has succeeded yet; it is not an online indicator.")
        }
        sectionItems("providers", state.providers, "Requesting providers…", "No provider declared",
            "The backend lists no provider.", { it.providers.isEmpty() }, c::loadProviders) { ov ->
            if (ov.declarationErrors.isNotEmpty()) {
                item("decl-errors") {
                    TerminalPanel(title = "Declaration errors", accent = Infinity.colors.red) {
                        ov.declarationErrors.forEach { Body("• $it", Infinity.colors.red) }
                    }
                }
            }
            items(ov.providers, key = { "prov-${it.id}" }) { p -> ProviderPanel(p, state, identity, c) { m -> probe = p.id to m } }
            if (ov.notes.isNotEmpty()) item("prov-notes") { TerminalPanel(title = "Notes") { ov.notes.forEach { Muted("• $it") } } }
            item("route") { RoutePanel(ov.strategies, state, c) }
        }
    }
    probe?.let { (p, m) ->
        ConfirmDialog(
            title = "Probe $p/$m?",
            text = "This sends one short request to the provider with the backend's key. The provider may bill it. " +
                "The result is recorded as this backend's last probe.",
            confirm = "Send probe",
            onConfirm = { c.probe(p, m) },
            onDismiss = { probe = null },
        )
    }
}

@Composable
private fun ProviderPanel(p: ProviderView, state: IdeaLabState, identity: Section<IdentityView>, c: IdeaLabController, onProbe: (String) -> Unit) {
    val tone = IdeaVocabulary.statusTone(p.status)
    TerminalPanel(title = p.id, accent = if (tone == Tone.Failure) Infinity.colors.red else if (!p.configured) Infinity.colors.amber else null) {
        Row(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalAlignment = Alignment.CenterVertically) {
            BadgeChip(Badge(p.status.replace('_', ' '), tone))
            BadgeChip(Badge(if (p.configured) "configured" else "not configured", if (p.configured) Tone.Neutral else Tone.Uncertain))
            p.adapter?.let { Muted(it) }
        }
        Facts(
            listOfNotNull(
                Fact("Health", p.health),
                p.circuit?.let { Fact("Circuit", it) },
                Fact("Last probe", p.lastTest ?: "never"),
            ),
        )
        p.blocker?.let { Body("Blocker: $it", Infinity.colors.amber) }
        p.models.forEach { m -> ModelRow(p, m, state, identity, onProbe) }
        if (p.discoverable) {
            val busy = "${IdeaLabController.ActionDiscover}:${p.id}" in state.busy
            OutlinedButton(onClick = { c.discover(p.id) }, enabled = !busy && identity.data != null,
                modifier = Modifier.fillMaxWidth().testTag("discover-${p.id}")) {
                Text(if (busy) "Discovering…" else "Discover models (listed only until you choose one)")
            }
        }
        ModelChoicePanel(p, state, identity, c)
    }
}

/** The provider's chosen models, the last discovery, and a field for an id typed by hand. */
@Composable
private fun ModelChoicePanel(p: ProviderView, state: IdeaLabState, identity: Section<IdentityView>, c: IdeaLabController) {
    val sel = state.selection.data ?: return
    if (!sel.configurable || p.credential == "missing") return
    val chosen = if (sel.source[p.id] == "selection") sel.chosen[p.id].orEmpty() else emptyList()
    val busy = "${IdeaLabController.ActionChoose}:${p.id}" in state.busy || identity.data == null
    var typed by rememberSaveable(p.id) { mutableStateOf("") }
    Text("Your models", style = MaterialTheme.typography.titleSmall, color = Infinity.colors.text)
    when {
        chosen.isNotEmpty() -> chosen.forEach { id ->
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text(id, style = MaterialTheme.typography.bodyMedium, color = Infinity.colors.text, modifier = Modifier.weight(1f))
                TextButton(onClick = { c.dropModel(p.id, id) }, enabled = !busy,
                    modifier = Modifier.testTag("drop-${p.id}-$id")) { Text("Remove") }
            }
        }
        sel.source[p.id] == "settings" -> Muted("Using the server's list (THANOS_${p.id.uppercase()}_MODELS). Choosing a model here replaces it.")
        else -> Muted("None chosen. Discover the provider's models and tap Use, or type a model id.")
    }
    state.discovered[p.id]?.let { found ->
        Muted("Discovered (${found.size}):")
        found.take(MaxDiscoveredShown).forEach { m ->
            val isChosen = m.modelId in chosen
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text(m.modelId + (m.contextWindow?.let { " · $it tokens" } ?: ""), style = MaterialTheme.typography.bodyMedium,
                    color = if (isChosen) Infinity.colors.textMuted else Infinity.colors.text, modifier = Modifier.weight(1f))
                TextButton(onClick = { c.useModel(p.id, m.modelId) }, enabled = !busy && !isChosen,
                    modifier = Modifier.testTag("use-${p.id}-${m.modelId}")) { Text(if (isChosen) "Chosen" else "Use") }
            }
        }
        if (found.size > MaxDiscoveredShown) Muted("… ${found.size - MaxDiscoveredShown} more; type an id below to choose one of them.")
    }
    Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(6.dp)) {
        OutlinedTextField(
            value = typed, onValueChange = { typed = it.take(100) }, singleLine = true,
            label = { Text("Model id") }, modifier = Modifier.weight(1f).testTag("model-id-${p.id}"),
        )
        OutlinedButton(onClick = { c.useModel(p.id, typed); typed = "" }, enabled = !busy && typed.isNotBlank(),
            modifier = Modifier.testTag("add-model-${p.id}")) { Text("Add") }
    }
}

private const val MaxDiscoveredShown = 40

@Composable
private fun ModelRow(p: ProviderView, m: ProviderModelView, state: IdeaLabState, identity: Section<IdentityView>, onProbe: (String) -> Unit) {
    Text(m.modelId, style = MaterialTheme.typography.titleSmall, color = Infinity.colors.text)
    Muted("Capabilities: ${m.capabilitySource}")
    Facts(m.facts + Fact("Price", m.price))
    m.observed?.let { Muted("Observed here: $it") }
    if (p.configured) {
        val busy = "${IdeaLabController.ActionProbe}:${p.id}/${m.modelId}" in state.busy
        OutlinedButton(
            onClick = { onProbe(m.modelId) },
            enabled = !busy && identity.data != null,
            modifier = Modifier.heightIn(min = Infinity.spacing.touch).testTag("probe-${p.id}-${m.modelId}"),
        ) { Text(if (busy) "Probing…" else "Probe") }
    }
}

@Composable
private fun RoutePanel(strategies: List<String>, state: IdeaLabState, c: IdeaLabController) {
    var strategy by rememberSaveable { mutableStateOf(strategies.firstOrNull().orEmpty()) }
    var model by rememberSaveable { mutableStateOf("") }
    TerminalPanel(title = "Explain a route") {
        Muted("Shows which configured model a strategy would choose, every candidate it rejected and why. Nothing is called.")
        ChoiceChips(strategies, { it == strategy }, { it.replace('_', ' ') }) { strategy = it }
        OutlinedTextField(
            value = model,
            onValueChange = { model = it.take(120) },
            label = { Text("Pinned model (optional)") },
            singleLine = true,
            modifier = Modifier.fillMaxWidth().testTag("route-model"),
        )
        Button(onClick = { c.explainRoute(strategy, model.trim()) }, enabled = strategy.isNotEmpty() && !state.route.loading,
            modifier = Modifier.fillMaxWidth().testTag("explain-route")) { Text(if (state.route.loading) "Explaining…" else "Explain") }
        state.route.problem?.let { Body("${it.title}: ${it.detail}", Infinity.colors.red) }
        state.route.data?.let { RouteResult(it) }
    }
}

@Composable
private fun RouteResult(r: RouteView) {
    Facts(
        listOf(
            Fact("Strategy", r.strategy),
            Fact("Selected", r.selected ?: "none: no eligible model"),
            Fact("Estimated cost", r.cost),
        ),
    )
    Body(r.rationale, if (r.selected == null) Infinity.colors.amber else Infinity.colors.text)
    r.rows.forEach { row ->
        Body("${if (row.eligible) "✓" else "✕"} ${row.provider}/${row.model} · ${row.cost}",
            if (row.eligible) Infinity.colors.text else Infinity.colors.textMuted)
        row.reasons.forEach { Muted("   $it") }
    }
    if (r.fallback.isNotEmpty()) Muted("Fallback order: ${r.fallback.joinToString(" → ")}")
    r.notes.forEach { Muted("• $it") }
}

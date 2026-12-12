package ai.thanos.feature.embedded

import ai.thanos.core.design.infinity.FactRow
import ai.thanos.core.design.infinity.Infinity
import ai.thanos.core.design.infinity.StatusChip
import ai.thanos.core.design.infinity.TerminalPanel
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.text.KeyboardOptions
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
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.PasswordVisualTransformation

class SetupActions(
    val onStart: () -> Unit,
    val onCreateOwner: (String, CharArray, CharArray) -> Unit,
    val onSaveKey: (ProviderKey, String) -> Unit,
    val onClearKey: (ProviderKey) -> Unit,
    val onContinue: () -> Unit,
    val onDismissNotice: () -> Unit,
    /** Pillar 1: passphrase and repeat; the caller asks where to save the file. */
    val onExport: (CharArray, CharArray) -> Unit = { _, _ -> },
    /** Pillar 1: the export's passphrase; the caller asks which file to open. */
    val onImport: (CharArray) -> Unit = { },
)

/**
 * First screen of the phone-only build: THANOS's own backend on this phone,
 * the owner account, and provider keys. Key values are typed here and never
 * shown again; the screen only knows which providers are configured.
 */
@Composable
fun EmbeddedSetupScreen(state: EmbeddedUiState, actions: SetupActions) {
    val c = Infinity.colors
    Column(
        Modifier.fillMaxSize().background(c.background).verticalScroll(rememberScrollState()).padding(Infinity.spacing.l),
        verticalArrangement = Arrangement.spacedBy(Infinity.spacing.m),
    ) {
        Text("THANOS on this phone", style = MaterialTheme.typography.headlineSmall, color = c.text)
        Text(
            "The backend, the research engines and the worker run inside this app. " +
                "Nothing needs a server or a computer. The network is used only for provider calls and data you ask for.",
            style = MaterialTheme.typography.bodySmall, color = c.textMuted,
        )
        state.notice?.let { NoticeRow(it, actions.onDismissNotice) }
        RuntimePanel(state, actions)
        OwnerPanel(state, actions)
        KeysPanel(state, actions)
        DataPanel(state.busy, actions)
        Button(
            onClick = actions.onContinue,
            enabled = state.ready,
            modifier = Modifier.fillMaxWidth().testTag("continue"),
        ) { Text(if (state.ready) "Open THANOS" else "Waiting for the backend and an owner") }
    }
}

@Composable
private fun NoticeRow(text: String, onDismiss: () -> Unit) {
    val c = Infinity.colors
    Row(Modifier.fillMaxWidth().background(c.panelRaised).padding(Infinity.spacing.s), verticalAlignment = Alignment.CenterVertically) {
        Text(text, color = c.text, style = MaterialTheme.typography.bodySmall, modifier = Modifier.weight(1f).testTag("notice"))
        TextButton(onClick = onDismiss) { Text("OK") }
    }
}

@Composable
private fun RuntimePanel(state: EmbeddedUiState, actions: SetupActions) {
    val c = Infinity.colors
    val r = state.runtime
    val (label, color) = when {
        state.busy && !r.running -> "starting" to c.amber
        r.running -> "running" to c.emerald
        r.state == "failed" -> "failed" to c.red
        else -> r.state to c.neutral
    }
    TerminalPanel(title = "Backend", accent = color) {
        StatusChip(label, color, Modifier.testTag("runtime-status"), pulsing = state.busy)
        if (r.running) FactRow("Address", "${r.host}:${r.port} (this phone only)")
        r.resources?.summary()?.takeIf { it.isNotEmpty() }?.let {
            Text(it, color = c.textMuted, style = MaterialTheme.typography.bodySmall, modifier = Modifier.testTag("runtime-resources"))
        }
        if (r.error.isNotBlank()) Text(r.error, color = c.red, style = MaterialTheme.typography.bodySmall, modifier = Modifier.testTag("runtime-error"))
        if (!r.running) {
            OutlinedButton(onClick = actions.onStart, enabled = !state.busy, modifier = Modifier.testTag("runtime-start")) {
                Text(if (r.state == "failed") "Try again" else "Start")
            }
        }
    }
}

@Composable
private fun OwnerPanel(state: EmbeddedUiState, actions: SetupActions) {
    val c = Infinity.colors
    TerminalPanel(title = "Owner account") {
        when (state.owner) {
            OwnerState.Present -> Text("An owner exists. Sign in with it in the app.", color = c.text, modifier = Modifier.testTag("owner-present"))
            OwnerState.Unknown -> Text("Not known until the backend starts.", color = c.textMuted)
            OwnerState.Missing -> OwnerForm(state.busy, actions.onCreateOwner)
        }
    }
}

@Composable
private fun OwnerForm(busy: Boolean, onCreate: (String, CharArray, CharArray) -> Unit) {
    var user by rememberSaveable { mutableStateOf("") }
    // Passwords are not saved across process death.
    var pass by remember { mutableStateOf("") }
    var again by remember { mutableStateOf("") }
    Column(verticalArrangement = Arrangement.spacedBy(Infinity.spacing.s), modifier = Modifier.testTag("owner-form")) {
        OutlinedTextField(user, { user = it }, label = { Text("Username") }, singleLine = true, modifier = Modifier.fillMaxWidth().testTag("owner-username"))
        OutlinedTextField(
            pass, { pass = it }, label = { Text("Password") }, singleLine = true,
            visualTransformation = PasswordVisualTransformation(),
            keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Password),
            modifier = Modifier.fillMaxWidth().testTag("owner-password"),
        )
        OutlinedTextField(
            again, { again = it }, label = { Text("Repeat password") }, singleLine = true,
            visualTransformation = PasswordVisualTransformation(),
            keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Password),
            modifier = Modifier.fillMaxWidth().testTag("owner-repeat"),
        )
        Button(
            onClick = {
                onCreate(user, pass.toCharArray(), again.toCharArray())
                pass = ""
                again = ""
            },
            enabled = !busy,
            modifier = Modifier.testTag("owner-create"),
        ) { Text("Create owner") }
    }
}

@Composable
private fun DataPanel(busy: Boolean, actions: SetupActions) {
    val c = Infinity.colors
    // Passphrases live only in memory and are cleared after each use.
    var pass by remember { mutableStateOf("") }
    var again by remember { mutableStateOf("") }
    var problem by remember { mutableStateOf<String?>(null) }
    TerminalPanel(title = "Your data") {
        Text(
            "Before you uninstall THANOS or move to another phone, export everything (research, data, the owner account) " +
                "to one encrypted file. Provider keys are not included: they never leave this phone's keystore.",
            style = MaterialTheme.typography.bodySmall, color = c.textMuted,
        )
        OutlinedTextField(
            pass, { pass = it; problem = null }, label = { Text("Passphrase (12+ characters)") }, singleLine = true,
            visualTransformation = PasswordVisualTransformation(),
            keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Password),
            modifier = Modifier.fillMaxWidth().testTag("data-passphrase"),
        )
        OutlinedTextField(
            again, { again = it; problem = null }, label = { Text("Repeat it (export only)") }, singleLine = true,
            visualTransformation = PasswordVisualTransformation(),
            keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Password),
            modifier = Modifier.fillMaxWidth().testTag("data-repeat"),
        )
        problem?.let { Text(it, color = c.red, style = MaterialTheme.typography.bodySmall, modifier = Modifier.testTag("data-problem")) }
        Row(horizontalArrangement = Arrangement.spacedBy(Infinity.spacing.s)) {
            OutlinedButton(
                onClick = {
                    val p = pass.toCharArray()
                    val r = again.toCharArray()
                    val why = checkPassphrase(p, r)
                    if (why != null) {
                        p.fill('\u0000'); r.fill('\u0000')
                        problem = why
                    } else {
                        actions.onExport(p, r)
                        pass = ""; again = ""
                    }
                },
                enabled = !busy,
                modifier = Modifier.testTag("data-export"),
            ) { Text("Export…") }
            OutlinedButton(
                onClick = {
                    if (pass.isEmpty()) {
                        problem = "Enter the export's passphrase"
                    } else {
                        actions.onImport(pass.toCharArray())
                        pass = ""; again = ""
                    }
                },
                enabled = !busy,
                modifier = Modifier.testTag("data-import"),
            ) { Text("Import…") }
        }
        Text(
            "Import replaces the data on this phone; the data it replaces is kept, not deleted.",
            style = MaterialTheme.typography.bodySmall, color = c.textMuted,
        )
    }
}

@Composable
private fun KeysPanel(state: EmbeddedUiState, actions: SetupActions) {
    val c = Infinity.colors
    TerminalPanel(title = "Provider keys") {
        Text(
            "Optional. Stored encrypted with a key that never leaves this phone's keystore, and passed only to the backend in this app.",
            style = MaterialTheme.typography.bodySmall, color = c.textMuted,
        )
        for (k in ProviderKey.entries) KeyRow(k, k in state.providers, state.busy, actions)
    }
}

@Composable
private fun KeyRow(key: ProviderKey, configured: Boolean, busy: Boolean, actions: SetupActions) {
    val c = Infinity.colors
    var value by remember { mutableStateOf("") }
    Column(Modifier.fillMaxWidth().testTag("key-${key.setting}"), verticalArrangement = Arrangement.spacedBy(Infinity.spacing.xs)) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Text(key.label, color = c.text, modifier = Modifier.weight(1f))
            StatusChip(if (configured) "configured" else "not set", if (configured) c.emerald else c.neutral)
        }
        key.hint?.let { Text(it, style = MaterialTheme.typography.bodySmall, color = c.textMuted) }
        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(Infinity.spacing.s)) {
            OutlinedTextField(
                value, { value = it }, singleLine = true, placeholder = { Text(if (configured) "replace key" else "paste key") },
                visualTransformation = PasswordVisualTransformation(),
                keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Password),
                modifier = Modifier.weight(1f).testTag("key-input-${key.setting}"),
            )
            TextButton(
                onClick = { actions.onSaveKey(key, value); value = "" },
                enabled = !busy && value.isNotBlank(),
                modifier = Modifier.testTag("key-save-${key.setting}"),
            ) { Text("Save") }
            if (configured) {
                TextButton(onClick = { actions.onClearKey(key) }, enabled = !busy, modifier = Modifier.testTag("key-clear-${key.setting}")) {
                    Text("Remove")
                }
            }
        }
    }
}

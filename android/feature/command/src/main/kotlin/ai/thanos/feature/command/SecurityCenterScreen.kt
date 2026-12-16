package ai.thanos.feature.command

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.ScrollableTabRow
import androidx.compose.material3.Tab
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.semantics.LiveRegionMode
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.liveRegion
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.ui.unit.dp

/** The sections the Phase 14 prompt lists, in its order. */
val SecuritySections = listOf(
    "A. Security Overview",
    "B. Active Sessions",
    "C. Users and Roles",
    "D. Permission Registry",
    "E. Agent Permissions",
    "F. Provider Security",
    "G. API Security Status",
    "H. MT5 Terminal Trust",
    "I. Trading Governance",
    "J. Kill Switches",
    "K. Audit Trail",
    "L. Security Incidents",
    "M. Worker Health",
    "N. Workflow Recovery",
    "O. Backup Status",
    "P. Configuration Integrity",
)

/** One row with the actions this identity may take on it (already filtered by permission). */
data class SecurityItem(val id: String, val line: String, val actions: List<String> = emptyList())

data class LoginForm(
    val username: String = "",
    val password: String = "",
    val code: String = "",
    val needsCode: Boolean = false,
    val busy: Boolean = false,
)

data class SecurityUiState(
    val section: String = SecuritySections.first(),
    // signed_out | loading | offline | error | partial | ready
    val view: String = "loading",
    val error: String? = null,
    val login: LoginForm = LoginForm(),
    val identity: String = "",
    val readOnly: Boolean = true,
    val overview: List<String> = emptyList(),
    val sessions: List<SecurityItem> = emptyList(),
    val users: List<SecurityItem> = emptyList(),
    val permissions: List<String> = emptyList(),
    val agents: List<String> = emptyList(),
    val providers: List<String> = emptyList(),
    val api: List<String> = emptyList(),
    val mt5: List<SecurityItem> = emptyList(),
    val trading: List<String> = emptyList(),
    val kill: List<String> = emptyList(),
    val killActions: List<String> = emptyList(),
    val audit: List<String> = emptyList(),
    val incidents: List<SecurityItem> = emptyList(),
    val workers: List<String> = emptyList(),
    val recovery: List<SecurityItem> = emptyList(),
    val runs: List<String> = emptyList(),
    val backups: List<SecurityItem> = emptyList(),
    val backupSummary: List<String> = emptyList(),
    val canCreateBackup: Boolean = false,
    val config: List<String> = emptyList(),
    val canBaseline: Boolean = false,
    val reason: String = "",
    val message: String = "",
)

class SecurityActions(
    val onSection: (String) -> Unit = {},
    val onRefresh: () -> Unit = {},
    val onLoginForm: (LoginForm) -> Unit = {},
    val onLogin: () -> Unit = {},
    val onLogout: () -> Unit = {},
    val onReason: (String) -> Unit = {},
    /** (section letter, item id, action) -> one backend call; the backend authorizes again. */
    val onAction: (String, String, String) -> Unit = { _, _, _ -> },
)

private val Warn = Color(0xFFB3261E)
private val Banner = Color(0xFFFFF3C4)
private val Mono = FontFamily.Monospace

/** Actions that change state need a written reason. */
private val NeedsReason = setOf("revoke", "engage global", "release global", "revoke key", "resolve", "disable", "enable")

@OptIn(ExperimentalLayoutApi::class)
@Composable
fun SecurityCenterScreen(state: SecurityUiState, actions: SecurityActions, localOwner: Boolean = false) {
    Column(
        modifier = Modifier.fillMaxSize().padding(16.dp).verticalScroll(rememberScrollState()),
        verticalArrangement = Arrangement.spacedBy(8.dp),
    ) {
        Text("Security & Governance Center", style = MaterialTheme.typography.headlineSmall, modifier = Modifier.semantics { heading() })
        Text(
            "Live trading is hard-disabled in this build. No control here can enable it.",
            fontWeight = FontWeight.Bold,
            modifier = Modifier.fillMaxWidth().background(Banner).padding(8.dp),
        )
        if (state.view == "signed_out") {
            // WP0: the embedded local owner has no sign-in form; the session is minted in-process.
            if (localOwner) {
                Text("The local owner session is starting. The backend mints it in this app; there is no sign-in form.", style = MaterialTheme.typography.bodySmall)
                OutlinedButton(onClick = actions.onRefresh) { Text("Retry") }
            } else {
                LoginSection(state, actions)
            }
            return@Column
        }
        Text(
            state.identity + if (state.readOnly) "  (read-only: no change controls are shown)" else "",
            style = MaterialTheme.typography.bodySmall,
        )
        ScrollableTabRow(selectedTabIndex = SecuritySections.indexOf(state.section).coerceAtLeast(0), edgePadding = 0.dp) {
            SecuritySections.forEach { name ->
                Tab(selected = name == state.section, onClick = { actions.onSection(name) }, text = { Text(name) })
            }
        }
        Notice(state)
        FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            OutlinedButton(onClick = actions.onRefresh) { Text("Refresh") }
            OutlinedButton(onClick = actions.onLogout) { Text("Sign out") }
        }
        if (state.message.isNotEmpty()) {
            Text(state.message, modifier = Modifier.semantics { liveRegion = LiveRegionMode.Polite })
        }
        if (state.view == "offline" || (state.view == "error" && state.overview.isEmpty())) return@Column
        val letter = state.section.take(1)
        when (letter) {
            "A" -> Lines(state.overview)
            "B" -> Items(letter, state.sessions, state, actions, "No session is listed.")
            "C" -> Items(letter, state.users, state, actions, "User administration needs identity:manage.")
            "D" -> Lines(state.permissions)
            "E" -> Lines(state.agents, "No agent policy is visible to this identity.")
            "F" -> Lines(state.providers)
            "G" -> Lines(state.api)
            "H" -> Items(letter, state.mt5, state, actions, "No MT5 bridge key has been issued. Keys are issued with the API, which shows the secret once.")
            "I" -> Lines(state.trading)
            "J" -> KillSection(state, actions)
            "K" -> Lines(state.audit, "The audit trail needs audit:read.")
            "L" -> Items(letter, state.incidents, state, actions, "No incident.")
            "M" -> Lines(state.workers)
            "N" -> {
                Items(letter, state.recovery, state, actions, "Recovery actions need recovery:read.")
                Text("Recent runs", style = MaterialTheme.typography.titleSmall)
                Lines(state.runs, "No recovery run yet.")
            }
            "O" -> {
                Lines(state.backupSummary)
                if (state.canCreateBackup) {
                    Button(onClick = { actions.onAction("O", "", "create") }) { Text("Create encrypted backup") }
                }
                Items(letter, state.backups, state, actions, "No backup.")
            }
            "P" -> {
                Lines(state.config)
                if (state.canBaseline) {
                    OutlinedButton(onClick = { actions.onAction("P", "", "baseline") }) { Text("Record current configuration as baseline") }
                }
            }
        }
    }
}

@Composable
private fun LoginSection(state: SecurityUiState, actions: SecurityActions) {
    val f = state.login
    Text("Sign in", style = MaterialTheme.typography.titleMedium, modifier = Modifier.semantics { heading() })
    OutlinedTextField(f.username, { actions.onLoginForm(f.copy(username = it)) }, label = { Text("Username") }, singleLine = true, modifier = Modifier.fillMaxWidth())
    OutlinedTextField(
        f.password,
        { actions.onLoginForm(f.copy(password = it)) },
        label = { Text("Password") },
        singleLine = true,
        visualTransformation = PasswordVisualTransformation(),
        keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Password),
        modifier = Modifier.fillMaxWidth(),
    )
    if (f.needsCode) {
        OutlinedTextField(
            f.code,
            { actions.onLoginForm(f.copy(code = it.take(32))) },
            label = { Text("Authenticator code or recovery code") },
            singleLine = true,
            keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Password),
            modifier = Modifier.fillMaxWidth(),
        )
    }
    Button(onClick = actions.onLogin, enabled = !f.busy && f.username.isNotBlank() && f.password.isNotEmpty()) {
        Text(if (f.busy) "Signing in" else "Sign in")
    }
    state.error?.let { Text(it, color = Warn, modifier = Modifier.semantics { liveRegion = LiveRegionMode.Polite }) }
    Text("The session token is kept encrypted with a key in the Android Keystore.", style = MaterialTheme.typography.bodySmall)
}

@Composable
private fun Notice(state: SecurityUiState) {
    val text = when (state.view) {
        "loading" -> "Loading security data"
        "offline" -> "Backend unreachable. Nothing is shown rather than a guess."
        "error" -> state.error ?: "The backend refused the request."
        "partial" -> "Some sections could not be loaded (missing permission or an error); what is shown is incomplete."
        else -> return
    }
    Text(text, color = if (state.view == "loading" || state.view == "partial") Color.Unspecified else Warn,
        modifier = Modifier.semantics { liveRegion = LiveRegionMode.Polite })
}

private fun alarming(line: String) =
    listOf("BROKEN", "ALERT", "ENGAGED", "LOCKED", "TAMPERED", "STOPPED", "CHANGED", "OPEN", "CRITICAL", "PLAINTEXT", "FAILED", "REVOKED")
        .any { line.contains(it) }

@Composable
private fun Lines(lines: List<String>, empty: String = "Nothing to show.") {
    if (lines.isEmpty()) {
        Text(empty)
        return
    }
    lines.forEach { Text(it, fontFamily = Mono, style = MaterialTheme.typography.bodySmall, color = if (alarming(it)) Warn else Color.Unspecified) }
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun Items(section: String, items: List<SecurityItem>, state: SecurityUiState, actions: SecurityActions, empty: String) {
    if (items.isEmpty()) {
        Text(empty)
        return
    }
    if (items.any { it.actions.any { a -> a in NeedsReason } }) ReasonField(state, actions)
    items.forEach { item ->
        Text(item.line, fontFamily = Mono, style = MaterialTheme.typography.bodySmall, color = if (alarming(item.line)) Warn else Color.Unspecified)
        if (item.actions.isNotEmpty()) {
            FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                item.actions.forEach { action ->
                    val ready = action !in NeedsReason || state.reason.trim().length >= 5
                    OutlinedButton(
                        onClick = { actions.onAction(section, item.id, action) },
                        enabled = ready,
                        modifier = Modifier.semantics { contentDescription = "$action ${item.id.take(12)}" },
                    ) { Text(action.replaceFirstChar { it.uppercase() }) }
                }
            }
        }
    }
}

@Composable
private fun ReasonField(state: SecurityUiState, actions: SecurityActions) {
    OutlinedTextField(
        value = state.reason,
        onValueChange = { actions.onReason(it.take(500)) },
        label = { Text("Reason (required for changes, at least 5 characters, audited)") },
        modifier = Modifier.fillMaxWidth(),
    )
}

@Composable
private fun KillSection(state: SecurityUiState, actions: SecurityActions) {
    Lines(state.kill)
    if (state.killActions.isEmpty()) {
        Text("Kill-switch controls need governance:kill (engage) or governance:manage (release).", style = MaterialTheme.typography.bodySmall)
        return
    }
    ReasonField(state, actions)
    val ready = state.reason.trim().length >= 5
    state.killActions.forEach { action ->
        Button(
            onClick = { actions.onAction("J", "global", action) },
            enabled = ready,
            modifier = Modifier.semantics { contentDescription = "${action.replaceFirstChar { it.uppercase() }} agent kill switch" },
        ) { Text(action.replaceFirstChar { it.uppercase() } + " agent kill switch") }
    }
    Text("The trading kill switch is in the Trading Center (R. Alerts and Kill Switch).", style = MaterialTheme.typography.bodySmall)
}

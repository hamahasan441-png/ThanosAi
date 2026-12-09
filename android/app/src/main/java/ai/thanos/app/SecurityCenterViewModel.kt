package ai.thanos.app

import ai.thanos.core.network.AgentKillDto
import ai.thanos.core.network.LoginRequestDto
import ai.thanos.core.network.MeDto
import ai.thanos.core.network.NoteDto
import ai.thanos.core.network.ReasonDto
import ai.thanos.core.network.RetrofitSecurityApiFactory
import ai.thanos.core.network.RoleChangeDto
import ai.thanos.core.network.SecurityPermissions
import ai.thanos.core.network.StatusChangeDto
import ai.thanos.core.network.agentLine
import ai.thanos.core.network.apiSecurityLines
import ai.thanos.core.network.auditLine
import ai.thanos.core.network.backupLines
import ai.thanos.core.network.canDo
import ai.thanos.core.network.configLines
import ai.thanos.core.network.incidentActions
import ai.thanos.core.network.httpStatus
import ai.thanos.core.network.incidentLine
import ai.thanos.core.network.isReadOnly
import ai.thanos.core.network.loginErrorMessage
import ai.thanos.core.network.mt5KeyLine
import ai.thanos.core.network.permissionLines
import ai.thanos.core.network.providerLines
import ai.thanos.core.network.recoveryActionLine
import ai.thanos.core.network.recoveryHealthLines
import ai.thanos.core.network.recoveryRunLine
import ai.thanos.core.network.routeLine
import ai.thanos.core.network.securityOverviewLines
import ai.thanos.core.network.sessionLine
import ai.thanos.core.network.tradingGovernanceLines
import ai.thanos.core.network.userLine
import ai.thanos.core.network.workflowErrorMessage
import ai.thanos.feature.command.LoginForm
import ai.thanos.feature.command.SecurityItem
import ai.thanos.feature.command.SecuritySections
import ai.thanos.feature.command.SecurityUiState
import android.os.Build
import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import dagger.hilt.android.lifecycle.HiltViewModel
import java.io.IOException
import javax.inject.Inject
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.launch

private val ROLES = listOf("observer", "researcher", "operator", "administrator")

@HiltViewModel
class SecurityCenterViewModel @Inject constructor(private val tokens: KeystoreTokenStore) : ViewModel() {
    private val api = RetrofitSecurityApiFactory().create(BuildConfig.API_BASE_URL)
    private val _state = MutableStateFlow(SecurityUiState())
    val state: StateFlow<SecurityUiState> = _state.asStateFlow()
    private var me: MeDto? = null

    init {
        refresh()
    }

    private fun update(change: (SecurityUiState) -> SecurityUiState) {
        _state.value = change(_state.value)
    }

    fun onSection(name: String) {
        if (name in SecuritySections) update { it.copy(section = name, message = "") }
    }

    fun onLoginForm(form: LoginForm) = update { it.copy(login = form, error = null) }

    fun onReason(reason: String) = update { it.copy(reason = reason) }

    fun login() {
        val f = _state.value.login
        viewModelScope.launch {
            update { it.copy(login = f.copy(busy = true), error = null) }
            val code = f.code.trim()
            try {
                val out = api.login(
                    LoginRequestDto(
                        username = f.username.trim(),
                        password = f.password,
                        totp = code.takeIf { it.length == 6 && it.all(Char::isDigit) },
                        recoveryCode = code.takeIf { it.isNotEmpty() && !(it.length == 6 && it.all(Char::isDigit)) },
                        device = Build.MODEL.take(100),
                    ),
                )
                tokens.save(out.token)
                // The password leaves memory with the form.
                update { it.copy(login = LoginForm()) }
                refresh()
            } catch (error: Exception) {
                val errCode = errorCode(error)
                update {
                    it.copy(
                        login = f.copy(password = if (errCode == "mfa_required") f.password else "", busy = false, needsCode = f.needsCode || errCode == "mfa_required"),
                        error = if (error is IOException) "Backend unreachable." else loginErrorMessage(errCode),
                    )
                }
            }
        }
    }

    fun logout() {
        viewModelScope.launch {
            runCatching { api.logout() }
            tokens.clear()
            me = null
            update { SecurityUiState(view = "signed_out") }
        }
    }

    fun refresh() {
        if (tokens.token() == null) {
            update { it.copy(view = "signed_out") }
            return
        }
        viewModelScope.launch {
            update { it.copy(view = "loading", error = null) }
            val who = try {
                api.me()
            } catch (error: Exception) {
                if (httpStatus(error) == 401) {
                    tokens.clear()
                    update { SecurityUiState(view = "signed_out", error = "Session ended. Sign in again.") }
                } else {
                    update { it.copy(view = if (error is IOException) "offline" else "error", error = describe(error)) }
                }
                return@launch
            }
            me = who
            var failed = 0
            suspend fun <T> load(block: suspend () -> T): T? = try {
                block()
            } catch (error: Exception) {
                failed++
                null
            }
            val can = { p: String -> canDo(who, p) }
            val overview = load { api.overview() }
            val sessions = load { api.sessions() }
            val users = if (can(SecurityPermissions.MANAGE_USERS)) load { api.users() } else null
            val roles = load { api.roles() }
            val agents = load { api.agents() }
            val providers = load { api.providers() }
            val routes = load { api.routes() }
            val keys = load { api.mt5Keys() }
            val trading = load { api.tradingGovernance() }
            val audit = load { api.audit() }
            val verify = load { api.verifyAudit() }
            val incidents = load { api.incidents() }
            val workers = load { api.workers() }
            val actions = load { api.recoveryActions() }
            val runs = load { api.recoveryRuns() }
            val health = load { api.recoveryHealth() }
            val backups = load { api.backups() }
            val config = load { api.config() }
            val reason = _state.value.reason
            update {
                it.copy(
                    view = if (failed > 0) "partial" else "ready",
                    identity = "${who.name} (${who.role ?: who.kind})" + if (who.mfa) ", MFA" else ", no MFA",
                    readOnly = isReadOnly(who),
                    overview = overview?.let(::securityOverviewLines) ?: emptyList(),
                    sessions = sessions?.sessions?.map { s ->
                        SecurityItem(s.id, sessionLine(s, who.sessionId), if (s.state == "active") listOf("revoke") else emptyList())
                    } ?: emptyList(),
                    users = users?.users?.map { u ->
                        val acts = buildList {
                            add(if (u.status == "active") "disable" else "enable")
                            ROLES.filter { r -> r != u.role }.forEach { r -> add("role $r") }
                        }
                        SecurityItem(u.id, userLine(u), if (u.role == "owner") emptyList() else acts)
                    } ?: emptyList(),
                    permissions = roles?.let(::permissionLines) ?: emptyList(),
                    agents = agents?.agents?.map(::agentLine) ?: emptyList(),
                    providers = providers?.let(::providerLines) ?: emptyList(),
                    api = routes?.routes?.let { r -> apiSecurityLines(r) + r.map(::routeLine) } ?: emptyList(),
                    mt5 = keys?.keys?.map { k ->
                        SecurityItem(k.kid, mt5KeyLine(k), if (k.state == "active" && can(SecurityPermissions.MT5_KEYS)) listOf("revoke key") else emptyList())
                    } ?: emptyList(),
                    trading = trading?.let(::tradingGovernanceLines) ?: emptyList(),
                    kill = agents?.kill?.let { k ->
                        listOf(
                            if (k.globalEngaged) "AGENT KILL SWITCH ENGAGED (global)" else "Agent kill switch released (global)",
                            if (k.agentsEngaged.isEmpty()) "No agent stopped individually" else "Agents STOPPED: ${k.agentsEngaged.joinToString()}",
                        )
                    } ?: emptyList(),
                    killActions = agents?.kill?.let { k ->
                        when {
                            !k.globalEngaged && can(SecurityPermissions.AGENT_KILL) -> listOf("engage global")
                            k.globalEngaged && can(SecurityPermissions.AGENT_RELEASE) -> listOf("release global")
                            else -> emptyList()
                        }
                    } ?: emptyList(),
                    audit = buildList {
                        verify?.let { v -> add(if (v.intact) "Audit chain intact: ${v.records} records" else "AUDIT CHAIN BROKEN: ${v.problems.size} problems") }
                        audit?.records?.asReversed()?.forEach { r -> add(auditLine(r)) }
                    },
                    incidents = incidents?.incidents?.map { i ->
                        SecurityItem(i.id, incidentLine(i), if (can(SecurityPermissions.INCIDENTS)) incidentActions(i) else emptyList())
                    } ?: emptyList(),
                    workers = buildList {
                        workers?.let { w -> add("Workers: ${w.status} (${w.workers.size} reporting)") }
                        health?.let { h -> addAll(recoveryHealthLines(h)) }
                    },
                    recovery = actions?.actions?.map { a ->
                        SecurityItem(a.id, recoveryActionLine(a), if (can(a.permission)) listOf("run") else emptyList())
                    } ?: emptyList(),
                    runs = runs?.runs?.map(::recoveryRunLine) ?: emptyList(),
                    backupSummary = backups?.let(::backupLines)?.take(1) ?: emptyList(),
                    backups = backups?.backups?.map { b ->
                        val line = backupLines(backups.copy(backups = listOf(b))).last()
                        SecurityItem(b.id, line, if (can(SecurityPermissions.BACKUP) && b.status in setOf("verified", "restore_tested")) listOf("restore test") else emptyList())
                    } ?: emptyList(),
                    canCreateBackup = can(SecurityPermissions.BACKUP) && backups?.status != "not_configured",
                    config = config?.let(::configLines) ?: emptyList(),
                    canBaseline = can(SecurityPermissions.CONFIG_BASELINE),
                    reason = reason,
                    error = null,
                )
            }
        }
    }

    /** One backend call per action. The backend authorizes it again and audits it. */
    fun act(section: String, id: String, action: String) {
        val reason = _state.value.reason.trim()
        viewModelScope.launch {
            try {
                when (section to action) {
                    "B" to "revoke" -> {
                        api.revokeSession(id, ReasonDto(reason))
                        if (id == me?.sessionId) {
                            tokens.clear()
                            update { SecurityUiState(view = "signed_out") }
                            return@launch
                        }
                    }
                    "C" to "disable", "C" to "enable" ->
                        api.setStatus(id, StatusChangeDto(if (action == "disable") "disabled" else "active"))
                    "H" to "revoke key" -> api.revokeMt5Key(id, ReasonDto(reason))
                    "J" to "engage global", "J" to "release global" ->
                        api.agentKill(AgentKillDto(scope = "global", engaged = action == "engage global", reason = reason))
                    "N" to "run" -> api.runRecovery(id)
                    "O" to "create" -> api.createBackup()
                    "O" to "restore test" -> api.restoreTest(id)
                    "P" to "baseline" -> api.snapshotConfig()
                    else -> when {
                        section == "C" && action.startsWith("role ") -> api.setRole(id, RoleChangeDto(action.removePrefix("role ")))
                        section == "L" -> api.incidentAction(id, action, NoteDto(reason))
                        else -> return@launch
                    }
                }
                update { it.copy(message = "Done: $action", reason = "") }
                refresh()
            } catch (error: Exception) {
                if (httpStatus(error) == 401) {
                    tokens.clear()
                    update { SecurityUiState(view = "signed_out", error = "Session ended. Sign in again.") }
                    return@launch
                }
                update { it.copy(message = "Refused: ${describe(error)}") }
            }
        }
    }

    private fun errorCode(error: Exception): String =
        workflowErrorMessage(error)?.substringBefore(":")?.trim().orEmpty().ifEmpty { "unknown" }

    private fun describe(error: Exception): String =
        if (error is IOException) "backend unreachable" else workflowErrorMessage(error) ?: (error.message ?: "error")
}

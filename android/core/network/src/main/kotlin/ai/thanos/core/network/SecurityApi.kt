package ai.thanos.core.network

import java.time.Duration
import java.time.Instant
import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import okhttp3.MediaType.Companion.toMediaType
import retrofit2.Retrofit
import retrofit2.converter.kotlinx.serialization.asConverterFactory
import retrofit2.http.Body
import retrofit2.http.GET
import retrofit2.http.POST
import retrofit2.http.Path
import retrofit2.http.Query

// ------------------------------------------------------------------ DTOs
// Field names follow /api/v1/identity, /security, /audit, /incidents,
// /governance and /recovery (Phase 14). No DTO here carries a password hash,
// a key or a token except LoginResultDto.token, which goes straight to the
// Keystore-backed store and is never displayed or logged.

@Serializable
data class LoginRequestDto(
    val username: String,
    val password: String,
    val totp: String? = null,
    @SerialName("recovery_code") val recoveryCode: String? = null,
    val device: String = "",
    val client: String = "android",
)

@Serializable
data class UserDto(
    val id: String = "",
    val username: String = "",
    @SerialName("display_name") val displayName: String = "",
    val role: String = "",
    val status: String = "",
    @SerialName("mfa_enabled") val mfaEnabled: Boolean = false,
    val locked: Boolean = false,
    @SerialName("failed_logins") val failedLogins: Int = 0,
)

@Serializable
data class LoginResultDto(
    val token: String = "",
    @SerialName("session_id") val sessionId: String = "",
    @SerialName("expires_at") val expiresAt: Double = 0.0,
    @SerialName("idle_timeout_s") val idleTimeoutS: Double = 0.0,
    val user: UserDto = UserDto(),
)

@Serializable
data class MeDto(
    val id: String = "",
    val kind: String = "",
    val name: String = "",
    val role: String? = null,
    val permissions: List<String> = emptyList(),
    @SerialName("session_id") val sessionId: String? = null,
    val mfa: Boolean = false,
    @SerialName("recovery_codes_left") val recoveryCodesLeft: Int = 0,
)

@Serializable
data class SessionDto(
    val id: String = "",
    @SerialName("user_id") val userId: String = "",
    val device: String = "",
    val client: String = "",
    val mfa: Boolean = false,
    @SerialName("created_at") val createdAt: Double = 0.0,
    @SerialName("last_seen_at") val lastSeenAt: Double = 0.0,
    @SerialName("expires_at") val expiresAt: Double = 0.0,
    val state: String = "",
)

@Serializable
data class SessionsDto(val sessions: List<SessionDto> = emptyList())

@Serializable
data class UsersDto(val users: List<UserDto> = emptyList())

@Serializable
data class RolesDto(
    val roles: Map<String, List<String>> = emptyMap(),
    val permissions: Map<String, String> = emptyMap(),
)

@Serializable
data class AuditStateDto(
    val intact: Boolean = false,
    val records: Int = 0,
    val head: String = "",
    val problems: List<JsonElement> = emptyList(),
    @SerialName("verified_at") val verifiedAt: Double? = null,
)

@Serializable
data class DetectorDto(
    val kind: String = "",
    val severity: String = "",
    val threshold: Int = 0,
    @SerialName("window_s") val windowS: Double = 0.0,
    val title: String = "",
)

@Serializable
data class IncidentSummaryDto(
    @SerialName("open_incidents") val openIncidents: Int = 0,
    @SerialName("by_severity") val bySeverity: Map<String, Int> = emptyMap(),
    @SerialName("events_24h") val events24h: Int = 0,
    @SerialName("auth_failures_24h") val authFailures24h: Int = 0,
    val detectors: List<DetectorDto> = emptyList(),
)

@Serializable
data class AgentKillStateDto(
    @SerialName("global_engaged") val globalEngaged: Boolean = false,
    @SerialName("agents_engaged") val agentsEngaged: List<String> = emptyList(),
)

@Serializable
data class SecurityOverviewDto(
    @SerialName("auth_mode") val authMode: String = "",
    val environment: String = "",
    @SerialName("live_trading") val liveTrading: String = "",
    @SerialName("encryption_keys") val encryptionKeys: String = "",
    val users: Int = 0,
    @SerialName("users_mfa") val usersMfa: Int = 0,
    @SerialName("active_sessions") val activeSessions: Int = 0,
    val audit: AuditStateDto = AuditStateDto(),
    val incidents: IncidentSummaryDto = IncidentSummaryDto(),
    @SerialName("agent_kill") val agentKill: AgentKillStateDto = AgentKillStateDto(),
)

@Serializable
data class RouteDto(
    val method: String = "",
    val path: String = "",
    val auth: String = "",
    val permission: String? = null,
    val mutation: String = "",
    val rate: String = "",
    val audit: Boolean = false,
    @SerialName("idempotency_required") val idempotencyRequired: Boolean = false,
)

@Serializable
data class RoutesDto(val routes: List<RouteDto> = emptyList())

@Serializable
data class ProviderSecDto(
    val id: String = "",
    val configured: Boolean = false,
    @SerialName("live_tested") val liveTested: Boolean = false,
)

@Serializable
data class BreakerDto(
    val name: String = "",
    val state: String = "",
    @SerialName("consecutive_failures") val failures: Int = 0,
)

@Serializable
data class ProvidersSecDto(
    val providers: List<ProviderSecDto> = emptyList(),
    @SerialName("circuit_breakers") val breakers: List<BreakerDto> = emptyList(),
    @SerialName("outbound_redaction") val outboundRedaction: String = "",
    @SerialName("tool_proposals") val toolProposals: String = "",
)

@Serializable
data class WorkersDto(val status: String = "", val workers: List<JsonObject> = emptyList())

@Serializable
data class Mt5KeyDto(
    val kid: String = "",
    @SerialName("terminal_id") val terminalId: String = "",
    @SerialName("expires_at") val expiresAt: Double = 0.0,
    @SerialName("last_used_at") val lastUsedAt: Double? = null,
    val state: String = "",
)

@Serializable
data class Mt5KeysDto(
    val configured: Boolean = false,
    @SerialName("window_s") val windowS: Double = 0.0,
    val keys: List<Mt5KeyDto> = emptyList(),
)

@Serializable
data class AuditRecordDto(
    val seq: Long = 0,
    val at: Double = 0.0,
    val actor: String = "",
    @SerialName("actor_type") val actorType: String = "",
    val action: String = "",
    val decision: String = "",
    val reason: String = "",
)

@Serializable
data class AuditRecordsDto(val records: List<AuditRecordDto> = emptyList())

@Serializable
data class IncidentDto(
    val id: String = "",
    val kind: String = "",
    val severity: String = "",
    val status: String = "",
    val title: String = "",
    val count: Int = 0,
    @SerialName("last_at") val lastAt: Double = 0.0,
)

@Serializable
data class IncidentsDto(val incidents: List<IncidentDto> = emptyList())

@Serializable
data class AgentPolicyDto(
    @SerialName("agent_id") val agentId: String = "",
    val kind: String = "",
    val operations: List<String> = emptyList(),
    val network: String = "",
    val access: String = "",
    @SerialName("calls_per_day") val callsPerDay: Int = 0,
    @SerialName("policy_version") val policyVersion: Int = 0,
    @SerialName("policy_tampered") val policyTampered: Boolean = false,
    val killed: Boolean = false,
)

@Serializable
data class AgentsDto(val agents: List<AgentPolicyDto> = emptyList(), val kill: AgentKillStateDto = AgentKillStateDto())

@Serializable
data class TradingGovernanceDto(
    val status: String = "",
    @SerialName("live_trading") val liveTrading: String = "",
    @SerialName("order_path") val orderPath: String = "",
    val mode: String = "",
    val journal: JsonObject? = null,
    val checks: List<String> = emptyList(),
)

@Serializable
data class RecoveryActionDto(
    val id: String = "",
    val description: String = "",
    val permission: String = "",
    @SerialName("max_per_hour") val maxPerHour: Int = 0,
    val effects: List<String> = emptyList(),
    @SerialName("automatic_every_s") val automaticEveryS: Double? = null,
)

@Serializable
data class RecoveryActionsDto(val actions: List<RecoveryActionDto> = emptyList())

@Serializable
data class RecoveryRunDto(
    val id: String = "",
    val action: String = "",
    val status: String = "",
    val actor: String = "",
    @SerialName("started_at") val startedAt: Double = 0.0,
)

@Serializable
data class RecoveryRunsDto(val runs: List<RecoveryRunDto> = emptyList())

@Serializable
data class RecoveryHealthDto(
    val workflows: String = "",
    @SerialName("dead_letters") val deadLetters: Int? = null,
    @SerialName("circuit_breakers") val breakers: List<BreakerDto> = emptyList(),
)

@Serializable
data class BackupDto(
    val id: String = "",
    @SerialName("created_at") val createdAt: Double = 0.0,
    val size: Long = 0,
    val encrypted: Boolean = false,
    val status: String = "",
    @SerialName("verified_at") val verifiedAt: Double? = null,
    @SerialName("restore_tested_at") val restoreTestedAt: Double? = null,
)

@Serializable
data class BackupsDto(
    val status: String = "",
    val missing: List<String> = emptyList(),
    @SerialName("latest_verified_at") val latestVerifiedAt: Double? = null,
    @SerialName("latest_restore_test_at") val latestRestoreTestAt: Double? = null,
    val backups: List<BackupDto> = emptyList(),
)

@Serializable
data class ConfigIntegrityDto(
    @SerialName("current_hash") val currentHash: String = "",
    val baseline: JsonObject? = null,
    @SerialName("matches_baseline") val matchesBaseline: Boolean = false,
    @SerialName("changed_fields") val changedFields: List<String> = emptyList(),
)

@Serializable
data class ReasonDto(val reason: String)

@Serializable
data class RoleChangeDto(val role: String)

@Serializable
data class StatusChangeDto(val status: String)

@Serializable
data class NoteDto(val note: String = "")

@Serializable
data class AgentKillDto(val scope: String, val target: String = "*", val engaged: Boolean, val reason: String)

@Serializable
class EmptyDto

// ------------------------------------------------------------------ API
interface SecurityApi {
    @POST("identity/login") suspend fun login(@Body body: LoginRequestDto): LoginResultDto
    @POST("identity/logout") suspend fun logout(@Body body: EmptyDto = EmptyDto())
    @GET("identity/me") suspend fun me(): MeDto
    @GET("identity/sessions") suspend fun sessions(@Query("all_users") all: Boolean = false): SessionsDto
    @POST("identity/sessions/{id}/revoke") suspend fun revokeSession(@Path("id") id: String, @Body body: ReasonDto)
    @GET("identity/users") suspend fun users(): UsersDto
    @GET("identity/roles") suspend fun roles(): RolesDto
    @POST("identity/users/{id}/role") suspend fun setRole(@Path("id") id: String, @Body body: RoleChangeDto)
    @POST("identity/users/{id}/status") suspend fun setStatus(@Path("id") id: String, @Body body: StatusChangeDto)
    @GET("security/overview") suspend fun overview(): SecurityOverviewDto
    @GET("security/routes") suspend fun routes(): RoutesDto
    @GET("security/providers") suspend fun providers(): ProvidersSecDto
    @GET("security/workers") suspend fun workers(): WorkersDto
    @GET("security/config") suspend fun config(): ConfigIntegrityDto
    @POST("security/config/snapshot") suspend fun snapshotConfig(@Body body: EmptyDto = EmptyDto())
    @GET("security/mt5/keys") suspend fun mt5Keys(): Mt5KeysDto
    @POST("security/mt5/keys/{kid}/revoke") suspend fun revokeMt5Key(@Path("kid") kid: String, @Body body: ReasonDto)
    @GET("audit") suspend fun audit(@Query("limit") limit: Int = 100): AuditRecordsDto
    @GET("audit/verify") suspend fun verifyAudit(): AuditStateDto
    @GET("incidents") suspend fun incidents(): IncidentsDto
    @POST("incidents/{id}/{action}") suspend fun incidentAction(
        @Path("id") id: String,
        @Path("action") action: String,
        @Body body: NoteDto,
    )
    @GET("governance/agents") suspend fun agents(): AgentsDto
    @POST("governance/kill") suspend fun agentKill(@Body body: AgentKillDto)
    @GET("governance/trading") suspend fun tradingGovernance(): TradingGovernanceDto
    @GET("recovery/actions") suspend fun recoveryActions(): RecoveryActionsDto
    @GET("recovery/runs") suspend fun recoveryRuns(): RecoveryRunsDto
    @POST("recovery/actions/{id}/run") suspend fun runRecovery(@Path("id") id: String, @Body body: EmptyDto = EmptyDto())
    @GET("recovery/health") suspend fun recoveryHealth(): RecoveryHealthDto
    @GET("recovery/backups") suspend fun backups(): BackupsDto
    @POST("recovery/backups") suspend fun createBackup(@Body body: EmptyDto = EmptyDto())
    @POST("recovery/backups/{id}/restore-test") suspend fun restoreTest(@Path("id") id: String, @Body body: EmptyDto = EmptyDto())
}

class RetrofitSecurityApiFactory {
    fun create(baseUrl: String): SecurityApi {
        val client = secureClientBuilder()
            .callTimeout(Duration.ofSeconds(60))
            .build()
        val normalized = if (baseUrl.endsWith("/")) baseUrl else "$baseUrl/"
        validateBaseUrl(normalized)
        val retrofit = Retrofit.Builder()
            .baseUrl(normalized)
            .client(client)
            .addConverterFactory(discoveryJson.asConverterFactory("application/json".toMediaType()))
            .build()
        return retrofit.create(SecurityApi::class.java)
    }
}

// ------------------------------------------------------------------ permissions
/**
 * The permission each Security Center action needs. The screen shows an
 * action only when /identity/me lists the permission; the backend checks
 * again on every call, so hiding a control is convenience, not enforcement.
 */
object SecurityPermissions {
    const val REVOKE_OWN_SESSION = "self"
    const val MANAGE_USERS = "identity:manage"
    const val AGENT_KILL = "governance:kill"
    const val AGENT_RELEASE = "governance:manage"
    const val MT5_KEYS = "trading:mt5_admin"
    const val INCIDENTS = "incidents:manage"
    const val RECOVERY = "recovery:run"
    const val BACKUP = "backup:run"
    const val CONFIG_BASELINE = "security:admin"
}

fun canDo(me: MeDto?, permission: String): Boolean =
    me != null && (permission == "self" || permission in me.permissions)

/** True when the identity holds no permission beyond reading. */
fun isReadOnly(me: MeDto?): Boolean = me == null || me.permissions.all { it.endsWith(":read") }

// ------------------------------------------------------------------ display
private fun at(epoch: Double?): String =
    if (epoch == null || epoch <= 0.0) "never" else Instant.ofEpochMilli((epoch * 1000).toLong()).toString().take(19) + "Z"

fun securityOverviewLines(o: SecurityOverviewDto): List<String> = buildList {
    add("Live trading: ${o.liveTrading.ifEmpty { "unknown" }.uppercase().replace('_', ' ')}")
    add("Authentication: ${o.authMode.ifEmpty { "unknown" }} (${o.environment.ifEmpty { "?" }})")
    add("Encryption keys: ${o.encryptionKeys.ifEmpty { "unknown" }}")
    add("Users: ${o.users} (${o.usersMfa} with MFA); active sessions: ${o.activeSessions}")
    add(
        if (o.audit.intact) "Audit chain intact (${o.audit.records} records)"
        else "AUDIT CHAIN BROKEN (${o.audit.problems.size} problems)",
    )
    val open = o.incidents.openIncidents
    add(if (open == 0) "No open incidents" else "ALERT: $open open incidents")
    o.incidents.bySeverity.filter { it.value > 0 }.forEach { (k, v) -> add("  $k: $v") }
    add("Auth failures (24 h): ${o.incidents.authFailures24h}")
    if (o.agentKill.globalEngaged) add("AGENT KILL SWITCH ENGAGED (global)")
    if (o.agentKill.agentsEngaged.isNotEmpty()) add("Agents stopped: ${o.agentKill.agentsEngaged.joinToString()}")
}

fun sessionLine(s: SessionDto, current: String?): String =
    "${if (s.id == current) "* " else ""}${s.device.ifEmpty { "unknown device" }} (${s.client.ifEmpty { "-" }}) " +
        "${s.state.uppercase()} last seen ${at(s.lastSeenAt)} expires ${at(s.expiresAt)}" + if (s.mfa) " MFA" else ""

fun userLine(u: UserDto): String =
    "${u.username} [${u.role}] ${u.status}" + (if (u.mfaEnabled) " MFA" else " no-MFA") +
        (if (u.locked) " LOCKED" else "") + (if (u.failedLogins > 0) " failed=${u.failedLogins}" else "")

fun permissionLines(r: RolesDto): List<String> = buildList {
    r.roles.forEach { (role, perms) -> add("$role: ${perms.size} permissions") }
    r.permissions.forEach { (p, d) -> add("$p - $d") }
}

fun routeLine(r: RouteDto): String =
    "${r.method} ${r.path} -> ${if (r.auth == "authenticated") r.permission ?: "?" else r.auth}" +
        (if (r.idempotencyRequired) " [idempotency]" else "") + (if (r.audit) " [audit]" else "")

fun agentLine(a: AgentPolicyDto): String =
    "${a.agentId} (${a.kind}) v${a.policyVersion} ops=${a.operations.size} net=${a.network} " +
        "${a.callsPerDay}/day" + (if (a.killed) " STOPPED" else "") + (if (a.policyTampered) " POLICY TAMPERED" else "")

fun providerLines(p: ProvidersSecDto): List<String> = buildList {
    add("Outbound redaction: ${p.outboundRedaction.ifEmpty { "unknown" }}")
    add("Tool proposals: ${p.toolProposals}")
    p.providers.forEach {
        add("${it.id}: ${if (it.configured) "configured" else "not configured"}" + if (it.liveTested) ", live-tested" else ", not live-tested")
    }
    p.breakers.forEach { add("Breaker ${it.name}: ${it.state.uppercase()} (${it.failures} failures)") }
    if (p.breakers.isEmpty()) add("No circuit breaker has tripped or been created yet.")
}

fun apiSecurityLines(routes: List<RouteDto>): List<String> = buildList {
    val public = routes.filter { it.auth == "public" }
    add("Routes with a policy: ${routes.size}")
    add("Public: ${public.size} (${public.joinToString { it.path }})")
    add("Need an Idempotency-Key: ${routes.count { it.idempotencyRequired }}")
    add("Audited: ${routes.count { it.audit }}")
}

fun mt5KeyLine(k: Mt5KeyDto): String =
    "${k.kid} -> ${k.terminalId} ${k.state.uppercase()} expires ${at(k.expiresAt)} last used ${at(k.lastUsedAt)}"

fun tradingGovernanceLines(t: TradingGovernanceDto): List<String> = buildList {
    add("Live trading: ${t.liveTrading.ifEmpty { "hard_disabled" }.uppercase().replace('_', ' ')}")
    add("Order path: ${t.orderPath.ifEmpty { "none" }}; mode: ${t.mode.ifEmpty { "paper_only" }}")
    val intact = (t.journal?.get("intact") as? JsonPrimitive)?.content
    add(if (intact == "false") "TRADING JOURNAL BROKEN" else "Trading journal intact")
    add("Independent checks before every paper start and step:")
    t.checks.forEach { add("  $it") }
}

fun auditLine(r: AuditRecordDto): String =
    "#${r.seq} ${at(r.at)} ${r.actorType}:${r.actor.takeLast(12)} ${r.action} ${r.decision.uppercase()}" +
        if (r.reason.isNotEmpty()) " (${r.reason})" else ""

fun incidentLine(i: IncidentDto): String =
    "[${i.severity.uppercase()}] ${i.status.uppercase()} ${i.title} x${i.count} last ${at(i.lastAt)}"

/** Valid next steps for an incident, matching the backend's transitions. */
fun incidentActions(i: IncidentDto): List<String> = when (i.status) {
    "open" -> listOf("acknowledge", "escalate", "resolve")
    "acknowledged" -> listOf("escalate", "resolve")
    "escalated" -> listOf("resolve")
    else -> emptyList()
}

fun recoveryActionLine(a: RecoveryActionDto): String =
    "${a.id}: ${a.description.take(80)} (max ${a.maxPerHour}/h" +
        (a.automaticEveryS?.let { ", automatic every ${it.toLong()} s" } ?: "") + ")"

fun recoveryRunLine(r: RecoveryRunDto): String =
    "${at(r.startedAt)} ${r.action} ${r.status.uppercase().replace('_', ' ')} by ${r.actor.takeLast(16)}"

fun recoveryHealthLines(h: RecoveryHealthDto): List<String> = buildList {
    add("Workflows: ${h.workflows.ifEmpty { "unknown" }}")
    h.deadLetters?.let { add("Dead letters: $it") }
    h.breakers.forEach { add("Breaker ${it.name}: ${it.state.uppercase()}") }
}

fun backupLines(b: BackupsDto): List<String> = buildList {
    when (b.status) {
        "not_configured" -> add("Backups not configured: missing ${b.missing.joinToString()}")
        "no_verified_backup" -> add("ALERT: no verified backup exists")
        else -> add("Latest verified: ${at(b.latestVerifiedAt)}; latest restore test: ${at(b.latestRestoreTestAt)}")
    }
    b.backups.forEach {
        add("${it.id.take(8)} ${at(it.createdAt)} ${it.size} bytes ${if (it.encrypted) "encrypted" else "PLAINTEXT"} ${it.status.uppercase()}")
    }
}

fun configLines(c: ConfigIntegrityDto): List<String> = buildList {
    add("Current configuration hash: ${c.currentHash.take(16)}")
    when {
        c.baseline == null -> add("No baseline recorded: nothing to compare against")
        c.matchesBaseline -> add("Matches the recorded baseline")
        else -> add("CONFIGURATION CHANGED since the baseline: ${c.changedFields.joinToString()}")
    }
}

/** The HTTP status of a failed call, or null when it never got an answer. */
fun httpStatus(error: Throwable): Int? = (error as? retrofit2.HttpException)?.code()

/** A login error the user can act on; never echoes the password. */
fun loginErrorMessage(code: String): String = when (code) {
    "invalid_credentials" -> "Wrong username or password."
    "locked" -> "Account locked after repeated failures. Try again later."
    "mfa_required" -> "Enter the 6-digit code from your authenticator, or a recovery code."
    "invalid_mfa" -> "That code was not accepted."
    "disabled" -> "This account is disabled."
    "rate_limited" -> "Too many attempts. Wait a minute."
    "security_not_configured" -> "The backend has no security database configured."
    else -> "Sign-in failed ($code)."
}

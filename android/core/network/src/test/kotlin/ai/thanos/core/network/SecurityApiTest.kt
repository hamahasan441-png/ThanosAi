package ai.thanos.core.network

import okhttp3.MediaType.Companion.toMediaType
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

// Bodies are trimmed copies of Phase 14 responses from the enforced test
// backend (tests/test_phase14_api.py fixtures). None is production data.
class SecurityApiTest {
    private val url = "http://10.0.2.2:8000/api/v1/identity/me"

    @Test
    fun interceptorAddsBearerAndIdempotencyOnlyWhereItShould() {
        val get = authorizeRequest(Request.Builder().url(url).header("Cookie", "s=1").build(), "thn_ses_abc") { "k-1" }
        assertEquals("Bearer thn_ses_abc", get.header("Authorization"))
        assertNull(get.header("Idempotency-Key"))
        assertNull(get.header("Cookie"))

        val body = "{}".toRequestBody("application/json".toMediaType())
        val post = authorizeRequest(Request.Builder().url(url).post(body).build(), "thn_ses_abc") { "k-2" }
        assertEquals("k-2", post.header("Idempotency-Key"))

        val explicit = authorizeRequest(
            Request.Builder().url(url).post(body).header("Idempotency-Key", "mine-0001").build(),
            null,
        ) { "k-3" }
        assertEquals("mine-0001", explicit.header("Idempotency-Key"))
        assertNull(explicit.header("Authorization"))

        val noToken = authorizeRequest(Request.Builder().url(url).build(), " ") { "k" }
        assertNull(noToken.header("Authorization"))
    }

    @Test
    fun loginResultAndMeDecodeWithoutSecretsInDisplay() {
        val login = discoveryJson.decodeFromString(
            LoginResultDto.serializer(),
            """{"token":"thn_ses_x","token_type":"bearer","session_id":"s1","expires_at":1796870472.9,
               "idle_timeout_s":1800,"user":{"id":"u1","username":"root","role":"owner","status":"active",
               "mfa_enabled":false,"locked":false,"failed_logins":0,"created_by":"bootstrap"}}""",
        )
        assertEquals("root", login.user.username)
        assertFalse(userLine(login.user).contains("thn_ses_"))

        val observer = discoveryJson.decodeFromString(
            MeDto.serializer(),
            """{"id":"user:u2","kind":"user","name":"obs","role":"observer",
               "permissions":["agents:read","audit:read","security:read"],"session_id":"s2","mfa":false}""",
        )
        assertTrue(isReadOnly(observer))
        assertFalse(canDo(observer, SecurityPermissions.AGENT_KILL))
        assertFalse(canDo(observer, SecurityPermissions.BACKUP))
        assertTrue(canDo(observer, SecurityPermissions.REVOKE_OWN_SESSION))
        assertFalse(canDo(null, SecurityPermissions.REVOKE_OWN_SESSION))

        val operator = observer.copy(role = "operator", permissions = observer.permissions + "governance:kill")
        assertFalse(isReadOnly(operator))
        assertTrue(canDo(operator, SecurityPermissions.AGENT_KILL))
        assertFalse(canDo(operator, SecurityPermissions.AGENT_RELEASE))
    }

    @Test
    fun overviewFlagsBrokenAuditOpenIncidentsAndKills() {
        val body = """
            {"auth_mode":"enforced","environment":"production","live_trading":"hard_disabled",
             "encryption_keys":"configured","users":5,"users_mfa":2,"active_sessions":7,
             "audit":{"intact":false,"records":5,"head":"af7e","problems":[{"seq":3,"problem":"hash"}]},
             "incidents":{"open_incidents":2,"by_severity":{"info":0,"low":0,"medium":1,"high":0,"critical":1},
               "events_24h":7,"auth_failures_24h":7,"detectors":[]},
             "agent_kill":{"global_engaged":true,"agents_engaged":["supervisor"],"switches":[]},
             "providers":[],"cors_origins":[],"max_request_bytes":8388608}
        """.trimIndent()
        val lines = securityOverviewLines(discoveryJson.decodeFromString(SecurityOverviewDto.serializer(), body))
        assertEquals("Live trading: HARD DISABLED", lines[0])
        assertTrue(lines.contains("AUDIT CHAIN BROKEN (1 problems)"))
        assertTrue(lines.contains("ALERT: 2 open incidents"))
        assertTrue(lines.contains("  critical: 1"))
        assertTrue(lines.contains("AGENT KILL SWITCH ENGAGED (global)"))
        assertTrue(lines.contains("Agents stopped: supervisor"))
    }

    @Test
    fun incidentActionsFollowTheBackendStates() {
        val i = IncidentDto(id = "i", status = "open", severity = "medium", title = "t")
        assertEquals(listOf("acknowledge", "escalate", "resolve"), incidentActions(i))
        assertEquals(listOf("resolve"), incidentActions(i.copy(status = "escalated")))
        assertTrue(incidentActions(i.copy(status = "resolved")).isEmpty())
        assertTrue(incidentLine(i).startsWith("[MEDIUM] OPEN"))
    }

    @Test
    fun backupConfigAndGovernanceLinesNeverClaimMoreThanTheBackend() {
        val none = discoveryJson.decodeFromString(
            BackupsDto.serializer(),
            """{"status":"not_configured","missing":["THANOS_BACKUP_PATH"],"backups":[]}""",
        )
        assertEquals(listOf("Backups not configured: missing THANOS_BACKUP_PATH"), backupLines(none))
        val some = discoveryJson.decodeFromString(
            BackupsDto.serializer(),
            """{"status":"ok","latest_verified_at":1796841672.9,"latest_restore_test_at":null,"keep":7,
               "backups":[{"id":"4f85affd99a1","file":"x.thb","created_at":1796841672.9,"size":3642,
               "encrypted":true,"status":"verified","verified_at":1796841672.9,"restore_tested_at":null,
               "detail":{"problems":[]}}]}""",
        )
        val lines = backupLines(some)
        assertTrue(lines[0].endsWith("latest restore test: never"))
        assertTrue(lines[1].contains("encrypted VERIFIED"))

        val cfg = configLines(ConfigIntegrityDto(currentHash = "abcdef0123456789ff", baseline = null))
        assertEquals("No baseline recorded: nothing to compare against", cfg[1])

        val gov = discoveryJson.decodeFromString(
            TradingGovernanceDto.serializer(),
            """{"status":"ok","live_trading":"hard_disabled","order_path":"none","mode":"paper_only",
               "journal":{"intact":false,"entries":3},"kill_switches":{"switches":[]},
               "checks":["live_trading_disabled","package_integrity"]}""",
        )
        val g = tradingGovernanceLines(gov)
        assertEquals("Live trading: HARD DISABLED", g[0])
        assertTrue(g.contains("TRADING JOURNAL BROKEN"))
        assertTrue(g.contains("  live_trading_disabled"))
    }

    @Test
    fun breakersRoutesAgentsAndKeysDecode() {
        val p = discoveryJson.decodeFromString(
            ProvidersSecDto.serializer(),
            """{"providers":[{"id":"xai","configured":false,"adapter":null,"live_tested":false}],
               "circuit_breakers":[{"name":"xai","state":"open","consecutive_failures":5,"failure_threshold":5}],
               "outbound_redaction":"on","tool_proposals":"validated"}""",
        )
        val pl = providerLines(p)
        assertTrue(pl.contains("xai: not configured, not live-tested"))
        assertTrue(pl.contains("Breaker xai: OPEN (5 failures)"))

        val routes = discoveryJson.decodeFromString(
            RoutesDto.serializer(),
            """{"routes":[{"method":"GET","path":"/health","auth":"public","permission":null,"mutation":"read",
               "rate":"default","audit":false,"idempotency_required":false},
               {"method":"POST","path":"/governance/kill","auth":"authenticated","permission":"governance:kill",
               "mutation":"admin","rate":"default","audit":true,"idempotency_required":true}]}""",
        ).routes
        assertEquals("POST /governance/kill -> governance:kill [idempotency] [audit]", routeLine(routes[1]))
        assertTrue(apiSecurityLines(routes).contains("Need an Idempotency-Key: 1"))

        val agent = AgentPolicyDto(agentId = "supervisor", kind = "catalogue_agent", killed = true, policyTampered = true)
        assertTrue(agentLine(agent).contains("STOPPED") && agentLine(agent).contains("POLICY TAMPERED"))

        val key = Mt5KeyDto(kid = "k1", terminalId = "t1", expiresAt = 1804617672.9, state = "revoked")
        assertTrue(mt5KeyLine(key).contains("REVOKED") && mt5KeyLine(key).contains("last used never"))
    }

    @Test
    fun loginErrorsAreSpecificAndNeverEchoInput() {
        assertEquals("Wrong username or password.", loginErrorMessage("invalid_credentials"))
        assertTrue(loginErrorMessage("mfa_required").contains("6-digit"))
        assertEquals("Sign-in failed (weird).", loginErrorMessage("weird"))
    }
}

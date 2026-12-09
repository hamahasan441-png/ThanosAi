package ai.thanos.core.network

import kotlinx.coroutines.runBlocking
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.ResponseBody.Companion.toResponseBody
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import retrofit2.HttpException
import retrofit2.Response

class WorkflowApiTest {
    @Test
    fun decodesSystemStatus() {
        // From GET /api/v1/workflow-system with one direct-mode worker (SQLite, no Redis).
        val body = """
            {"status":"configured","database":"sqlite","queue":{"mode":"not_configured"},
             "authenticated":false,"live_trading":"disabled",
             "workers":[{"id":"vm-4602-a3d75f","hostname":"vm","status":"active","queue_mode":"direct",
               "concurrency":1,"heartbeat_age_s":0.1,"version":""}],
             "active_workers":1,"executions_by_status":{"cancelled":1},"outbox_backlog":1,
             "dead_letters_open":0,"approvals_pending":0,"note":null}
        """.trimIndent()
        val dto = discoveryJson.decodeFromString(WorkflowSystemDto.serializer(), body)
        assertEquals("not_configured", dto.queue.mode)
        assertFalse(dto.authenticated)
        assertEquals("disabled", dto.liveTrading)
        assertEquals("direct", dto.workers.single().queueMode)
        assertEquals(1, dto.executionsByStatus["cancelled"])
        assertNull(dto.note)
    }

    @Test
    fun decodesExecuteRunsStepsAndApprovals() {
        val execute = """
            {"run":{"id":"wfx_80cf","workflow_id":"shape.demo","version":1,"content_hash":"f160",
              "status":"queued","inputs":{},"outputs":null,"error":null,"correlation_id":"2f05",
              "trigger":"manual","trigger_ref":"","parent_execution_id":null,"depth":0,
              "created_at":1796798653.23,"started_at":null,"finished_at":null,"deadline_at":1796885053.2,
              "updated_at":1796798653.24,"step_counts":{"pending":2}},"created":true}
        """.trimIndent()
        val run = discoveryJson.decodeFromString(ExecuteResultDto.serializer(), execute)
        assertTrue(run.created)
        assertEquals(2, run.run.stepCounts["pending"])
        assertEquals("", outputsText(run.run))

        val cancelled = """
            {"id":"wfx_80cf","workflow_id":"shape.demo","version":1,"status":"cancelled",
             "outputs":{"x":1},"error":{"category":"cancelled","message":"cancelled by me@testclient"},
             "trigger":"manual","created_at":1.0,"finished_at":2.0}
        """.trimIndent()
        val c = discoveryJson.decodeFromString(WorkflowRunDto.serializer(), cancelled)
        assertEquals("cancelled", c.error?.category)
        assertEquals("{\"x\":1}", outputsText(c))

        val steps = """
            {"steps":[{"step_id":"a","type":"task","status":"completed","attempt":1,"polls":0,
              "output":{"x":1},"error":null,"external_ref":null,"outcome_uncertain":false,
              "approval_id":null,"child_execution_id":null,"lease_owner":null,
              "attempts":[{"attempt":1,"kind":"run","status":"completed","started_at":1.0,"finished_at":1.1,
                "duration_ms":4,"error_category":null,"error":null,"worker_id":"vm"}]},
             {"step_id":"gate","type":"approval","status":"waiting_approval","attempt":0,
              "outcome_uncertain":false,"approval_id":"apr_93a0","attempts":[]}]}
        """.trimIndent()
        val s = discoveryJson.decodeFromString(WorkflowStepListDto.serializer(), steps).steps
        assertEquals(4L, s[0].attempts.single().durationMs)
        assertEquals("apr_93a0", s[1].approvalId)

        val approvals = """
            {"approvals":[{"id":"apr_93a0","execution_id":"wfx_80cf","step_id":"gate","attempt":0,
              "action":"continue","action_hash":"569ca3a3","content_hash":"f160","reason":"check",
              "risk":"medium","status":"pending","requested_at":1.0,"expires_at":2.0,
              "decided_at":null,"approver_ref":null,"note":null}]}
        """.trimIndent()
        val a = discoveryJson.decodeFromString(WorkflowApprovalListDto.serializer(), approvals).approvals.single()
        assertEquals("569ca3a3", a.actionHash)
        assertEquals("medium", a.risk)
    }

    @Test
    fun decisionCarriesTheActionHashShown() {
        val text = discoveryJson.encodeToString(
            DecisionDto.serializer(),
            DecisionDto(approver = "operator", actionHash = "abc"),
        )
        assertTrue(text.contains("\"action_hash\":\"abc\""))
    }

    @Test
    fun unknownRunActionIsRefusedBeforeARequest() {
        val api = RetrofitWorkflowApiFactory().create("http://127.0.0.1:9/")
        val failure = runCatching { runBlocking { api.controlRun("wfx", "delete", "me") } }.exceptionOrNull()
        assertTrue(failure is IllegalArgumentException)
    }

    @Test
    fun backendErrorBodyIsReported() {
        val body = """{"error":{"code":"untrusted_client","message":"the caller address is not trusted","request_id":"r"}}"""
            .toResponseBody("application/json".toMediaType())
        val error = HttpException(Response.error<Any>(403, body))
        assertEquals("untrusted_client: the caller address is not trusted", workflowErrorMessage(error))
        assertNull(workflowErrorMessage(java.io.IOException("offline")))
    }
}

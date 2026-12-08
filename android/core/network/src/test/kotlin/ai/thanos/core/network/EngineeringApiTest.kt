package ai.thanos.core.network

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class EngineeringApiTest {
    @Test
    fun decodesBlockedSandboxHealth() {
        val body = """
            {"roots_configured":true,"projects":1,
             "sandbox":{"runtime":"docker","available":false,"reason":"docker_not_found","network":"none"},
             "model_caller":"configured","memory":"not_configured","authenticated":false,
             "index_languages":["Python"]}
        """.trimIndent()
        val health = engineeringJson.decodeFromString(EngineeringHealthDto.serializer(), body)
        assertTrue(health.rootsConfigured)
        assertFalse(health.sandbox.available)
        assertEquals("docker_not_found", health.sandbox.reason)
    }

    @Test
    fun decodesRunWithUnexecutedEvidence() {
        val body = """
            {"run_id":"r1","project_id":"p1","request":"fix add","status":"unverified",
             "status_reason":null,"workspace_id":"w1",
             "stages":[{"kind":"test","agent_id":null,"status":"completed","summary":{}}],
             "evidence":[{"command":["python","-m","pytest","-q"],"status":"not_run","scope":"full",
               "output_summary":"Not executed: no isolated runner was available.",
               "reason":"docker_not_found","environment":{"isolation":"none","image":null}}],
             "review":{"findings":[{"severity":"critical","path":"a.py","line":3,
               "message":"subprocess with shell=True","accepted":false,"rule":"shell_true"}],
               "blocking":1,"counts":{}},
             "checkpoint":{"commit":"abc","verified":false,"at":"t"}}
        """.trimIndent()
        val run = engineeringJson.decodeFromString(EngineeringRunDto.serializer(), body)
        assertEquals("unverified", run.status)
        assertNull(run.statusReason)
        assertEquals("not_run", run.evidence.single().status)
        assertEquals(1, run.review?.blocking)
        assertFalse(run.checkpoint!!.verified)
    }
}

package ai.thanos.core.network

import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.ResponseBody.Companion.toResponseBody
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import retrofit2.HttpException
import retrofit2.Response

// infinity/m25: unedited M25 responses from the real-data programme run (CP-039): a Binance BTCUSDT H1
// feed, a programme that pre-registered its candidates on the snapshot ending 2026-09-14 23:00 UTC and,
// after the later bars were fetched, verified them on a forward holdout of 2119 bars. The control
// responses were captured afterwards from the same store.
class ProgramApiTest {
    private fun body(name: String): String =
        requireNotNull(javaClass.classLoader.getResource("infinity/m25/$name")) { name }.readText()

    @Test
    fun decodesARoundFromPreRegistrationToVerdicts() {
        val pre = infinityJson.decodeFromString<ProgramDto>(body("program_preregistered.json"))
        assertEquals("waiting", pre.phase)
        val r0 = pre.rounds.single()
        assertEquals(1_789_426_800L, r0.researchEnd)
        assertEquals(1_789_430_400L, r0.holdoutStart)
        assertEquals(3, r0.candidates.size)
        assertNull(r0.holdoutId)
        assertTrue(r0.verdicts.isEmpty())
        assertEquals("preregistered", pre.recentSteps.single().result!!.action)

        val done = infinityJson.decodeFromString<ProgramDto>(body("program_verified.json"))
        assertEquals("awaiting_retirement", done.phase)
        assertEquals(1, done.roundsClosed)
        val r = done.rounds.single()
        assertEquals("closed", r.phase)
        assertEquals("verified", r.outcome)
        assertEquals("active", r.holdoutStatus)
        // The verdicts are the backend's, one per pre-registered candidate, in the pre-registered order.
        assertEquals(r.candidates.map { it.recordId }, r.verdicts.map { it.recordId })
        assertEquals(listOf("robust_under_stress", "rejected_directional", "rejected"), r.verdicts.map { it.verdict })
        assertTrue(r.verdicts.all { it.holdout == "evaluated" })
        assertTrue(r.verdicts[1].reasons.first().startsWith("only magnitude dependence"))
        assertEquals(listOf("verified", "preregistered"), done.recentSteps.map { it.result!!.action })
        assertEquals(500, done.config.holdoutRows)
        assertTrue(done.limitations.any { "retires the round's holdout" in it })
    }

    @Test
    fun decodesTheListAndTheControlsAndTheRefusals() {
        val list = infinityJson.decodeFromString<ProgramListDto>(body("program_list.json"))
        assertEquals(listOf("research", "waiting", "verifying", "awaiting_retirement", "finished"), list.phases)
        assertEquals("kr_31d99bf5314c460fb2587eff75ff4", list.programs.single().programId)
        val created = infinityJson.decodeFromString<ProgramDto>(body("program_created.json"))
        assertEquals("research", created.phase)
        assertTrue(created.rounds.isEmpty())
        assertFalse(created.subscriptionId.isNullOrBlank())
        assertEquals("paused", infinityJson.decodeFromString<ProgramDto>(body("program_paused.json")).status)
        assertEquals("active", infinityJson.decodeFromString<ProgramDto>(body("program_resumed.json")).status)
        val step = infinityJson.decodeFromString<StartedDto>(body("program_step_started.json"))
        assertTrue(step.created)
        assertEquals("queued", step.status)
        assertTrue(step.controls!!.getValue("cancel").endsWith("/cancel"))
        fun failure(name: String, code: Int) = apiFailure(HttpException(Response.error<Any>(code,
            body(name).toResponseBody("application/json".toMediaType()))))
        assertEquals("program_not_active", failure("program_step_refused.json", 409).code)
        assertEquals("unknown_feed", failure("program_unknown_feed.json", 404).code)
        val invalid = failure("program_invalid.json", 400)
        assertEquals("invalid_program", invalid.code)
        assertTrue("a programme follows one feed" in invalid.message)
        val req = infinityJson.parseToJsonElement(infinityJson.encodeToString(
            ProgramRequestBody.serializer(), ProgramRequestBody("qf_1", maxRounds = 3))).jsonObject
        assertEquals("qf_1", req.getValue("feed_id").jsonPrimitive.content)
        assertFalse("cross_asset" in req.toString())
    }
}

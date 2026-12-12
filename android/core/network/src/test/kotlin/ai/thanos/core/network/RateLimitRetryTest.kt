package ai.thanos.core.network

import okhttp3.Interceptor
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Protocol
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import okhttp3.Response
import okhttp3.ResponseBody.Companion.toResponseBody
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class RateLimitRetryTest {
    private val policy = RetryPolicy()

    @Test
    fun onlyRepeatableRequestsAreRetriedAndOnlyForShortWaits() {
        assertEquals(3_000L, policy.delayMs(429, "GET", "3", null, 0))
        assertEquals(1_000L, policy.delayMs(429, "GET", null, null, 0))
        assertEquals(2_000L, policy.delayMs(503, "GET", null, null, 1))
        assertNull(policy.delayMs(429, "GET", null, null, 2)) // two retries at most
        assertNull(policy.delayMs(429, "GET", "60", null, 0)) // too long: the caller shows the wait
        assertNull(policy.delayMs(429, "GET", "-1", null, 0))
        assertNull(policy.delayMs(500, "GET", "1", null, 0))
        // A POST is repeated only when THANOS's own limiter refused it before it did anything.
        assertNull(policy.delayMs(429, "POST", "2", "provider_rate_limited", 0))
        assertNull(policy.delayMs(503, "POST", "2", null, 0))
        assertEquals(2_000L, policy.delayMs(429, "POST", "2", "rate_limited", 0))
        assertEquals("rate_limited", errorCodeOf("""{"error":{"code":"rate_limited","message":"m","details":{"retry_after_s":2}}}"""))
        assertNull(errorCodeOf("not json"))
    }

    private class Answers(vararg val replies: Triple<Int, String?, String>) {
        val seen = mutableListOf<Request>()
        val terminal = Interceptor { chain ->
            val (code, retryAfter, body) = replies[minOf(seen.size, replies.size - 1)]
            seen += chain.request()
            Response.Builder().request(chain.request()).protocol(Protocol.HTTP_1_1).code(code).message("x")
                .apply { retryAfter?.let { header("Retry-After", it) } }
                .body(body.toResponseBody("application/json".toMediaType())).build()
        }
    }

    private fun client(a: Answers, slept: MutableList<Long>) = OkHttpClient.Builder()
        .addInterceptor(AuthInterceptor { null })
        .addInterceptor(RateLimitRetryInterceptor(sleep = { slept += it }))
        .addInterceptor(a.terminal)
        .build()

    private val limited = """{"error":{"code":"rate_limited","message":"too many requests; retry in 2s"}}"""

    @Test
    fun aGetWaitsWhatTheServerAskedThenSucceeds() {
        val a = Answers(Triple(429, "2", limited), Triple(200, null, "{}"))
        val slept = mutableListOf<Long>()
        val r = client(a, slept).newCall(Request.Builder().url("http://10.0.2.2:8000/api/v1/health").build()).execute()
        assertEquals(200, r.code)
        assertEquals(listOf(2_000L), slept)
        assertEquals(2, a.seen.size)
    }

    @Test
    fun aRetriedPostKeepsItsIdempotencyKeyAndALongWaitIsReturned() {
        val a = Answers(Triple(429, "1", limited), Triple(200, null, "{}"))
        val slept = mutableListOf<Long>()
        val post = Request.Builder().url("http://10.0.2.2:8000/api/v1/web/search")
            .post("{}".toRequestBody("application/json".toMediaType())).build()
        assertEquals(200, client(a, slept).newCall(post).execute().code)
        assertEquals(1, a.seen.map { it.header("Idempotency-Key") }.distinct().size)

        val chat = Answers(Triple(429, "40", """{"error":{"code":"provider_rate_limited"}}"""))
        val r = client(chat, slept).newCall(post).execute()
        assertEquals(429, r.code)
        assertEquals("40", r.header("Retry-After"))
        assertEquals(1, chat.seen.size) // not slept through, not repeated
        assertEquals(listOf(1_000L), slept)
    }

    @Test
    fun retriesStopAfterTwo() {
        val a = Answers(Triple(503, null, "{}"))
        val slept = mutableListOf<Long>()
        val r = client(a, slept).newCall(Request.Builder().url("http://10.0.2.2:8000/api/v1/ready").build()).execute()
        assertEquals(503, r.code)
        assertEquals(listOf(1_000L, 2_000L), slept)
        assertEquals(3, a.seen.size)
    }
}

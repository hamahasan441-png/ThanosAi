package ai.thanos.core.network

import java.io.InterruptedIOException
import okhttp3.Interceptor
import okhttp3.Response

/**
 * When a request may be sent again after a 429 or 503, and after how long.
 * Kept apart from OkHttp so it is unit-tested.
 *
 * - Only a request that is safe to repeat is retried: GET, HEAD or OPTIONS,
 *   or any call THANOS refused with `rate_limited` (its limiter answers before
 *   the request does anything).
 * - The server's `Retry-After` (seconds) is honoured. A wait longer than
 *   [maxWaitMs] is not slept through: the response goes to the caller, whose
 *   screen shows the wait instead of freezing.
 * - Without `Retry-After`, 1 s then 2 s. At most [maxRetries] retries.
 */
class RetryPolicy(val maxRetries: Int = 2, val maxWaitMs: Long = 10_000, val baseDelayMs: Long = 1_000) {
    fun delayMs(code: Int, method: String, retryAfter: String?, errorCode: String?, attempt: Int): Long? {
        if (code != 429 && code != 503) return null
        if (attempt >= maxRetries) return null
        val repeatable = method in SAFE_TO_REPEAT || (code == 429 && errorCode == "rate_limited")
        if (!repeatable) return null
        val asked = retryAfter?.trim()?.toLongOrNull()
        val wait = when {
            asked == null -> baseDelayMs shl attempt
            asked < 0 -> return null
            else -> asked * 1_000
        }
        return if (wait > maxWaitMs) null else wait
    }

    companion object {
        val SAFE_TO_REPEAT = setOf("GET", "HEAD", "OPTIONS")
    }
}

private fun sleepInterruptibly(ms: Long) {
    try {
        Thread.sleep(ms)
    } catch (e: InterruptedException) {
        Thread.currentThread().interrupt()
        throw InterruptedIOException("cancelled while waiting to retry")
    }
}

private val ERROR_CODE = Regex("\"code\"\\s*:\\s*\"([a-z_]{1,64})\"")

/** The `error.code` of a THANOS error body, read from at most 4 KB, never logged. */
fun errorCodeOf(body: String): String? = ERROR_CODE.find(body.take(4_096))?.groupValues?.get(1)

class RateLimitRetryInterceptor(
    private val policy: RetryPolicy = RetryPolicy(),
    private val sleep: (Long) -> Unit = ::sleepInterruptibly,
) : Interceptor {
    override fun intercept(chain: Interceptor.Chain): Response {
        val request = chain.request()
        var response = chain.proceed(request)
        var attempt = 0
        while (true) {
            if (response.code != 429 && response.code != 503) return response
            val errorCode = if (response.code == 429) runCatching { errorCodeOf(response.peekBody(4_096).string()) }.getOrNull() else null
            val wait = policy.delayMs(response.code, request.method, response.header("Retry-After"), errorCode, attempt)
                ?: return response
            if (chain.call().isCanceled()) return response
            response.close()
            sleep(wait)
            attempt++
            response = chain.proceed(request)
        }
    }
}

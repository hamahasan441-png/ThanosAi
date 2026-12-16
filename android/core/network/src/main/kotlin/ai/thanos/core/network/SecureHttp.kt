package ai.thanos.core.network

import java.util.UUID
import okhttp3.CookieJar
import okhttp3.Interceptor
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.Response

/**
 * Where the session token comes from. The app module backs this with the
 * Android Keystore; this JVM module never stores a token itself.
 */
interface TokenSource {
    fun token(): String?

    /** The backend answered 401 to a request that carried a token: forget it. */
    fun onUnauthorized() {}

    /**
     * WP0: mint a fresh token after a 401, or null if none can be minted. The
     * embedded flavour re-signs the owner in through its in-process backend; the
     * remote flavour returns null (the user signs in again), so its behaviour is
     * unchanged.
     */
    fun refresh(): String? = null
}

/** Process-wide holder set once by the application at start-up. */
object AuthTokens {
    @Volatile
    var source: TokenSource? = null
}

private val SAFE_METHODS = setOf("GET", "HEAD", "OPTIONS")

/**
 * Pure request rewrite, separate from OkHttp's chain so it is unit-tested:
 * bearer token when one exists, an Idempotency-Key on every mutating call
 * (one key per call, so OkHttp's transparent retries reuse it), and no
 * cookies: the backend ignores them and the client never sends any.
 */
fun authorizeRequest(request: Request, token: String?, newKey: () -> String = { UUID.randomUUID().toString() }): Request {
    val b = request.newBuilder().removeHeader("Cookie")
    if (!token.isNullOrBlank() && request.header("Authorization") == null) {
        b.header("Authorization", "Bearer $token")
    }
    if (request.method !in SAFE_METHODS && request.header("Idempotency-Key") == null) {
        b.header("Idempotency-Key", newKey())
    }
    return b.build()
}

class AuthInterceptor(private val source: () -> TokenSource? = { AuthTokens.source }) : Interceptor {
    override fun intercept(chain: Interceptor.Chain): Response {
        val src = source()
        val token = src?.token()
        val response = chain.proceed(authorizeRequest(chain.request(), token))
        if (response.code != 401) return response
        // WP0: a 401 on a request that carried a token may be a stale session.
        // Mint a fresh one once (embedded re-signs the owner in process) and retry
        // the request with it; if none can be minted, forget the token as before.
        val fresh = src?.refresh()
        if (!fresh.isNullOrBlank() && fresh != token) {
            response.close()
            return chain.proceed(authorizeRequest(chain.request(), fresh))
        }
        if (!token.isNullOrBlank()) src?.onUnauthorized()
        return response
    }
}

/**
 * Every Retrofit factory starts from this builder. The retry interceptor
 * comes after the auth one, so a repeated call carries the same token and
 * Idempotency-Key as the first.
 */
fun secureClientBuilder(): OkHttpClient.Builder =
    OkHttpClient.Builder()
        .cookieJar(CookieJar.NO_COOKIES)
        .addInterceptor(AuthInterceptor())
        .addInterceptor(RateLimitRetryInterceptor())

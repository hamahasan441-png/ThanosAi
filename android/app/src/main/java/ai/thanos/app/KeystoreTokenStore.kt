package ai.thanos.app

import ai.thanos.core.network.TokenSource
import android.content.Context
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import android.util.Base64
import androidx.core.content.edit
import java.security.KeyStore
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow

/**
 * Holds the session token encrypted with an AES-256-GCM key that lives in
 * the Android Keystore and never leaves it. SharedPreferences sees only the
 * ciphertext; the app is excluded from cloud backup and device transfer
 * (data_extraction_rules.xml), and the token is never logged or shown.
 *
 * Only a bearer session token is stored here. No HMAC key, API key or
 * password is ever stored in or shipped with the app.
 */
class KeystoreTokenStore(context: Context) : TokenSource {
    private val prefs = context.applicationContext.getSharedPreferences(PREFS, Context.MODE_PRIVATE)

    @Volatile
    private var cached: String? = null
    private val _signedIn = MutableStateFlow(prefs.contains(ENTRY))
    val signedIn: StateFlow<Boolean> = _signedIn.asStateFlow()

    /**
     * WP0 (embedded only): mints and stores a fresh owner session after a 401.
     * The embedded flavour sets this to the in-process backend; the remote
     * flavour leaves it null, so `refresh()` returns null and the user signs in
     * again, exactly as before.
     */
    @Volatile
    var refresher: (() -> String?)? = null

    override fun token(): String? {
        cached?.let { return it }
        val stored = prefs.getString(ENTRY, null) ?: return null
        return runCatching { decrypt(stored) }
            .onSuccess { cached = it }
            .onFailure { clear() } // key invalidated or data damaged: sign in again
            .getOrNull()
    }

    fun save(token: String) {
        prefs.edit { putString(ENTRY, encrypt(token)) }
        cached = token
        _signedIn.value = true
    }

    fun clear() {
        cached = null
        prefs.edit { remove(ENTRY) }
        _signedIn.value = false
    }

    override fun onUnauthorized() = clear()

    /** The embedded backend mints a new session; it is stored by [refresher] via [save]. */
    override fun refresh(): String? = refresher?.invoke()

    private fun key(): SecretKey {
        val ks = KeyStore.getInstance(KEYSTORE).apply { load(null) }
        (ks.getEntry(ALIAS, null) as? KeyStore.SecretKeyEntry)?.let { return it.secretKey }
        val gen = KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, KEYSTORE)
        gen.init(
            KeyGenParameterSpec.Builder(ALIAS, KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT)
                .setBlockModes(KeyProperties.BLOCK_MODE_GCM)
                .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
                .setKeySize(256)
                .setRandomizedEncryptionRequired(true)
                .build(),
        )
        return gen.generateKey()
    }

    private fun encrypt(plain: String): String {
        val cipher = Cipher.getInstance(TRANSFORM)
        cipher.init(Cipher.ENCRYPT_MODE, key())
        val ct = cipher.doFinal(plain.toByteArray(Charsets.UTF_8))
        return b64(cipher.iv) + ":" + b64(ct)
    }

    private fun decrypt(stored: String): String {
        val (iv, ct) = stored.split(":", limit = 2).also { require(it.size == 2) }
        val cipher = Cipher.getInstance(TRANSFORM)
        cipher.init(Cipher.DECRYPT_MODE, key(), GCMParameterSpec(128, unb64(iv)))
        return String(cipher.doFinal(unb64(ct)), Charsets.UTF_8)
    }

    private fun b64(b: ByteArray) = Base64.encodeToString(b, Base64.NO_WRAP)
    private fun unb64(s: String) = Base64.decode(s, Base64.NO_WRAP)

    private companion object {
        const val PREFS = "thanos_auth"
        const val ENTRY = "session"
        const val ALIAS = "thanos_session_key"
        const val KEYSTORE = "AndroidKeyStore"
        const val TRANSFORM = "AES/GCM/NoPadding"
    }
}

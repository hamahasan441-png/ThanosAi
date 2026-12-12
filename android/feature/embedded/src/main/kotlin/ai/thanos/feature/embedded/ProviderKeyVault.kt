package ai.thanos.feature.embedded

import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive

/** The provider keys the embedded backend accepts (`app.embedded.PROVIDER_KEYS`). */
enum class ProviderKey(val setting: String, val label: String, val hint: String? = null) {
    Anthropic("anthropic_api_key", "Anthropic"),
    OpenAI("openai_api_key", "OpenAI"),
    Gemini("gemini_api_key", "Google Gemini"),
    XAI("xai_api_key", "xAI"),
    OpenRouter("openrouter_api_key", "OpenRouter"),
    BraveSearch(
        "brave_search_api_key", "Brave Search",
        "Optional. Web search already works without a key (DuckDuckGo, Wikipedia, OpenAlex); a Brave key is tried first when set.",
    ),
}

/** Encrypts and decrypts one value. On the phone: AES-256-GCM in the Android Keystore. */
interface SecretBox {
    fun seal(plain: String): String
    fun open(sealed: String): String
}

/** Where sealed values are kept. On the phone: private SharedPreferences. */
interface SealedStore {
    fun get(name: String): String?
    fun put(name: String, value: String)
    fun remove(name: String)
}

class KeyRefused(message: String) : IllegalArgumentException(message)

/**
 * Provider keys, sealed at rest. A key is written and cleared here and read
 * only to hand it to the embedded backend; nothing returns a value to the UI,
 * which sees only which providers are configured.
 */
class ProviderKeyVault(private val store: SealedStore, private val box: SecretBox) {
    fun configured(): Set<ProviderKey> = ProviderKey.entries.filter { store.get(it.setting) != null }.toSet()

    fun set(key: ProviderKey, value: String) {
        val v = value.trim()
        if (v.isEmpty()) throw KeyRefused("the key is empty")
        if (v.length > 512) throw KeyRefused("the key is longer than 512 characters")
        if (v.any { it.isWhitespace() || it.isISOControl() }) throw KeyRefused("the key contains spaces or control characters")
        store.put(key.setting, box.seal(v))
    }

    fun clear(key: ProviderKey) = store.remove(key.setting)

    /**
     * Every key that can still be opened, as the JSON object the bridge takes.
     * A key that no longer opens (the Keystore key was invalidated) is removed
     * and named in [dropped], so the user can enter it again.
     */
    fun forRuntime(): Pair<String, List<ProviderKey>> {
        val out = mutableMapOf<String, JsonPrimitive>()
        val dropped = mutableListOf<ProviderKey>()
        for (k in ProviderKey.entries) {
            val sealed = store.get(k.setting) ?: continue
            runCatching { box.open(sealed) }
                .onSuccess { out[k.setting] = JsonPrimitive(it) }
                .onFailure { store.remove(k.setting); dropped += k }
        }
        return JsonObject(out).toString() to dropped
    }
}

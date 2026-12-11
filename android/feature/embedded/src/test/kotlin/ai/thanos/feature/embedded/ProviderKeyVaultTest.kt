package ai.thanos.feature.embedded

import kotlinx.serialization.json.Json
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Test

class ProviderKeyVaultTest {
    private val store = MapStore()
    private val box = FakeBox()
    private val vault = ProviderKeyVault(store, box)

    @Test fun keysAreStoredSealedAndOnlyNamesAreVisible() {
        vault.set(ProviderKey.Anthropic, "  sk-ant-123  ")
        assertEquals(setOf(ProviderKey.Anthropic), vault.configured())
        assertFalse(store.map.values.any { it.contains("sk-ant-123") })
        val (json, dropped) = vault.forRuntime()
        assertTrue(dropped.isEmpty())
        assertEquals("sk-ant-123", Json.parseToJsonElement(json).jsonObject["anthropic_api_key"]!!.jsonPrimitive.content)
    }

    @Test fun malformedKeysAreRefusedAndNothingIsStored() {
        for (bad in listOf("", "   ", "a b", "line\nbreak", "x".repeat(513))) {
            assertThrows(KeyRefused::class.java) { vault.set(ProviderKey.OpenAI, bad) }
        }
        assertTrue(store.map.isEmpty())
    }

    @Test fun clearRemovesAndUnopenableKeysAreDroppedAndNamed() {
        vault.set(ProviderKey.Gemini, "g-1")
        vault.set(ProviderKey.XAI, "x-1")
        vault.clear(ProviderKey.Gemini)
        assertEquals(setOf(ProviderKey.XAI), vault.configured())
        box.broken = true
        val (json, dropped) = vault.forRuntime()
        assertEquals("{}", json)
        assertEquals(listOf(ProviderKey.XAI), dropped)
        assertTrue(vault.configured().isEmpty())
    }

    @Test fun settingNamesMatchTheBackendAllowlist() {
        // app.embedded.PROVIDER_KEYS
        assertEquals(
            listOf("anthropic_api_key", "openai_api_key", "gemini_api_key", "xai_api_key", "openrouter_api_key", "brave_search_api_key"),
            ProviderKey.entries.map { it.setting },
        )
    }
}

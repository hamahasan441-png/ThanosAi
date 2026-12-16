package ai.thanos.core.network

import kotlinx.serialization.encodeToString
import kotlinx.serialization.json.Json
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Assert.fail
import org.junit.Test

class AiChatApiTest {
    private val json = Json { ignoreUnknownKeys = true }

    @Test
    fun requestCarriesTheUserMessageAndDefaultStrategy() {
        val encoded = Json { encodeDefaults = true }
            .encodeToString(ChatRequestDto(messages = listOf(ChatMessageDto("user", "What is the focus?"))))
        assertTrue(encoded.contains("\"role\":\"user\""))
        assertTrue(encoded.contains("\"content\":\"What is the focus?\""))
        assertTrue(encoded.contains("\"strategy\":\"automatic\""))
    }

    @Test
    fun replyReadsContentProviderModelAndIgnoresUnknownFields() {
        val reply = json.decodeFromString<ChatReplyDto>(
            """{"provider":"openai_compatible","model":"m1","content":"Answer","finish_reason":"stop","usage":{"total_tokens":3}}""",
        )
        assertEquals("openai_compatible", reply.provider)
        assertEquals("m1", reply.model)
        assertEquals("Answer", reply.content)
        assertEquals("stop", reply.finishReason)
    }

    @Test
    fun factoryRefusesPublicHttpAndCredentials() {
        try {
            RetrofitAiChatApiFactory().create("http://example.com/api/v1/")
            fail("expected IllegalArgumentException")
        } catch (_: IllegalArgumentException) {
        }
        try {
            RetrofitAiChatApiFactory().create("https://user:secret@example.com/api/v1/")
            fail("expected IllegalArgumentException")
        } catch (_: IllegalArgumentException) {
        }
    }
}

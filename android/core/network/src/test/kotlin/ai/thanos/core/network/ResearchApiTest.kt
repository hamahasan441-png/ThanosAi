package ai.thanos.core.network

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class ResearchApiTest {
    @Test
    fun decodesSnakeCaseLiveSearchFlag() {
        val body = """
            {"search":"brave","browser":"http_read","playwright":"not_installed",
             "crawl4ai":"not_integrated","browser_use":"not_integrated","live_search_tested":true}
        """.trimIndent()
        val health = researchJson.decodeFromString(WebHealthDto.serializer(), body)
        assertEquals("brave", health.search)
        assertTrue(health.liveSearchTested)
    }
}

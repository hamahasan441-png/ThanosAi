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
        assertEquals("brave", health.searchLine())
    }

    @Test
    fun keylessProvidersAndTheirCooldownsAreShown() {
        val body = """
            {"search":"duckduckgo,wikipedia,openalex",
             "search_providers":[{"provider":"duckduckgo","cooldown_s":45},
                                 {"provider":"wikipedia","cooldown_s":0},
                                 {"provider":"openalex","cooldown_s":0}],
             "searches_per_hour":60,"browser":"http_read","live_search_tested":false}
        """.trimIndent()
        val health = researchJson.decodeFromString(WebHealthDto.serializer(), body)
        assertEquals(3, health.searchProviders.size)
        assertEquals(
            "duckduckgo (cooling down 45s), wikipedia, openalex; 60 searches an hour",
            health.searchLine(),
        )
        assertEquals("not_configured", WebHealthDto().searchLine())
    }
}

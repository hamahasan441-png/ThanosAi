package ai.thanos.core.network

import okhttp3.MediaType.Companion.toMediaType
import okhttp3.ResponseBody.Companion.toResponseBody
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import retrofit2.HttpException
import retrofit2.Response

// resources/quant/m20_*.json are unedited /api/v1/quant bodies from the CP-033 capture run:
// real Binance BTCUSDT H1 over the network, a one-week base extended to 2026-12-01 by a
// bounded feed in the workflow worker (2026-12-11).
class QuantCatalogueTest {
    private fun fixture(name: String): String =
        requireNotNull(javaClass.classLoader.getResource("quant/$name")) { name }.readText()

    @Test
    fun aBoundedExtensionFeedSaysWhatItContinuesAndThatItStops() {
        val f = discoveryJson.decodeFromString(QuantFeedDto.serializer(), fixture("m20_feed_extension.json"))
        assertEquals("binance_btcusdt_h1@cd170b83c27c64d61acf", f.extends)
        assertEquals(1796083200L, f.until)
        assertEquals(168L, f.base?.rows)
        val lines = feedDetailLines(f)
        assertEquals("BTCUSDT H1 binance stopped: 552 rows to 2026-12-01 00:00 UTC, 1 segments, 0 gaps, 1 snapshots", lines[0])
        assertEquals(
            "Extends binance_btcusdt_h1@cd170b83c27c64d61acf: 168 rows 2026-11-01 00:00 UTC - 2026-11-07 23:00 UTC; " +
                "snapshots keep those rows unchanged and add only later bars",
            lines[1],
        )
        assertEquals("Bounded: records history to 2026-12-01 00:00 UTC once, then stops; no schedule", lines[2])
        assertTrue(lines.contains("Snapshot 0: binance_btcusdt_h1@90f12aab46661367ff23 720 rows [accepted]"))
        // Finished and fully snapshotted: nothing is left to control.
        assertEquals(emptyList<String>(), feedActions(f))

        val created = discoveryJson.decodeFromString(QuantFeedCreatedDto.serializer(), fixture("m20_feed_extension_created.json"))
        assertTrue(created.created)
        assertEquals(f.feedId, created.feed.feedId)

        val refused = fixture("m20_feed_extension_mismatch.json").toResponseBody("application/json".toMediaType())
        assertEquals(
            "extension_mismatch: the base is BTCUSDT, not ETHUSDT; the base provider symbol is BTCUSDT, not ETHUSDT",
            workflowErrorMessage(HttpException(Response.error<Any>(409, refused))),
        )
        // A plain feed shows neither line.
        val plain = feedDetailLines(f.copy(extends = null, until = null, base = null))
        assertTrue(plain.none { it.startsWith("Extends") || it.startsWith("Bounded") })
        val unreadable = feedDetailLines(f.copy(base = QuantFeedBaseDto(dataset = "x@y", error = "no dataset x@y")))
        assertEquals("Extends binance_btcusdt_h1@cd170b83c27c64d61acf: the base cannot be read (no dataset x@y)", unreadable[1])
    }

    @Test
    fun theFollowRequestCarriesExtendsAndUntilOnlyWhenTyped() {
        val req = feedRequest("binance", "btcusdt", "h1", "0", "60", " binance_btcusdt_h1@cd170b83c27c64d61acf ", "2026-12-01")
        assertEquals("binance_btcusdt_h1@cd170b83c27c64d61acf", req.extends)
        assertEquals(1796083200L, req.until)
        val body = discoveryJson.encodeToString(QuantFeedRequestDto.serializer(), req)
        assertTrue(body.contains("\"extends\":\"binance_btcusdt_h1@cd170b83c27c64d61acf\"") && body.contains("\"until\":1796083200"))
        val plain = discoveryJson.encodeToString(QuantFeedRequestDto.serializer(), feedRequest("binance", "BTCUSDT", "M1", "1", "15"))
        assertFalse(plain.contains("extends") || plain.contains("until"))
        assertEquals(1796086800L, utcEpochOrNull("2026-12-01 01:00"))
        assertNull(utcEpochOrNull("  "))
        val badLabel = runCatching { feedRequest("binance", "BTCUSDT", "H1", "0", "60", "no version") }.exceptionOrNull()
        assertTrue(badLabel is IllegalArgumentException)
        val badDate = runCatching { feedRequest("binance", "BTCUSDT", "H1", "0", "60", "", "1 Dec 2026") }.exceptionOrNull()
        assertTrue(badDate is IllegalArgumentException && badDate.message!!.contains("yyyy-MM-dd"))
    }

    @Test
    fun theCatalogueListsWhatIsHeldAndWhatEachSourcePublishes() {
        val c = discoveryJson.decodeFromString(QuantCatalogueDto.serializer(), fixture("m20_catalogue_btcusdt.json"))
        assertEquals(7, c.entries.size)
        val held = catalogueHoldings(c)
        assertEquals(listOf("H1"), held.map { it.timeframe })
        val lines = catalogueLines(held[0])
        assertEquals(
            "BTCUSDT H1: 2 stored versions, 1 feeds; freshest binance_btcusdt_h1@90f12aab46661367ff23 to 2026-11-30 23:00 UTC",
            lines[0],
        )
        assertEquals("  source binance BTCUSDT (trade) taker flow/follow [live-tested]", lines[1])
        assertTrue(lines.any { it.contains("binance_btcusdt_h1@90f12aab46661367ff23 720 bars") && it.contains("carries flow") && it.endsWith("from binance_btcusdt_h1@cd170b83c27c64d61acf") })
        assertTrue(lines.last().startsWith("  feed qf_") && lines.last().endsWith("extends binance_btcusdt_h1@cd170b83c27c64d61acf"))
        assertEquals("bars only", capabilityText(QuantCapabilitiesDto()))
    }

    @Test
    fun resolveNamesTheSourceOrEveryReasonThereIsNone() {
        val btc = discoveryJson.decodeFromString(QuantResolveDto.serializer(), fixture("m20_resolve_btc_flow.json"))
        val lines = resolveLines(btc)
        assertTrue(lines[0].startsWith("Use binance: binance serves BTCUSDT H1; with taker-buy volume"))
        assertEquals("Stored versions covering it: binance_btcusdt_h1@90f12aab46661367ff23", lines.last())

        val eur = discoveryJson.decodeFromString(QuantResolveDto.serializer(), fixture("m20_resolve_eur_flow.json"))
        val none = resolveLines(eur)
        assertNull(eur.chosen)
        assertTrue(none[0].startsWith("No source: no source serves this"))
        assertEquals("  mt5_export: does not publish taker-buy volume (signed order flow); is not configured: THANOS_QUANT_IMPORT_PATH is not set", none[3])
        assertEquals("No stored version covers this yet", none.last())

        val spread = discoveryJson.decodeFromString(QuantResolveDto.serializer(), fixture("m20_resolve_eur_spread_follow.json"))
        assertEquals("dukascopy_ticks", spread.chosen)
        assertEquals(listOf("spread", "flow", "ticks", "follow"), ResolveNeeds)
    }
}

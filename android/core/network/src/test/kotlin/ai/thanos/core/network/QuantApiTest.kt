package ai.thanos.core.network

import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.ResponseBody.Companion.toResponseBody
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test
import retrofit2.HttpException
import retrofit2.Response

// Bodies are trimmed copies of /api/v1/quant responses from a backend run
// with a mocked Binance transport (Phase 11 checkpoint).
class QuantApiTest {
    @Test
    fun decodesStatusAndNotConfigured() {
        val body = """
            {"status":"configured","execution":"phase10_worker","providers":["binance","dukascopy","mt5_export"],
             "mt5_import":"not_configured","limits":{"max_concurrent_acquisitions":2,"max_bars_per_acquisition":2000000,
             "max_raw_bytes":536870912,"max_concurrent_runs":2,"max_units_per_run":80,"batch_seconds":40.0},
             "metadata_version":"406c6c0ff0d5e0bb"}
        """.trimIndent()
        val dto = discoveryJson.decodeFromString(QuantStatusDto.serializer(), body)
        assertEquals(3, dto.providers.size)
        val lines = statusLines(dto)
        assertTrue(lines[0].contains("MT5 import not_configured"))
        assertTrue(lines[1].contains("40 s per batch"))
        val off = discoveryJson.decodeFromString(
            QuantStatusDto.serializer(),
            """{"status":"not_configured","reason":"THANOS_RESEARCH_DATA_PATH is not set"}""",
        )
        assertEquals(listOf("Quant lab not_configured: THANOS_RESEARCH_DATA_PATH is not set"), statusLines(off))
    }

    @Test
    fun providerLineNeverClaimsALiveTestThatDidNotHappen() {
        val body = """
            {"providers":[{"provider_id":"binance","name":"Binance public spot klines","asset_classes":["crypto"],
             "data_types":["ohlcv_candles","trade_count"],"timeframes":["M1","M5"],"authentication":"none",
             "configured":true,"configuration_note":"","notes":"No bid/ask","state":"unverified",
             "last_success_at":null,"live_tested":false,"instruments":["BTCUSDT","ETHUSDT"]},
             {"provider_id":"mt5_export","name":"MT5 history export (file import)","configured":false,
              "configuration_note":"THANOS_QUANT_IMPORT_PATH is not set","state":"not_configured","live_tested":false}]}
        """.trimIndent()
        val dto = discoveryJson.decodeFromString(QuantProviderListDto.serializer(), body)
        val line = providerLine(dto.providers[0])
        assertTrue(line.contains("[unverified, not live-tested]"))
        assertTrue(providerLine(dto.providers[1]).endsWith("THANOS_QUANT_IMPORT_PATH is not set"))
    }

    @Test
    fun acquisitionLinesKeepPartialDataUnusable() {
        val body = """
            {"acquisitions":[
             {"acquisition_id":"qa_b155","provider_id":"binance","instrument":"BTCUSDT","timeframe":"M5",
              "start":1704067200,"end":1706659200,"options":{},"status":"completed","cancel_requested":false,
              "chunks_total":9,"chunks_done":9,"rows":8640,"report":{"completion_state":"completed"},"error":null,
              "dataset_id":"binance_btcusdt_m5","dataset_version":"89b982c843ff2cab9cb1",
              "workflow_run_id":"wfx_45ae","live":false},
             {"acquisition_id":"qa_77","provider_id":"dukascopy","instrument":"EURUSD","timeframe":"M1",
              "start":1704067200,"end":1704326400,"status":"partial","chunks_total":3,"chunks_done":3,"rows":2880,
              "error":"rate_limited","dataset_id":null,"dataset_version":null,"live":true}]}
        """.trimIndent()
        val list = discoveryJson.decodeFromString(QuantAcquisitionListDto.serializer(), body).acquisitions
        assertTrue(acquisitionUsable(list[0]))
        assertFalse(acquisitionUsable(list[1]))
        assertTrue(acquisitionLine(list[0]).endsWith("-> binance_btcusdt_m5@89b982c843ff2cab9cb1"))
        assertEquals("EURUSD M1 dukascopy partial 3/3 chunks 2880 rows - rate_limited", acquisitionLine(list[1]))
    }

    @Test
    fun datasetQualityAndLineageLines() {
        val ds = discoveryJson.decodeFromString(
            QuantDatasetListDto.serializer(),
            """{"datasets":[{"dataset_id":"binance_btcusdt_m5","version":"89b9","instrument":"BTCUSDT","timeframe":"M5",
               "rows":8640,"start":1704067200,"end":1706658900,"source":"binance","series":"historical",
               "accepted":true,"quality_state":"accepted","provider":"binance","has_provenance":true}]}""",
        ).datasets.single()
        assertEquals(
            "BTCUSDT M5 8640 bars 2024-01-01 00:00 UTC - 2024-01-30 23:55 UTC [accepted] binance",
            datasetLine(ds),
        )
        val quality = discoveryJson.decodeFromString(
            QuantQualityDto.serializer(),
            """{"state":"accepted_with_warnings","aggregate_score":97.14,"critical_failures":[],
               "validation_version":"11.1","rows":1430,
               "dimensions":{"completeness":{"score":80.0,"status":"warn","findings":1}},
               "findings":[{"rule_id":"Q.missing_intervals","dimension":"completeness","severity":"warning",
                 "count":10,"evidence":"10 of 1440 open-session bars missing in 1 gaps (0.69%)"},
                 {"rule_id":"Q.provider_unverified","severity":"info","evidence":"no live acquisition"}],
               "eligibility":{"spread_sensitive_research":{"eligible":false,
                 "reasons":["no verified spread observations from the provider"]},
                 "candle_research":{"eligible":true,"reasons":[]}}}""",
        )
        val lines = qualityLines(quality)
        assertEquals("State accepted_with_warnings; score 97.1; validation 11.1", lines[0])
        assertTrue(lines.contains("candle_research: eligible"))
        assertTrue(lines.any { it.startsWith("spread_sensitive_research: not eligible (no verified spread") })
        assertTrue(lines.any { it.startsWith("warning Q.missing_intervals") })
        assertFalse(lines.any { it.contains("Q.provider_unverified") })
        val lineage = discoveryJson.decodeFromString(
            QuantLineageDto.serializer(),
            """{"dataset":"binance_btcusdt_m5@89b9","provenance":{"provider_id":"binance",
               "acquisition_id":"qa_b155","raw_hash":"15fcbc5d7fb56e9472f2","normalized_hash":"89b982c843ff2cab9cb1",
               "code_version":"df3c28774a23","parent":null},"chain":[],"used_by_experiments":["qx_1"]}""",
        )
        assertEquals("binance_btcusdt_m5@89b9 from binance acquisition qa_b155", lineageLines(lineage)[0])
        assertEquals("used by qx_1", lineageLines(lineage).last())
        val old = QuantLineageDto(dataset = "demo@1")
        assertTrue(lineageLines(old).single().contains("no Phase 11 provenance"))
    }

    @Test
    fun reportShowsEveryRequiredField() {
        val body = """
            {"experiment_id":"qx_cdc9","name":"rsi","kind":"single","description":"","hypothesis":"mean reversion",
             "sources":[{"dataset":"binance_btcusdt_m5@89b9","dataset_hash":"89b982c843ff2cab9cb13be5","instrument":"BTCUSDT",
               "timeframe":"M5","source":"binance","provider":"binance","raw_hash":"15fc","acquisition_id":"qa_b155",
               "quality_state":"accepted","quality_warnings":[]}],
             "code_version":"df3c28774a23","config_hash":"1ad02375275af20978f5",
             "parameters":{"execution":{"spread":0.02},"seed":0},
             "result":{"run_id":"qr_6f56","result_hash":"00abc9e6a368df00a94b","hash_verified":true,
               "environment":{"numpy":"2.5.5"},
               "statistics":{"weakest_label":"insufficient_evidence","strongest_label":"insufficient_evidence",
                 "tradability":"not_assessed","effective_trials":1},
               "units":[{"strategy":"rsi_band","window":"full","p_value":0.035,
                 "performance":{"net_return":-0.061,"sharpe":-3.06,"max_drawdown":0.078,"trades":28}}],
               "warnings":["costs use a fixed spread assumption, not observed spreads"],
               "reproducibility":{"status":"first_run"}},
             "repeat_of":null,"limitations":["tradability (capacity, market impact, venue rules) is not assessed"],
             "status":"complete"}
        """.trimIndent()
        val lines = reportLines(discoveryJson.decodeFromString(QuantReportDto.serializer(), body))
        val all = lines.joinToString("\n")
        for (needle in listOf("Source binance_btcusdt_m5@89b9", "hash 89b982c843ff2cab", "Code df3c28774a23",
            "config 1ad02375275af209", "Execution {\"spread\":0.02}", "tradability not_assessed",
            "net -0.061 sharpe -3.06", "Warning: costs use a fixed spread", "Reproducibility first_run",
            "verified true", "Limitation: tradability")) {
            assertTrue("missing $needle", all.contains(needle))
        }
        val empty = reportLines(QuantReportDto(name = "x", kind = "single", status = "no_result"))
        assertTrue(empty.contains("No result yet"))
    }

    @Test
    fun comparisonFlagsIncompatibleInputs() {
        val body = """
            {"comparison_id":"qc_c0a4","experiment_ids":["qx_a","qx_b"],"compatible":false,
             "issues":[{"experiment_id":"qx_b","field":"execution_assumptions","detail":"spread 0.05 vs 0.02"}],
             "rows":[{"name":"rsi","evidence":{"weakest_label":"insufficient_evidence"},
               "units":[{"net_return":-0.06,"sharpe":-3.0}]}],
             "note":"inputs differ: the numbers are shown for reference and must not be compared directly"}
        """.trimIndent()
        val lines = comparisonLines(discoveryJson.decodeFromString(QuantComparisonDto.serializer(), body))
        assertEquals("INCOMPATIBLE inputs: do not compare the numbers", lines[0])
        assertEquals("execution_assumptions: spread 0.05 vs 0.02", lines[1])
        assertTrue(lines[2].startsWith("rsi: net -0.06"))
    }

    @Test
    fun viewStatesAndSections() {
        assertEquals("loading", quantViewState(true, false, null, 0))
        assertEquals("offline", quantViewState(false, true, null, 3))
        assertEquals("error", quantViewState(false, false, "boom", 3))
        assertEquals("partial", quantViewState(false, false, null, 3, partial = true))
        assertEquals("empty", quantViewState(false, false, null, 0))
        assertEquals("ready", quantViewState(false, false, null, 2))
        assertEquals("Backtest", quantSectionOrDefault(null))
        assertEquals("Reports", quantSectionOrDefault("Reports"))
        assertEquals("Backtest", quantSectionOrDefault("orders"))
        assertEquals(9, ExperimentKinds.size)
    }

    @Test
    fun experimentRequestIsBuiltWithoutJsonInCallers() {
        val fake = CapturingQuantApi()
        runBlocking {
            fake.createExperimentFrom("rsi", "single", listOf("ds" to "v1"),
                """{"long_when":[],"exit":{"stop_atr":1,"target_atr":2,"max_bars":5}}""", spread = 0.02)
        }
        val body = fake.body!!
        assertEquals("single", (body["kind"] as JsonPrimitive).content)
        assertEquals("v1", body["datasets"]!!.jsonArray[0].jsonObject["version"].let { (it as JsonPrimitive).content })
        assertEquals("0.02", body["execution"]!!.jsonObject["spread"].toString())
        runBlocking {
            fake.createExperimentFrom("obs", "single", listOf("ds" to "v1"), """{"exit":{}}""", spread = null)
        }
        assertTrue(fake.body!!["execution"]!!.jsonObject.isEmpty())
        val badKind = runCatching {
            runBlocking { fake.createExperimentFrom("x", "live_trading", listOf("ds" to "v"), "{}", 0.0) }
        }.exceptionOrNull()
        assertTrue(badKind is IllegalArgumentException)
        val badSpec = runCatching {
            runBlocking { fake.createExperimentFrom("x", "single", listOf("ds" to "v"), "[1]", 0.0) }
        }.exceptionOrNull()
        assertTrue(badSpec is IllegalArgumentException)
    }

    // resources/quant/*.json are unedited /api/v1/quant/feeds bodies served over the M19 real-data run
    // (Binance BTCUSDT and Dukascopy EURUSD ticks, 2026-12-11).
    private fun fixture(name: String): String =
        requireNotNull(javaClass.classLoader.getResource("quant/$name")) { name }.readText()

    @Test
    fun decodesRealFeedListAndDetail() {
        val list = discoveryJson.decodeFromString(QuantFeedListDto.serializer(), fixture("feeds.json")).feeds
        assertEquals(setOf("binance", "dukascopy_ticks"), list.map { it.providerId }.toSet())
        assertTrue(list.all { it.status == "active" && !it.placesOrders })

        val btc = discoveryJson.decodeFromString(QuantFeedDto.serializer(), fixture("feed_binance.json"))
        assertEquals("BTCUSDT M1 binance active: 365 rows to 2026-12-11 08:13 UTC, 2 segments, 0 gaps, 2 snapshots", feedLine(btc))
        assertEquals(listOf(1, 0), btc.snapshotLog.map { it.seq })
        assertEquals("feed_binance_btcusdt_m1_a891f7a5@22391325160552617947", btc.snapshotLog[0].parent)
        // Everything up to the cursor is in a snapshot, so only pause and stop are offered.
        assertEquals(listOf("pause", "stop"), feedActions(btc))

        val eur = discoveryJson.decodeFromString(QuantFeedDto.serializer(), fixture("feed_dukascopy_ticks.json"))
        val lines = feedDetailLines(eur)
        assertEquals("EURUSD M1 dukascopy_ticks active: 360 rows to 2026-12-11 07:00 UTC, 1 segments, 0 gaps, 1 snapshots", lines[0])
        assertEquals("Closed bars only: a range is read 60 min after it closes; polled every 60 min", lines[1])
        assertTrue(lines.contains("Recorded 2026-12-11 01:00 UTC - 2026-12-11 07:00 UTC; 0 rows since the last snapshot"))
        assertTrue(lines.contains("Snapshot 0: feed_dukascopy_ticks_eurusd_m1_e55f41c8@dd2a9c92124f359de108 360 rows [accepted]"))
        assertEquals("Places no orders: market data only", lines.last())
        assertTrue(lines.none { it.startsWith("Gaps") || it.startsWith("In flight") })
    }

    @Test
    fun feedGapsInFlightAndActionsFollowTheServerState() {
        // Constructed values: the real run recorded no gaps, so this covers the gap and in-flight lines.
        val paused = QuantFeedDto(
            feedId = "qf_x", providerId = "dukascopy_ticks", instrument = "EURUSD", timeframe = "M1", status = "paused",
            start = 1796950800, cursor = 1796972400, pollS = 3600.0, settleS = 3600, rows = 300, rowsSinceSnapshot = 300,
            gaps = 2, lastNote = "recorded",
            inFlight = QuantFeedInFlightDto("qa_1", "partial", 5, 6),
            gapLog = listOf(
                QuantFeedGapDto(0, 1796961600, 1796965200, "unfetched", "timeout: ConnectTimeout"),
                QuantFeedGapDto(0, 1796965200, 1796965320, "missing_bars", "2 bar slots without quotes"),
            ),
            gapSummary = mapOf("unfetched" to QuantGapCountDto(1, 3600), "missing_bars" to QuantGapCountDto(1, 120)),
        )
        assertEquals(listOf("resume", "stop", "snapshot"), feedActions(paused))
        val lines = feedDetailLines(paused)
        assertTrue(lines.contains("In flight: qa_1 partial 5/6 chunks"))
        assertEquals(
            listOf("Gaps missing_bars: 1, 2 min in total; not filled", "Gaps unfetched: 1, 60 min in total; not filled"),
            lines.filter { it.startsWith("Gaps") },
        )
        assertTrue(lines.contains("  unfetched 2026-12-11 04:00 UTC - 2026-12-11 05:00 UTC: timeout: ConnectTimeout"))
        assertEquals(emptyList<String>(), feedActions(paused.copy(status = "stopped", rowsSinceSnapshot = 0)))
        assertEquals(listOf("snapshot"), feedActions(paused.copy(status = "stopped")))
        assertEquals(
            "WARNING: the server reports this feed places orders",
            feedDetailLines(paused.copy(placesOrders = true)).last(),
        )
    }

    @Test
    fun feedRequestValidatesWhatWasTypedAndRefusedControlsAreReadable() {
        val req = feedRequest(" binance ", "btcusdt", "m1", "0.25", "5")
        assertEquals(QuantFeedRequestDto("binance", "BTCUSDT", "M1", 0.25, 300.0), req)
        val body = discoveryJson.encodeToString(QuantFeedRequestDto.serializer(), req)
        assertTrue(body.contains("\"provider_id\":\"binance\"") && body.contains("\"poll_s\":300.0"))
        assertTrue(runCatching { feedRequest("binance", "BTCUSDT", "M1", "-1", "5") }.exceptionOrNull() is IllegalArgumentException)
        assertTrue(runCatching { feedRequest("binance", "BTCUSDT", "M1", "1", "0.5") }.exceptionOrNull() is IllegalArgumentException)
        assertTrue(runCatching { feedRequest("binance", "BTCUSDT", "M1", "x", "5") }.exceptionOrNull() is IllegalArgumentException)
        assertTrue("Live" in QuantSections && QuantSections.indexOf("Live") == QuantSections.indexOf("Acquire") + 1)

        val api = RetrofitQuantApiFactory().create("http://127.0.0.1:9/")
        val failure = runCatching { runBlocking { api.controlFeed("qf", "delete") } }.exceptionOrNull()
        assertTrue(failure is IllegalArgumentException)
        val refused = fixture("feed_snapshot_refused.json").toResponseBody("application/json".toMediaType())
        assertEquals(
            "nothing_new: no rows since snapshot feed_dukascopy_ticks_eurusd_m1_e55f41c8@dd2a9c92124f359de108",
            workflowErrorMessage(HttpException(Response.error<Any>(409, refused))),
        )
    }

    @Test
    fun unknownAcquisitionActionIsRefusedAndErrorsAreReadable() {
        val api = RetrofitQuantApiFactory().create("http://127.0.0.1:9/")
        val failure = runCatching { runBlocking { api.controlAcquisition("qa", "delete") } }.exceptionOrNull()
        assertTrue(failure is IllegalArgumentException)
        val body = """{"error":{"code":"dataset_gate_failed","message":"1 dataset(s) failed the research gate for spread_sensitive_research","request_id":"r","details":{"items":[]}}}"""
            .toResponseBody("application/json".toMediaType())
        val error = HttpException(Response.error<Any>(422, body))
        assertEquals(
            "dataset_gate_failed: 1 dataset(s) failed the research gate for spread_sensitive_research",
            workflowErrorMessage(error),
        )
    }
}

private class CapturingQuantApi : QuantApi {
    var body: JsonObject? = null
    override suspend fun createExperiment(body: JsonObject): QuantExperimentSummaryDto {
        this.body = body
        return QuantExperimentSummaryDto(experimentId = "qx_test")
    }
    override suspend fun status() = error("unused")
    override suspend fun providers() = error("unused")
    override suspend fun instruments() = error("unused")
    override suspend fun acquisitions(limit: Int) = error("unused")
    override suspend fun acquire(body: QuantAcquisitionRequestDto) = error("unused")
    override suspend fun acquisitionControl(id: String, action: String) = error("unused")
    override suspend fun feeds(limit: Int) = error("unused")
    override suspend fun feed(id: String) = error("unused")
    override suspend fun follow(body: QuantFeedRequestDto) = error("unused")
    override suspend fun feedControl(id: String, action: String) = error("unused")
    override suspend fun catalogue(instrument: String?) = error("unused")
    override suspend fun resolve(instrument: String, timeframe: String, needs: String, start: Long?, end: Long?) =
        error("unused")
    override suspend fun datasets() = error("unused")
    override suspend fun quality(datasetId: String, version: String) = error("unused")
    override suspend fun lineage(datasetId: String, version: String) = error("unused")
    override suspend fun experiments(limit: Int) = error("unused")
    override suspend fun run(experimentId: String) = error("unused")
    override suspend fun runStatus(runId: String) = error("unused")
    override suspend fun report(experimentId: String) = error("unused")
    override suspend fun compare(body: QuantComparisonRequestDto) = error("unused")
    override suspend fun microstructure(body: MicrostructureRequestDto) = error("unused")
    override suspend fun regimeTimeline(body: TimelineRequestDto) = error("unused")
    override suspend fun createReplay(body: ReplayRequestDto) = error("unused")
    override suspend fun replays(limit: Int) = error("unused")
    override suspend fun replay(replayId: String) = error("unused")
    override suspend fun replayFrames(replayId: String, fromMs: Long?, spanMs: Long, maxFrames: Int) = error("unused")
    override suspend fun costs(body: CostsRequestDto) = error("unused")
    override suspend fun focusOptions() = error("unused")
    override suspend fun focus() = error("unused")
    override suspend fun setFocus(body: QuantFocusRequestDto) = error("unused")
    override suspend fun acquireTarget(symbol: String, body: FocusAcquireRequestDto) = error("unused")
    override suspend fun crossCheck(body: CrossCheckRequestDto) = error("unused")
}

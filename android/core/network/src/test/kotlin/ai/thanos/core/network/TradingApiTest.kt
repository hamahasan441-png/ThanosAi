package ai.thanos.core.network

import kotlinx.serialization.builtins.ListSerializer
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

// Bodies are trimmed copies of /api/v1/trading responses from the Phase 13
// test backend (planted-edge fixture and a test terminal speaking the bridge
// protocol). None of them is market evidence.
class TradingApiTest {
    @Test
    fun overviewAlwaysSaysPaperOnlyAndLiveDisabled() {
        val body = """
            {"module":"trading","version":"13.0","live_trading":"disabled",
             "live_trading_reason":"hard-disabled in this build: no order path to any broker","mode":"paper_only",
             "ladder":["research_candidate","reproduced"],"capability_levels":["OHLC","TICK"],
             "risk_limits":["max_drawdown"],"status":"ready",
             "mt5":{"status":"connected","protocol":"thanos.mt5/1","order_path":"none","terminals":[]},
             "paper_accounts":{"running":1},"max_paper_accounts":4,"strategies":2,
             "kill_switch":{"switches":[{"scope":"global","target":"*","engaged":true,"reason":"fixture",
             "actor":"api:127.0.0.1","at":1796836303.18}]},
             "journal":{"intact":true,"entries":20,"head":"f938"},"workflows":"configured"}
        """.trimIndent()
        val dto = discoveryJson.decodeFromString(TradingStatusDto.serializer(), body)
        val lines = tradingOverviewLines(dto)
        assertEquals(PaperBanner, lines[0])
        assertTrue(lines[1].startsWith("Live trading disabled: hard-disabled"))
        assertTrue(lines.contains("Paper accounts: running 1 (limit 4)"))
        assertTrue(lines.contains("MT5 connected (read-only telemetry); order path: none"))
        assertTrue(lines.contains("KILL SWITCH ENGAGED: global:*"))
        assertTrue(lines.contains("Journal intact (20 entries)"))

        val off = discoveryJson.decodeFromString(
            TradingStatusDto.serializer(),
            """{"status":"not_configured","reason":"THANOS_RESEARCH_DATA_PATH is not set"}""",
        )
        val offLines = tradingOverviewLines(off)
        assertEquals("Live trading disabled: not available in this build", offLines[1])
        assertEquals("Trading not_configured: THANOS_RESEARCH_DATA_PATH is not set", offLines[2])
    }

    @Test
    fun connectionIsReportedNotInferred() {
        val notConfigured = discoveryJson.decodeFromString(
            Mt5StatusDto.serializer(),
            """{"status":"not_configured","reason":"THANOS_MT5_BRIDGE_SECRET is not set","terminals":[]}""",
        )
        assertEquals(
            "MT5 bridge not configured: THANOS_MT5_BRIDGE_SECRET is not set; order path: none",
            connectionLine(notConfigured),
        )
        val body = """
            {"status":"connected","protocol":"thanos.mt5/1","terminals":[{"terminal_id":"mt5-test","paired":true,
             "connection":"stale","last_message_age_s":31.5,"last_sync":1796836291.23,"clock_offset_ms":4100.0,
             "clock_suspect":true,"terminal":{"build":{"value":4000,"source_time":1796836290.9,"quality":"fresh"}},
             "counters":{"gaps":7,"duplicates":0,"out_of_order":1,"rejected":0},"errors":[],"pending_requests":0}]}
        """.trimIndent()
        val t = discoveryJson.decodeFromString(Mt5StatusDto.serializer(), body).terminals.single()
        val lines = terminalLines(t)
        assertEquals("mt5-test: stale, paired yes, last message 31.5 s ago", lines[0])
        assertTrue(lines.contains("STALE: no heartbeat within the timeout"))
        assertTrue(lines.contains("CLOCK SUSPECT: offset 4100 ms"))
        assertTrue(lines.contains("Messages: gaps 7, out_of_order 1"))
    }

    @Test
    fun missingAccountFieldsAreUnavailableNeverZero() {
        val body = """
            {"terminal_id":"mt5-test","connection":"connected","account":{
             "balance":{"value":1000.0,"source_time":1796836291.16,"quality":"fresh"},
             "equity":{"value":995.5,"source_time":1796836291.16,"quality":"stale"},
             "margin_level":{"value":null,"source_time":1796836291.16,"quality":"unavailable"},
             "login_hash":{"value":"abababababababababababababababab","source_time":1796836291.16,"quality":"fresh"}},
             "note":"read-only; a missing field is unavailable, never zero"}
        """.trimIndent()
        val dto = discoveryJson.decodeFromString(Mt5AccountDto.serializer(), body)
        val lines = accountLines(dto)
        assertEquals("Source: MT5 terminal mt5-test (connected); read-only", lines[0])
        assertTrue(lines.contains("margin_level: unavailable"))
        assertTrue(lines.contains("equity: 995.5 [STALE]"))
        assertTrue(lines.contains("balance: 1000.0 [fresh]"))
        assertFalse(lines.any { it.contains("password") })
        val empty = discoveryJson.decodeFromString(
            Mt5AccountDto.serializer(),
            """{"terminal_id":"t","connection":"never_connected","account":null}""",
        )
        assertEquals("No account data received yet", accountLines(empty)[1])
    }

    @Test
    fun marketDataCarriesSourceLabelAndStaleWarning() {
        val body = """
            {"terminal_id":"mt5-test","quotes":{"EURUSD":{"ask":1.08024,"bid":1.08012,"received_src":1796836291.19,
             "server_utc_offset_s":7200,"time_basis":"utc_from_current_server_offset","time_ms":1796836291190.0,
             "quality":"stale","spread":0.00012000000000012001}},"bars":{},
             "ticks":{"EURUSD":{"count":2,"last_ms":1796836291190.0}},
             "depth":{"EURUSD":{"levels":[{"price":1.08024,"side":"ask","volume":2.0},
             {"price":1.08012,"side":"bid","volume":1.5}],
             "semantics":"this broker's displayed book, not the whole market","source_time":1796836291.215}},
             "semantics":{"tick_volume":"number of price changes, not traded volume"}}
        """.trimIndent()
        val dto = discoveryJson.decodeFromString(Mt5MarketDataDto.serializer(), body)
        assertEquals(
            "EURUSD bid 1.08012 ask 1.08024 spread 0.00012 [MT5 live, stale] STALE",
            quoteLine("EURUSD", dto.quotes.getValue("EURUSD")),
        )
        assertEquals("EURUSD bid unavailable ask unavailable spread unavailable [MT5 live, unavailable]", quoteLine("EURUSD", QuoteDto()))
        assertEquals(
            "EURUSD depth: 2 levels (this broker's displayed book, not the whole market)",
            depthLine("EURUSD", dto.depth.getValue("EURUSD")),
        )
        assertEquals(
            "EURUSD source time 2026-12-09T17:11:31.190Z (basis utc_from_current_server_offset) [stale]",
            telemetryLine("EURUSD", dto.quotes.getValue("EURUSD")),
        )
        assertEquals("EURUSD source time no source time (basis unknown) [unavailable]", telemetryLine("EURUSD", QuoteDto()))
        assertEquals(
            "EURUSD 2 ticks received, current spread 0.00012",
            tickLine("EURUSD", dto.ticks.getValue("EURUSD"), dto.quotes["EURUSD"]),
        )
    }

    @Test
    fun strategiesAndEligibilityLadder() {
        val strategies = discoveryJson.decodeFromString(
            ListSerializer(StrategyDto.serializer()),
            """[{"version":"287945bb5548d51c40dc3110f80e","strategy_id":"strat_f14d46b7655c",
               "research_version_id":"f14d","parent_version":null,"name":"planted hour edge","created_by":"api",
               "created_at":1796836291.3,"verified":false,"state":"paper_eligible"}]""",
        )
        assertEquals("planted hour edge 287945bb5548 [paper_eligible] VERSION HASH MISMATCH", strategyLine(strategies[0]))
        val body = """
            {"version":"287945bb","state":"rejected",
             "ladder":["research_candidate","reproduced","purged_cv_validated"],
             "events":[{"state":"research_candidate","evidence":{"note":"registered"},"experiment_id":null,
             "actor":"api:127.0.0.1","created_at":1796836291.34},
             {"state":"rejected","evidence":{},"experiment_id":"e1","actor":"validation","created_at":1796836291.9}]}
        """.trimIndent()
        val lines = eligibilityLines(discoveryJson.decodeFromString(EligibilityDto.serializer(), body))
        assertEquals("Current state: rejected", lines[0])
        assertEquals("[x] research_candidate", lines[1])
        assertEquals("[ ] reproduced", lines[2])
        assertTrue(lines.contains("REJECTED: a new immutable version is required to try again"))
        assertEquals("No state grants permission to trade live", lines.last())
    }

    @Test
    fun paperAccountsAreLabelledAndActionsFollowStatus() {
        val body = """
            [{"account_id":"b3a7c791","name":"p1","package_version":"287945bb","risk_profile":"default@1",
              "feed":{"dataset_id":"planted","hash":"4125","label":"planted@4125e7bfb067266eb672",
              "series":"historical","type":"dataset","version":"4125e7bfb067266eb672"},
              "symbol_spec":{"symbol":"PLANTED"},"seed":0,"status":"completed","mode":"paper","cursor":8000,
              "balance":27973.27,"equity":27973.27,"max_drawdown":0.022852,"open_positions":0,"pending_orders":0,
              "closed_trades":325,"halted_reason":null,"last_bar_time":1628737200,
              "report":{"mode":"paper","return":1.797,"max_drawdown":0.022852,"closed_trades":325,"win_rate":0.7846,
              "expectancy_r":0.639,"risk_rejections":0,"execution_failures":0,"daily":[],
              "note":"simulated paper results; no broker order was sent"}}]
        """.trimIndent()
        val a = discoveryJson.decodeFromString(ListSerializer(PaperAccountDto.serializer()), body).single()
        assertEquals("[PAPER] p1 completed: equity 27973.27, DD 2.29%, 325 closed, 0 open", paperAccountLine(a))
        assertEquals("historical replay of planted@4125e7bfb067266eb672 (simulated fills)", feedLabel(a.feed))
        assertEquals("planted@4125e7bfb067266eb672", feedDataset(a.feed))
        assertTrue(paperActions(a).isEmpty())
        assertEquals(listOf("pause", "stop"), paperActions(a.copy(status = "running")))
        assertEquals(listOf("resume", "stop"), paperActions(a.copy(status = "paused")))
        assertEquals(listOf("stop"), paperActions(a.copy(status = "halted")))
        val report = paperReportLines(a.report!!)
        assertEquals("Return 179.70%, max drawdown 2.29%", report[0])
        assertEquals("simulated paper results; no broker order was sent", report.last())
    }

    @Test
    fun tradesRiskExposureKillJournalAndSimulation() {
        val trades = discoveryJson.decodeFromString(
            ListSerializer(TradeDto.serializer()),
            """[{"trade_id":"pt_34853b01f686afa3f0161752","account_id":"b3a7","states":["created","closed"],
               "state":"closed","detail":{"direction":1,"signal_index":7995,"pnl":183.97,"r_multiple":1.33,
               "exit_reason":"target"}}]""",
        )
        assertEquals("[PAPER] pt_34853b01f68 long closed pnl 183.97 1.33 R (target)", tradeLine(trades[0]))

        val profiles = discoveryJson.decodeFromString(
            RiskProfilesDto.serializer(),
            """{"profiles":[{"id":"default@1","profile_id":"default","version":1,
               "limits":{"max_risk_per_trade":0.01,"max_drawdown":0.3},"reason":"fixture","actor":"api",
               "created_at":1796836291.37}],"required_limits":{"max_risk_per_trade":[1e-05,0.05]},
               "note":"every limit is required"}""",
        )
        val risk = riskProfileLines(profiles)
        assertEquals("every limit is required", risk[0])
        assertTrue(risk.contains("  max_drawdown = 0.3"))
        assertEquals(
            "No risk profile: every paper order would be rejected",
            riskProfileLines(RiskProfilesDto())[1],
        )

        val exposure = discoveryJson.decodeFromString(
            ExposureDto.serializer(),
            """{"by_instrument":{"EURUSD":0.5},"by_currency":{},"by_asset_class":{},"gross":0.5,"net":0.5,
               "directional_concentration":1.0,"correlated":0.5,"risk_contribution":{},"aggregate_stop_risk":12.0,
               "alerts":["directional concentration 1.00"],"correlation_assumption":"all pairs estimated",
               "account_id":"b3a7","mode":"paper"}""",
        )
        val ex = exposureLines(exposure)
        assertEquals("[PAPER] gross 0.500, net 0.500, correlated 0.500 x equity", ex[0])
        assertTrue(ex.contains("ALERT: directional concentration 1.00"))

        assertEquals(listOf("No kill switch has been set"), killLines(KillStateDto()))
        val kill = discoveryJson.decodeFromString(
            KillStateDto.serializer(),
            """{"switches":[{"scope":"global","target":"*","engaged":true,"reason":"fixture",
               "actor":"api:127.0.0.1","at":1796836303.18}]}""",
        )
        assertEquals("global:* ENGAGED by api:127.0.0.1: fixture", killLines(kill)[0])
        val sent = discoveryJson.encodeToString(KillRequestDto.serializer(), KillRequestDto("global", "*", true, "operator"))
        assertTrue(sent.contains("\"scope\":\"global\"") && sent.contains("\"target\":\"*\""))

        val journal = discoveryJson.decodeFromString(
            JournalDto.serializer(),
            """{"entries":[{"seq":20,"kind":"kill_switch.engaged","subject":"global:*","payload":{"reason":"fixture"},
               "actor":"api:127.0.0.1","prev_hash":"3675","entry_hash":"75f0","created_at":1796836303.19}],
               "integrity":{"intact":false,"entries":20,"broken_at":12}}""",
        )
        val j = journalLines(journal)
        assertEquals("HASH CHAIN BROKEN at 12", j[0])
        assertEquals("#20 kill_switch.engaged global:* by api:127.0.0.1", j[1])

        val sim = discoveryJson.decodeFromString(
            SimulateDto.serializer(),
            """{"mode":"simulation","assumptions":{"spread":0.01},
               "fill":{"direction":1,"status":"filled","index":501,"price":104.667,"volume":1.0},
               "limitations":["candle path unknown: stop assumed hit before target when both are touched"],
               "exit":{"index":501,"price":105.067,"reason":"target","gross_pnl":40.0,"net_pnl":40.0}}""",
        )
        val s = simulateLines(sim)
        assertEquals("[SIMULATION] fill filled at 104.667", s[0])
        assertEquals("Exit target at 105.067, net 40.0", s[1])
        assertTrue(s[2].startsWith("Limitation: candle path unknown"))
    }

    @Test
    fun openPaperPositionsAreLabelled() {
        val dto = discoveryJson.decodeFromString(
            PaperPositionsDto.serializer(),
            """{"mode":"paper","positions":[{"trade_id":"pt_1","symbol":"PLANTED","direction":-1,"volume":1.0,
               "entry_index":10,"entry_price":101.5,"stop":102.0,"target":100.5,"account_id":"b3a7"}]}""",
        )
        assertEquals(
            listOf("[PAPER] PLANTED short 1.0 lots @ 101.5 stop 102.0 target 100.5"),
            paperPositionLines(dto),
        )
    }

    @Test
    fun experimentLineShowsReachedState() {
        val e = discoveryJson.decodeFromString(
            ListSerializer(ExperimentDto.serializer()),
            """[{"id":"18fb","kind":"trading.validation","subject":"strat_f14d:2879","dataset":"planted@4125",
               "verdict":"rejected","reasons":["purged CV"],"metrics":{"reached":"reproduced","seconds":1.2}}]""",
        )
        assertEquals("trading.validation rejected (reached reproduced) - strat_f14d:2879", experimentLine(e[0]))
    }

    @Test(expected = IllegalArgumentException::class)
    fun unknownPaperActionIsRefusedBeforeAnyCall() {
        kotlinx.coroutines.runBlocking {
            RetrofitTradingApiFactory().create("http://127.0.0.1:9/").controlPaper("a", "go_live")
        }
    }

    @Test
    fun factoryRefusesBadBaseUrl() {
        val ok = runCatching { RetrofitTradingApiFactory().create("http://10.0.2.2:8000") }
        assertTrue(ok.isSuccess)
        assertTrue(runCatching { RetrofitTradingApiFactory().create("http://example.com") }.isFailure)
    }
}

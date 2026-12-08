package ai.thanos.core.network

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class DiscoveryApiTest {
    @Test
    fun decodesBacktestChartWithNullMetric() {
        // Shape taken from POST /api/v1/discovery/backtests; profit_factor is null when infinite.
        val body = """
            {"strategy":{"version_id":"abc123","strategy_id":"strat_abc","status":"backtested"},
             "experiment_id":"e1","result":{"trades":[]},
             "chart":{"instrument":"SYNTH","timeframe":"H1","series":"synthetic","dataset":"demo@v1",
               "result_hash":"h","strategy_fingerprint":"abc123",
               "candles":[{"i":0,"t":1704067200,"o":1.0,"h":1.2,"l":0.9,"c":1.1,"v":10.0}],
               "trades":[{"trade_id":"T00001","direction":"long","signal_index":0,"entry_index":1,
                 "entry_time":1704070800,"entry_price":1.1,"exit_index":3,"exit_time":1704078000,
                 "exit_price":1.2,"exit_reason":"target","stop":1.0,"target":1.2,"size":5.0,
                 "pnl":0.5,"r_multiple":1.0}],
               "equity":[{"i":0,"t":1704067200,"equity":10000.0}],
               "drawdown":[{"i":0,"drawdown":0.0}],
               "metrics":{"trades":1.0,"profit_factor":null},
               "window":{"start":0,"stop":1}},
             "chart_matches_records":true,"chart_problems":[]}
        """.trimIndent()
        val res = discoveryJson.decodeFromString(BacktestResponseDto.serializer(), body)
        assertTrue(res.chartMatchesRecords)
        assertEquals("T00001", res.chart.trades.single().tradeId)
        assertEquals("target", res.chart.trades.single().exitReason)
        assertNull(res.chart.metrics["profit_factor"])
        assertEquals("synthetic", res.chart.series)
    }

    @Test
    fun cycleViewFlattensTheSummary() {
        val body = """
            {"cycle_id":"cyc_1","status":"completed","step":16,
             "state":{"results":{"16":{"strategies_tested":12,"adversarial_survivors":[],
               "live_trading":"not available","data_mode":"offline_historical"}}}}
        """.trimIndent()
        val view = cycleView(discoveryJson.decodeFromString(CycleDto.serializer(), body))
        assertTrue(view.finished)
        assertTrue(view.lines.contains("strategies_tested: 12"))
        assertTrue(view.lines.contains("adversarial_survivors: 0"))
    }

    @Test
    fun runningCycleIsNotFinishedAndStatusDecodes() {
        val cycle = discoveryJson.decodeFromString(
            CycleDto.serializer(),
            """{"cycle_id":"c","status":"running","step":4,"state":{}}""",
        )
        assertFalse(cycleView(cycle).finished)
        val status = discoveryJson.decodeFromString(
            DiscoveryStatusDto.serializer(),
            """{"status":"not_configured","data_mode":"offline_historical","live_trading":false,"agents":10,"steps":16,"datasets":0}""",
        )
        assertFalse(status.liveTrading)
        assertEquals(10, status.agents)
    }

    @Test(expected = IllegalArgumentException::class)
    fun specMustBeAnObject() {
        parseSpec("[1, 2]")
    }
}

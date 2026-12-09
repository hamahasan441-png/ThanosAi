package ai.thanos.core.network

import java.time.Duration
import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonNull
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.doubleOrNull
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import retrofit2.Retrofit
import retrofit2.converter.kotlinx.serialization.asConverterFactory
import retrofit2.http.Body
import retrofit2.http.GET
import retrofit2.http.POST
import retrofit2.http.Path
import retrofit2.http.Query

// ------------------------------------------------------------------ DTOs
// Field names follow /api/v1/trading (Phase 13). Every account here is a
// paper account: this build has no order path to any broker. Nothing in
// these DTOs carries a credential; the MT5 login arrives only as a keyed hash.

/** One telemetry field: a missing value is unavailable, never zero. */
@Serializable
data class TelemetryFieldDto(
    val value: JsonElement? = null,
    @SerialName("source_time") val sourceTime: Double? = null,
    val quality: String = "unavailable",
)

@Serializable
data class QuoteDto(
    val bid: Double? = null,
    val ask: Double? = null,
    @SerialName("time_ms") val timeMs: Double? = null,
    val quality: String = "unavailable",
    val spread: Double? = null,
    @SerialName("time_basis") val timeBasis: String? = null,
)

@Serializable
data class TickSummaryDto(
    val count: Int = 0,
    @SerialName("last_ms") val lastMs: Double? = null,
)

@Serializable
data class DepthLevelDto(val price: Double = 0.0, val volume: Double = 0.0, val side: String = "")

@Serializable
data class DepthDto(
    val levels: List<DepthLevelDto> = emptyList(),
    @SerialName("source_time") val sourceTime: Double? = null,
    val semantics: String = "",
)

@Serializable
data class TerminalDto(
    @SerialName("terminal_id") val terminalId: String = "",
    val paired: Boolean = false,
    val connection: String = "",
    @SerialName("last_message_age_s") val lastMessageAgeS: Double? = null,
    @SerialName("clock_offset_ms") val clockOffsetMs: Double? = null,
    @SerialName("clock_suspect") val clockSuspect: Boolean = false,
    val terminal: Map<String, TelemetryFieldDto> = emptyMap(),
    val account: Map<String, TelemetryFieldDto>? = null,
    val symbols: Map<String, Map<String, TelemetryFieldDto>> = emptyMap(),
    val quotes: Map<String, QuoteDto> = emptyMap(),
    val ticks: Map<String, TickSummaryDto> = emptyMap(),
    val depth: Map<String, DepthDto> = emptyMap(),
    val counters: Map<String, Int> = emptyMap(),
    val errors: List<JsonObject> = emptyList(),
)

@Serializable
data class Mt5StatusDto(
    val status: String = "",
    val reason: String? = null,
    val protocol: String? = null,
    val terminals: List<TerminalDto> = emptyList(),
    @SerialName("order_path") val orderPath: String = "none",
    val note: String? = null,
)

@Serializable
data class KillSwitchDto(
    val scope: String = "",
    val target: String = "",
    val engaged: Boolean = false,
    val reason: String = "",
    val actor: String = "",
    val at: Double = 0.0,
)

@Serializable
data class KillStateDto(val switches: List<KillSwitchDto> = emptyList())

@Serializable
data class JournalIntegrityDto(
    val intact: Boolean = false,
    val entries: Int = 0,
    @SerialName("broken_at") val brokenAt: Int? = null,
)

@Serializable
data class TradingStatusDto(
    val status: String = "",
    val reason: String? = null,
    val version: String = "",
    @SerialName("live_trading") val liveTrading: String = "disabled",
    @SerialName("live_trading_reason") val liveTradingReason: String = "",
    val mode: String = "paper_only",
    val ladder: List<String> = emptyList(),
    @SerialName("capability_levels") val capabilityLevels: List<String> = emptyList(),
    @SerialName("risk_limits") val riskLimits: List<String> = emptyList(),
    val mt5: Mt5StatusDto? = null,
    @SerialName("paper_accounts") val paperAccounts: Map<String, Int> = emptyMap(),
    @SerialName("max_paper_accounts") val maxPaperAccounts: Int = 0,
    val strategies: Int = 0,
    @SerialName("kill_switch") val killSwitch: KillStateDto? = null,
    val journal: JournalIntegrityDto? = null,
    val workflows: String? = null,
)

@Serializable
data class Mt5AccountDto(
    @SerialName("terminal_id") val terminalId: String = "",
    val connection: String = "",
    val account: Map<String, TelemetryFieldDto>? = null,
    val note: String = "",
)

@Serializable
data class Mt5SymbolsDto(
    @SerialName("terminal_id") val terminalId: String = "",
    val symbols: Map<String, Map<String, TelemetryFieldDto>> = emptyMap(),
)

@Serializable
data class Mt5MarketDataDto(
    @SerialName("terminal_id") val terminalId: String = "",
    val quotes: Map<String, QuoteDto> = emptyMap(),
    val ticks: Map<String, TickSummaryDto> = emptyMap(),
    val depth: Map<String, DepthDto> = emptyMap(),
    val semantics: Map<String, String> = emptyMap(),
)

@Serializable
data class StrategyDto(
    val version: String = "",
    @SerialName("strategy_id") val strategyId: String = "",
    @SerialName("parent_version") val parentVersion: String? = null,
    val name: String = "",
    @SerialName("created_at") val createdAt: Double = 0.0,
    val state: String = "",
    val verified: Boolean? = null,
)

@Serializable
data class EligibilityEventDto(
    val state: String = "",
    @SerialName("experiment_id") val experimentId: String? = null,
    val actor: String = "",
    @SerialName("created_at") val createdAt: Double = 0.0,
)

@Serializable
data class EligibilityDto(
    val version: String = "",
    val state: String = "",
    val ladder: List<String> = emptyList(),
    val events: List<EligibilityEventDto> = emptyList(),
    val note: String = "",
)

@Serializable
data class ExperimentDto(
    val id: String = "",
    val kind: String = "",
    val subject: String = "",
    val dataset: String = "",
    val verdict: String = "",
    val reasons: List<String> = emptyList(),
    val metrics: JsonObject = JsonObject(emptyMap()),
    @SerialName("created_at") val createdAt: Double = 0.0,
)

@Serializable
data class PaperReportDto(
    val mode: String = "paper",
    @SerialName("return") val totalReturn: Double? = null,
    @SerialName("max_drawdown") val maxDrawdown: Double? = null,
    @SerialName("closed_trades") val closedTrades: Int = 0,
    @SerialName("win_rate") val winRate: Double? = null,
    @SerialName("expectancy_r") val expectancyR: Double? = null,
    @SerialName("risk_rejections") val riskRejections: Int = 0,
    @SerialName("execution_failures") val executionFailures: Int = 0,
    val note: String = "",
)

@Serializable
data class PaperAccountDto(
    @SerialName("account_id") val accountId: String = "",
    val name: String = "",
    @SerialName("package_version") val packageVersion: String = "",
    @SerialName("risk_profile") val riskProfile: String = "",
    val feed: Map<String, JsonElement> = emptyMap(),
    val status: String = "",
    val mode: String = "paper",
    val cursor: Int = 0,
    val balance: Double? = null,
    val equity: Double? = null,
    @SerialName("max_drawdown") val maxDrawdown: Double? = null,
    @SerialName("open_positions") val openPositions: Int = 0,
    @SerialName("pending_orders") val pendingOrders: Int = 0,
    @SerialName("closed_trades") val closedTrades: Int = 0,
    @SerialName("halted_reason") val haltedReason: String? = null,
    @SerialName("last_bar_time") val lastBarTime: Long? = null,
    val report: PaperReportDto? = null,
)

@Serializable
data class PaperPositionsDto(val mode: String = "paper", val positions: List<JsonObject> = emptyList())

@Serializable
data class TradeDto(
    @SerialName("trade_id") val tradeId: String = "",
    @SerialName("account_id") val accountId: String = "",
    val state: String = "",
    val states: List<String> = emptyList(),
    val detail: JsonObject = JsonObject(emptyMap()),
)

@Serializable
data class RiskProfileDto(
    val id: String = "",
    @SerialName("profile_id") val profileId: String = "",
    val version: Int = 0,
    val limits: Map<String, Double> = emptyMap(),
    val reason: String = "",
)

@Serializable
data class RiskProfilesDto(
    val profiles: List<RiskProfileDto> = emptyList(),
    @SerialName("required_limits") val requiredLimits: Map<String, List<Double>> = emptyMap(),
    val note: String = "",
)

@Serializable
data class ExposureDto(
    @SerialName("account_id") val accountId: String = "",
    @SerialName("by_instrument") val byInstrument: Map<String, Double> = emptyMap(),
    @SerialName("by_currency") val byCurrency: Map<String, Double> = emptyMap(),
    val gross: Double = 0.0,
    val net: Double = 0.0,
    val correlated: Double = 0.0,
    @SerialName("directional_concentration") val directionalConcentration: Double = 0.0,
    @SerialName("aggregate_stop_risk") val aggregateStopRisk: Double = 0.0,
    val alerts: List<String> = emptyList(),
    @SerialName("correlation_assumption") val correlationAssumption: String = "",
)

@Serializable
data class KillRequestDto(
    val scope: String,
    val target: String,
    val engaged: Boolean,
    val reason: String,
)

@Serializable
data class JournalEntryDto(
    val seq: Int = 0,
    val kind: String = "",
    val subject: String = "",
    val actor: String = "",
    @SerialName("created_at") val createdAt: Double = 0.0,
)

@Serializable
data class JournalDto(
    val entries: List<JournalEntryDto> = emptyList(),
    val integrity: JournalIntegrityDto = JournalIntegrityDto(),
)

@Serializable
data class SimulateRequestDto(
    val dataset: String,
    @SerialName("signal_index") val signalIndex: Int,
    val direction: Int,
    val volume: Double,
    @SerialName("stop_distance") val stopDistance: Double,
    @SerialName("target_distance") val targetDistance: Double? = null,
    val spread: Double? = null,
)

@Serializable
data class SimulateDto(
    val mode: String = "",
    val fill: JsonObject = JsonObject(emptyMap()),
    val exit: JsonObject? = null,
    val limitations: List<String> = emptyList(),
)

interface TradingApi {
    @GET("api/v1/trading/status")
    suspend fun status(): TradingStatusDto

    @GET("api/v1/trading/mt5/status")
    suspend fun mt5Status(): Mt5StatusDto

    @GET("api/v1/trading/mt5/account")
    suspend fun mt5Account(): Mt5AccountDto

    @GET("api/v1/trading/mt5/symbols")
    suspend fun mt5Symbols(): Mt5SymbolsDto

    @GET("api/v1/trading/mt5/market-data")
    suspend fun mt5MarketData(): Mt5MarketDataDto

    @GET("api/v1/trading/strategies")
    suspend fun strategies(): List<StrategyDto>

    @GET("api/v1/trading/strategies/{version}/eligibility")
    suspend fun eligibility(@Path("version") version: String): EligibilityDto

    @GET("api/v1/trading/experiments")
    suspend fun experiments(@Query("limit") limit: Int = 20): List<ExperimentDto>

    @GET("api/v1/trading/paper/accounts")
    suspend fun paperAccounts(): List<PaperAccountDto>

    @GET("api/v1/trading/paper/accounts/{id}")
    suspend fun paperAccount(@Path("id") accountId: String): PaperAccountDto

    @POST("api/v1/trading/paper/accounts/{id}/{action}")
    suspend fun paperControl(@Path("id") accountId: String, @Path("action") action: String): PaperAccountDto

    @GET("api/v1/trading/paper/positions")
    suspend fun paperPositions(): PaperPositionsDto

    @GET("api/v1/trading/paper/trades")
    suspend fun paperTrades(@Query("limit") limit: Int = 30): List<TradeDto>

    @GET("api/v1/trading/risk/profiles")
    suspend fun riskProfiles(): RiskProfilesDto

    @GET("api/v1/trading/risk/exposure")
    suspend fun exposure(@Query("account_id") accountId: String): ExposureDto

    @GET("api/v1/trading/kill-switch")
    suspend fun killSwitch(): KillStateDto

    @POST("api/v1/trading/kill-switch")
    suspend fun setKillSwitch(@Body body: KillRequestDto): KillStateDto

    @GET("api/v1/trading/journal")
    suspend fun journal(@Query("limit") limit: Int = 30): JournalDto

    @POST("api/v1/trading/execution/simulate")
    suspend fun simulate(@Body body: SimulateRequestDto): SimulateDto
}

val PaperActions = setOf("start", "pause", "resume", "stop")

suspend fun TradingApi.controlPaper(id: String, action: String): PaperAccountDto {
    require(action in PaperActions) { "unknown paper action $action" }
    return paperControl(id, action)
}

// ---------------------------------------------------------- plain helpers
private fun plain(e: JsonElement?): String = when (e) {
    null, is JsonNull -> "unavailable"
    is JsonPrimitive -> e.content
    else -> e.toString().take(80)
}

private fun num(e: JsonElement?): Double? = (e as? JsonPrimitive)?.doubleOrNull

private fun pct(x: Double?): String = x?.let { "%.2f%%".format(it * 100) } ?: "n/a"

/** The banner shown on every Trading Center section. */
const val PaperBanner = "PAPER TRADING ONLY - simulated fills; no order reaches a broker"

fun tradingOverviewLines(s: TradingStatusDto): List<String> = buildList {
    add(PaperBanner)
    add("Live trading ${s.liveTrading}: ${s.liveTradingReason.ifBlank { "not available in this build" }}")
    if (s.status != "ready") {
        add("Trading ${s.status}: ${s.reason ?: "no reason given"}")
        return@buildList
    }
    add("Trading ${s.version}; ${s.strategies} strategy versions; workflows ${s.workflows ?: "unknown"}")
    val accounts = s.paperAccounts.entries.joinToString { "${it.key} ${it.value}" }.ifBlank { "none" }
    add("Paper accounts: $accounts (limit ${s.maxPaperAccounts})")
    s.mt5?.let { add(connectionLine(it)) }
    val engaged = s.killSwitch?.switches?.filter { it.engaged }.orEmpty()
    add(if (engaged.isEmpty()) "Kill switches: none engaged" else "KILL SWITCH ENGAGED: " + engaged.joinToString { "${it.scope}:${it.target}" })
    s.journal?.let { add(if (it.intact) "Journal intact (${it.entries} entries)" else "JOURNAL BROKEN at entry ${it.brokenAt}") }
}

/** Connection as the backend reports it; nothing is inferred on the phone. */
fun connectionLine(m: Mt5StatusDto): String {
    val base = when (m.status) {
        "not_configured" -> "MT5 bridge not configured: ${m.reason ?: "no bridge secret on the backend"}"
        "never_connected" -> "MT5: no terminal has connected"
        "awaiting_pairing" -> "MT5: a terminal said hello and waits for an operator to pair it"
        "connected" -> "MT5 connected (read-only telemetry)"
        "disconnected" -> "MT5 disconnected"
        else -> "MT5 ${m.status}"
    }
    return "$base; order path: ${m.orderPath}"
}

fun terminalLines(t: TerminalDto): List<String> = buildList {
    val age = t.lastMessageAgeS?.let { "%.1f s ago".format(it) } ?: "never"
    add("${t.terminalId}: ${t.connection}, paired ${if (t.paired) "yes" else "no"}, last message $age")
    if (t.connection == "stale") add("STALE: no heartbeat within the timeout")
    if (t.clockSuspect) add("CLOCK SUSPECT: offset ${t.clockOffsetMs?.toLong()} ms")
    val c = t.counters.filterValues { it > 0 }
    if (c.isNotEmpty()) add("Messages: " + c.entries.joinToString { "${it.key} ${it.value}" })
}

/** "equity: 995.5 [fresh]"; a missing or stale value is labelled, never shown as 0. */
fun fieldLine(name: String, f: TelemetryFieldDto): String = when (f.quality) {
    "unavailable" -> "$name: unavailable"
    "stale" -> "$name: ${plain(f.value)} [STALE]"
    else -> "$name: ${plain(f.value)} [${f.quality}]"
}

fun accountLines(a: Mt5AccountDto): List<String> = buildList {
    add("Source: MT5 terminal ${a.terminalId} (${a.connection}); read-only")
    val acct = a.account
    if (acct == null) {
        add("No account data received yet")
    } else {
        acct.toSortedMap().forEach { (k, v) -> add(fieldLine(k, v)) }
    }
}

fun quoteLine(symbol: String, q: QuoteDto): String {
    val bid = q.bid?.toString() ?: "unavailable"
    val ask = q.ask?.toString() ?: "unavailable"
    val spread = q.spread?.let { "%.5f".format(it) } ?: "unavailable"
    val stale = if (q.quality == "stale") " STALE" else ""
    return "$symbol bid $bid ask $ask spread $spread [MT5 live, ${q.quality}]$stale"
}

/** Where a quote's time came from; "unknown" is shown, not hidden. */
fun telemetryLine(symbol: String, q: QuoteDto): String {
    val basis = q.timeBasis ?: "unknown"
    val at = q.timeMs?.let { java.time.Instant.ofEpochMilli(it.toLong()).toString() } ?: "no source time"
    return "$symbol source time $at (basis $basis) [${q.quality}]"
}

fun tickLine(symbol: String, t: TickSummaryDto, q: QuoteDto?): String {
    val spread = q?.spread?.let { "%.5f".format(it) } ?: "unavailable"
    return "$symbol ${t.count} ticks received, current spread $spread"
}

fun symbolLines(symbol: String, fields: Map<String, TelemetryFieldDto>): List<String> =
    listOf("$symbol (source MT5)") + listOf(
        "digits", "point", "tick_size", "tick_value", "contract_size", "volume_min", "volume_max",
        "volume_step", "stops_level", "margin_initial", "trade_mode", "spread",
    ).mapNotNull { k -> fields[k]?.let { "  " + fieldLine(k, it) } }

fun depthLine(symbol: String, d: DepthDto): String =
    "$symbol depth: ${d.levels.size} levels (${d.semantics.ifBlank { "one broker's book" }})"

fun strategyLine(s: StrategyDto): String {
    val parent = s.parentVersion?.let { " from ${it.take(8)}" } ?: ""
    val integrity = if (s.verified == false) " VERSION HASH MISMATCH" else ""
    return "${s.name} ${s.version.take(12)}$parent [${s.state}]$integrity"
}

/** The ladder with the states this version has reached marked. */
fun eligibilityLines(e: EligibilityDto): List<String> = buildList {
    val reached = e.events.map { it.state }.toSet()
    add("Current state: ${e.state}")
    e.ladder.forEach { st -> add((if (st in reached) "[x] " else "[ ] ") + st) }
    if ("rejected" in reached) add("REJECTED: a new immutable version is required to try again")
    add(e.note.ifBlank { "No state grants permission to trade live" })
}

fun feedLabel(feed: Map<String, JsonElement>): String = when (plain(feed["type"])) {
    "dataset" -> "historical replay of ${plain(feed["label"])} (simulated fills)"
    "mt5" -> "MT5 live bars ${plain(feed["symbol"])} ${plain(feed["timeframe"])} (simulated fills)"
    else -> "unknown source"
}

/** The id@version of a dataset feed, for prefilling the simulator; null for MT5 feeds. */
fun feedDataset(feed: Map<String, JsonElement>): String? =
    if (plain(feed["type"]) == "dataset") (feed["label"] as? JsonPrimitive)?.content else null

fun paperAccountLine(a: PaperAccountDto): String {
    val equity = a.equity?.let { "%.2f".format(it) } ?: "n/a"
    val halted = a.haltedReason?.let { " HALTED: $it" } ?: ""
    return "[PAPER] ${a.name} ${a.status}: equity $equity, DD ${pct(a.maxDrawdown)}, " +
        "${a.closedTrades} closed, ${a.openPositions} open$halted"
}

/** Actions the backend accepts for an account in its current state. */
fun paperActions(a: PaperAccountDto): List<String> = when (a.status) {
    "created" -> listOf("start", "stop")
    "running" -> listOf("pause", "stop")
    "paused" -> listOf("resume", "stop")
    "halted" -> listOf("stop")
    else -> emptyList()
}

fun paperReportLines(r: PaperReportDto): List<String> = listOf(
    "Return ${pct(r.totalReturn)}, max drawdown ${pct(r.maxDrawdown)}",
    "${r.closedTrades} closed trades, win rate ${pct(r.winRate)}, expectancy " +
        (r.expectancyR?.let { "%.3f R".format(it) } ?: "n/a"),
    "Risk rejections ${r.riskRejections}, execution failures ${r.executionFailures}",
    r.note.ifBlank { "simulated paper results" },
)

fun tradeLine(t: TradeDto): String {
    val d = t.detail
    val dir = when (num(d["direction"])?.toInt()) { 1 -> "long"; -1 -> "short"; else -> "" }
    val pnl = num(d["pnl"])?.let { " pnl %.2f".format(it) } ?: ""
    val r = num(d["r_multiple"])?.let { " %.2f R".format(it) } ?: ""
    val why = (d["exit_reason"] as? JsonPrimitive)?.content?.let { " ($it)" } ?: ""
    return "[PAPER] ${t.tradeId.take(14)} $dir ${t.state}$pnl$r$why"
}

fun positionLine(p: JsonObject): String =
    "[PAPER] ${plain(p["symbol"])} ${if (num(p["direction"]) == 1.0) "long" else "short"} " +
        "${plain(p["volume"])} lots @ ${plain(p["entry_price"])} stop ${plain(p["stop"])} target ${plain(p["target"])}"

fun paperPositionLines(p: PaperPositionsDto): List<String> = p.positions.map(::positionLine)

fun riskProfileLines(r: RiskProfilesDto): List<String> = buildList {
    add(r.note.ifBlank { "Every limit is required; a missing limit rejects every order" })
    if (r.profiles.isEmpty()) add("No risk profile: every paper order would be rejected")
    r.profiles.forEach { p ->
        add("${p.id}: ${p.reason}")
        p.limits.toSortedMap().forEach { (k, v) -> add("  $k = $v") }
    }
}

fun exposureLines(e: ExposureDto): List<String> = buildList {
    add("[PAPER] gross ${"%.3f".format(e.gross)}, net ${"%.3f".format(e.net)}, correlated ${"%.3f".format(e.correlated)} x equity")
    add("Directional concentration ${"%.3f".format(e.directionalConcentration)}, stop risk ${"%.2f".format(e.aggregateStopRisk)}")
    add("Correlation: ${e.correlationAssumption.ifBlank { "unknown" }} (unknown pairs counted as fully correlated)")
    e.byInstrument.toSortedMap().forEach { (k, v) -> add("  $k ${"%.3f".format(v)}") }
    e.alerts.forEach { add("ALERT: $it") }
}

fun killLines(k: KillStateDto): List<String> =
    if (k.switches.isEmpty()) {
        listOf("No kill switch has been set")
    } else {
        k.switches.map { "${it.scope}:${it.target} ${if (it.engaged) "ENGAGED" else "released"} by ${it.actor}: ${it.reason}" }
    }

fun experimentLine(e: ExperimentDto): String {
    val reached = (e.metrics["reached"] as? JsonPrimitive)?.content
    return "${e.kind} ${e.verdict}" + (reached?.let { " (reached $it)" } ?: "") + " - ${e.subject}"
}

fun journalLines(j: JournalDto): List<String> = buildList {
    add(if (j.integrity.intact) "Hash chain intact (${j.integrity.entries} entries)" else "HASH CHAIN BROKEN at ${j.integrity.brokenAt}")
    j.entries.forEach { add("#${it.seq} ${it.kind} ${it.subject} by ${it.actor}") }
}

fun simulateLines(s: SimulateDto): List<String> = buildList {
    add("[SIMULATION] fill ${plain(s.fill["status"])} at ${plain(s.fill["price"])}" +
        ((s.fill["reason"] as? JsonPrimitive)?.content?.let { " - $it" } ?: ""))
    s.exit?.let { x ->
        add("Exit ${plain(x["reason"])} at ${plain(x["price"])}, net ${plain(x["net_pnl"])}")
    }
    s.limitations.forEach { add("Limitation: $it") }
}

fun healthLines(s: TradingStatusDto): List<String> = buildList {
    add("Backend trading module: ${s.status}")
    add("Workflow engine: ${s.workflows ?: "unknown"} (paper accounts advance in the worker)")
    s.journal?.let { add("Journal integrity: " + if (it.intact) "intact" else "BROKEN") }
    s.mt5?.terminals?.forEach { t -> addAll(terminalLines(t)) }
    add("Capability levels: ${s.capabilityLevels.joinToString()} (never promoted)")
}

class RetrofitTradingApiFactory {
    fun create(baseUrl: String): TradingApi {
        val client = OkHttpClient.Builder()
            .callTimeout(Duration.ofSeconds(30))
            .build()
        val normalized = if (baseUrl.endsWith("/")) baseUrl else "$baseUrl/"
        validateBaseUrl(normalized)
        val retrofit = Retrofit.Builder()
            .baseUrl(normalized)
            .client(client)
            .addConverterFactory(discoveryJson.asConverterFactory("application/json".toMediaType()))
            .build()
        return retrofit.create(TradingApi::class.java)
    }
}

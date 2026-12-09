package ai.thanos.app

import ai.thanos.core.network.KillRequestDto
import ai.thanos.core.network.RetrofitTradingApiFactory
import ai.thanos.core.network.SimulateRequestDto
import ai.thanos.core.network.TradingStatusDto
import ai.thanos.core.network.accountLines
import ai.thanos.core.network.connectionLine
import ai.thanos.core.network.controlPaper
import ai.thanos.core.network.depthLine
import ai.thanos.core.network.eligibilityLines
import ai.thanos.core.network.experimentLine
import ai.thanos.core.network.exposureLines
import ai.thanos.core.network.feedDataset
import ai.thanos.core.network.feedLabel
import ai.thanos.core.network.healthLines
import ai.thanos.core.network.journalLines
import ai.thanos.core.network.killLines
import ai.thanos.core.network.paperAccountLine
import ai.thanos.core.network.paperActions
import ai.thanos.core.network.paperReportLines
import ai.thanos.core.network.paperPositionLines
import ai.thanos.core.network.quoteLine
import ai.thanos.core.network.riskProfileLines
import ai.thanos.core.network.simulateLines
import ai.thanos.core.network.strategyLine
import ai.thanos.core.network.symbolLines
import ai.thanos.core.network.telemetryLine
import ai.thanos.core.network.terminalLines
import ai.thanos.core.network.tickLine
import ai.thanos.core.network.tradeLine
import ai.thanos.core.network.tradingOverviewLines
import ai.thanos.core.network.workflowErrorMessage
import ai.thanos.feature.command.PaperAccountItem
import ai.thanos.feature.command.SimulateForm
import ai.thanos.feature.command.StrategyItem
import ai.thanos.feature.command.TradingSections
import ai.thanos.feature.command.TradingUiState
import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import dagger.hilt.android.lifecycle.HiltViewModel
import java.io.IOException
import javax.inject.Inject
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.launch

@HiltViewModel
class TradingCenterViewModel @Inject constructor() : ViewModel() {
    private val api = RetrofitTradingApiFactory().create(BuildConfig.API_BASE_URL)
    private val _state = MutableStateFlow(TradingUiState())
    val state: StateFlow<TradingUiState> = _state.asStateFlow()

    init {
        refresh()
    }

    private fun update(change: (TradingUiState) -> TradingUiState) {
        _state.value = change(_state.value)
    }

    fun onSection(name: String) {
        if (name in TradingSections) update { it.copy(section = name) }
    }

    /** Each source loads on its own, so one failure shows as partial rather than as empty data. */
    fun refresh() {
        viewModelScope.launch {
            update { it.copy(view = "loading", error = null) }
            val status = try {
                api.status()
            } catch (error: Exception) {
                update {
                    it.copy(
                        view = if (error is IOException) "offline" else "error",
                        error = if (error is IOException) null else describe(error),
                    )
                }
                return@launch
            }
            val configured = status.status == "ready"
            update {
                it.copy(
                    configured = configured,
                    overview = tradingOverviewLines(status),
                    health = healthLines(status),
                    connection = status.mt5?.let { m ->
                        listOf(connectionLine(m)) + m.terminals.flatMap(::terminalLines)
                    }.orEmpty(),
                    mt5Connected = status.mt5?.status == "connected",
                )
            }
            if (!configured) {
                update { it.copy(view = "ready") }
                return@launch
            }
            failed = 0
            if (_state.value.mt5Connected) loadMt5()
            attempt {
                val list = api.strategies()
                update { s -> s.copy(strategies = list.map { StrategyItem(it.version, strategyLine(it)) }) }
            }
            _state.value.selectedStrategy?.let { v -> attempt { loadEligibility(v) } }
            attempt { loadPaper() }
            attempt {
                val trades = api.paperTrades()
                update { it.copy(trades = trades.map(::tradeLine)) }
            }
            attempt {
                val positions = paperPositionLines(api.paperPositions())
                update { it.copy(positions = positions) }
            }
            attempt {
                val risk = riskProfileLines(api.riskProfiles())
                update { it.copy(risk = risk) }
            }
            attempt {
                val experiments = api.experiments().map(::experimentLine)
                update { it.copy(experiments = experiments) }
            }
            attempt {
                val journal = journalLines(api.journal())
                update { it.copy(journal = journal) }
            }
            attempt {
                val kill = api.killSwitch()
                update { s ->
                    s.copy(
                        kill = killLines(kill),
                        killEngaged = kill.switches.any { it.scope == "global" && it.engaged },
                    )
                }
            }
            update { it.copy(view = if (failed > 0) "partial" else "ready", alerts = alerts(it, status)) }
        }
    }

    private var failed = 0

    private suspend fun attempt(block: suspend () -> Unit) {
        try {
            block()
        } catch (error: Exception) {
            failed += 1
            update { it.copy(message = describe(error)) }
        }
    }

    private suspend fun loadMt5() {
        attempt {
            val account = accountLines(api.mt5Account())
            update { it.copy(account = account) }
        }
        attempt {
            val symbols = api.mt5Symbols().symbols
            update { s -> s.copy(symbols = symbols.toSortedMap().flatMap { (k, v) -> symbolLines(k, v) }) }
        }
        attempt {
            val md = api.mt5MarketData()
            val quotes = md.quotes.toSortedMap()
            update { s ->
                s.copy(
                    marketWatch = quotes.map { (k, q) -> quoteLine(k, q) },
                    telemetry = quotes.map { (k, q) -> telemetryLine(k, q) } +
                        md.semantics.map { (k, v) -> "$k: $v" },
                    ticks = md.ticks.toSortedMap().map { (k, t) -> tickLine(k, t, md.quotes[k]) } +
                        md.depth.toSortedMap().map { (k, d) -> depthLine(k, d) },
                )
            }
        }
    }

    private suspend fun loadPaper() {
        val accounts = api.paperAccounts()
        update { s ->
            s.copy(
                accounts = accounts.map {
                    PaperAccountItem(
                        id = it.accountId,
                        line = paperAccountLine(it),
                        feed = feedLabel(it.feed),
                        report = it.report?.let(::paperReportLines).orEmpty(),
                        actions = paperActions(it),
                    )
                },
                simulate = if (s.simulate.dataset.isBlank()) {
                    s.simulate.copy(dataset = accounts.firstNotNullOfOrNull { a -> feedDataset(a.feed) }.orEmpty())
                } else {
                    s.simulate
                },
            )
        }
        val focus = accounts.firstOrNull { it.status == "running" } ?: accounts.firstOrNull()
        if (focus != null) {
            val exposure = listOf("Account ${focus.name}") + exposureLines(api.exposure(focus.accountId))
            update { it.copy(exposure = exposure) }
        } else {
            update { it.copy(exposure = emptyList()) }
        }
    }

    private suspend fun loadEligibility(version: String) {
        val lines = eligibilityLines(api.eligibility(version))
        update { it.copy(eligibility = lines) }
    }

    private fun alerts(s: TradingUiState, status: TradingStatusDto): List<String> = buildList {
        status.killSwitch?.switches?.filter { it.engaged }?.forEach { add("KILL SWITCH ENGAGED ${it.scope}:${it.target}: ${it.reason}") }
        status.journal?.takeIf { !it.intact }?.let { add("JOURNAL BROKEN at entry ${it.brokenAt}") }
        status.mt5?.terminals?.forEach { t ->
            if (t.connection == "stale") add("STALE terminal ${t.terminalId}")
            if (t.clockSuspect) add("CLOCK SUSPECT on ${t.terminalId}")
        }
        s.accounts.filter { it.line.contains("HALTED") }.forEach { add(it.line) }
        s.exposure.filter { it.startsWith("ALERT") }.forEach { add(it) }
    }

    fun onStrategy(version: String) {
        update { it.copy(selectedStrategy = version, section = "I. Strategy Eligibility", eligibility = emptyList()) }
        viewModelScope.launch {
            try {
                loadEligibility(version)
            } catch (error: Exception) {
                update { it.copy(message = describe(error)) }
            }
        }
    }

    fun paper(accountId: String, action: String) {
        viewModelScope.launch {
            try {
                val a = api.controlPaper(accountId, action)
                update { it.copy(message = "Paper account ${a.name}: ${a.status}") }
                refresh()
            } catch (error: Exception) {
                update { it.copy(message = describe(error)) }
            }
        }
    }

    fun onSimulateForm(form: SimulateForm) {
        update { it.copy(simulate = form) }
    }

    fun simulate() {
        val f = _state.value.simulate
        val request = try {
            SimulateRequestDto(
                dataset = f.dataset.trim(),
                signalIndex = f.signalIndex.trim().toInt(),
                direction = f.direction,
                volume = f.volume.trim().toDouble(),
                stopDistance = f.stopDistance.trim().toDouble(),
                targetDistance = f.targetDistance.trim().takeIf { it.isNotEmpty() }?.toDouble(),
            )
        } catch (error: NumberFormatException) {
            update { it.copy(simulation = listOf("Every number field must be a number.")) }
            return
        }
        viewModelScope.launch {
            try {
                val lines = simulateLines(api.simulate(request))
                update { it.copy(simulation = lines) }
            } catch (error: Exception) {
                update { it.copy(simulation = listOf(describe(error))) }
            }
        }
    }

    fun onKillReason(reason: String) {
        update { it.copy(killReason = reason) }
    }

    fun kill(engaged: Boolean) {
        val reason = _state.value.killReason.trim()
        if (reason.length < 3) return
        viewModelScope.launch {
            try {
                val k = api.setKillSwitch(KillRequestDto(scope = "global", target = "*", engaged = engaged, reason = reason))
                update { s ->
                    s.copy(
                        kill = killLines(k),
                        killEngaged = k.switches.any { it.scope == "global" && it.engaged },
                        killReason = "",
                        message = if (engaged) "Global kill switch engaged" else "Global kill switch released",
                    )
                }
                refresh()
            } catch (error: Exception) {
                update { it.copy(message = describe(error)) }
            }
        }
    }

    private fun describe(error: Exception): String = workflowErrorMessage(error) ?: when (error) {
        is IOException -> "Offline: the backend did not answer."
        else -> error.message ?: "The trading request failed."
    }
}

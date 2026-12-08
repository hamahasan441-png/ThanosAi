package ai.thanos.app

import ai.thanos.core.network.BacktestResponseDto
import ai.thanos.core.network.CycleRequestDto
import ai.thanos.core.network.RetrofitDiscoveryApiFactory
import ai.thanos.core.network.SyntheticDatasetRequestDto
import ai.thanos.core.network.backtestSpec
import ai.thanos.core.network.cycleStatus
import ai.thanos.feature.command.QuantCandle
import ai.thanos.feature.command.QuantDataset
import ai.thanos.feature.command.QuantLabUiState
import ai.thanos.feature.command.QuantTrade
import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import dagger.hilt.android.lifecycle.HiltViewModel
import java.io.IOException
import javax.inject.Inject
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.launch

@HiltViewModel
class QuantLabViewModel @Inject constructor() : ViewModel() {
    private val api = RetrofitDiscoveryApiFactory().create(BuildConfig.API_BASE_URL)
    private val _state = MutableStateFlow(QuantLabUiState())
    val state: StateFlow<QuantLabUiState> = _state.asStateFlow()

    init {
        refresh()
    }

    fun refresh() {
        viewModelScope.launch {
            try {
                val status = api.status()
                val datasets = if (status.status == "ok") api.datasets().datasets else emptyList()
                val items = datasets.filter { it.accepted }.map {
                    QuantDataset("${it.datasetId} ${it.instrument} ${it.timeframe} ${it.rows} bars (${it.series})",
                        it.datasetId, it.version)
                }
                _state.value = _state.value.copy(
                    loading = false,
                    offline = false,
                    error = null,
                    status = "discovery ${status.status} | ${status.dataMode} | live trading ${status.liveTrading}" +
                        " | ${status.agents} agents",
                    datasets = items,
                    selected = _state.value.selected ?: items.lastOrNull(),
                )
            } catch (error: Exception) {
                _state.value = _state.value.copy(
                    loading = false,
                    offline = error is IOException,
                    error = if (error is IOException) null else describe(error),
                )
            }
        }
    }

    fun onSelect(dataset: QuantDataset) {
        _state.value = _state.value.copy(selected = dataset)
    }

    fun onSpec(value: String) {
        _state.value = _state.value.copy(spec = value)
    }

    fun onReplay(index: Int) {
        _state.value = _state.value.copy(replayTo = index)
    }

    fun createDemo() {
        viewModelScope.launch {
            try {
                val created = api.synthetic(SyntheticDatasetRequestDto("synthetic-demo", bars = 2000, seed = 1))
                _state.value = _state.value.copy(
                    selected = QuantDataset("synthetic-demo", created.datasetId, created.version),
                    lastAction = "Synthetic dataset ${created.version} stored (not market data).",
                )
                refresh()
            } catch (error: Exception) {
                _state.value = _state.value.copy(lastAction = describe(error))
            }
        }
    }

    fun backtest() {
        val current = _state.value
        val dataset = current.selected ?: return
        viewModelScope.launch {
            _state.value = _state.value.copy(running = true)
            try {
                val res = api.backtestSpec(dataset.datasetId, dataset.version, current.spec)
                _state.value = apply(_state.value.copy(running = false), res)
            } catch (error: Exception) {
                _state.value = _state.value.copy(running = false, lastAction = describe(error))
            }
        }
    }

    fun startCycle() {
        val dataset = _state.value.selected ?: return
        viewModelScope.launch {
            try {
                val started = api.startCycle(CycleRequestDto(dataset.datasetId, dataset.version))
                repeat(240) {
                    val view = api.cycleStatus(started.cycleId)
                    _state.value = _state.value.copy(cycle = view.lines)
                    if (view.finished) return@launch
                    delay(1500)
                }
            } catch (error: Exception) {
                _state.value = _state.value.copy(cycle = listOf(describe(error)))
            }
        }
    }

    private fun apply(state: QuantLabUiState, res: BacktestResponseDto): QuantLabUiState {
        val chart = res.chart
        val candles = chart.candles.map { QuantCandle(it.i, it.o, it.h, it.l, it.c) }
        val trades = chart.trades.map {
            QuantTrade(it.tradeId, it.direction == "long", it.entryIndex, it.entryPrice, it.exitIndex, it.exitPrice,
                it.exitReason, it.stop, it.target, it.size, it.rMultiple)
        }
        val metrics = chart.metrics.entries.sortedBy { it.key }.map { (k, v) ->
            "$k: ${v?.let { "%.4f".format(it) } ?: "n/a"}"
        }
        return state.copy(
            series = chart.series,
            candles = candles,
            trades = trades,
            equity = chart.equity.map { it.i to it.equity },
            metrics = metrics,
            matchesRecords = res.chartMatchesRecords,
            replayTo = candles.lastOrNull()?.index ?: 0,
            strategyVersion = res.strategy.versionId,
            lastAction = "Strategy ${res.strategy.versionId.take(12)} is ${res.strategy.status}; " +
                "${trades.size} trades on ${chart.dataset}.",
        )
    }

    private fun describe(error: Exception): String = when (error) {
        is IOException -> "Offline: the backend did not answer."
        is IllegalArgumentException -> "Spec is not a JSON object: ${error.message}"
        else -> error.message ?: "The research request failed."
    }
}

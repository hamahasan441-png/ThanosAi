package ai.thanos.app

import ai.thanos.core.network.IntelChartRequestDto
import ai.thanos.core.network.IntelDashboardDto
import ai.thanos.core.network.ResearchRequestDto
import ai.thanos.core.network.RetrofitDiscoveryApiFactory
import ai.thanos.core.network.RetrofitIntelligenceApiFactory
import ai.thanos.core.network.ScanRequestDto
import ai.thanos.core.network.rankingLists
import ai.thanos.core.network.reportLines
import ai.thanos.feature.command.IntelAnnotation
import ai.thanos.feature.command.IntelCandle
import ai.thanos.feature.command.IntelJob
import ai.thanos.feature.command.IntelReportRef
import ai.thanos.feature.command.MarketIntelligenceUiState
import ai.thanos.feature.command.QuantDataset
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
class MarketIntelligenceViewModel @Inject constructor() : ViewModel() {
    private val api = RetrofitIntelligenceApiFactory().create(BuildConfig.API_BASE_URL)
    private val discovery = RetrofitDiscoveryApiFactory().create(BuildConfig.API_BASE_URL)
    private val _state = MutableStateFlow(MarketIntelligenceUiState())
    val state: StateFlow<MarketIntelligenceUiState> = _state.asStateFlow()

    init {
        refresh()
    }

    fun refresh() {
        viewModelScope.launch {
            try {
                val d = api.dashboard()
                val configured = d.status == "ok"
                val datasets = if (configured) {
                    discovery.datasets().datasets.filter { it.accepted }.map {
                        QuantDataset("${it.datasetId} ${it.instrument} ${it.timeframe} ${it.rows} bars (${it.series})",
                            it.datasetId, it.version)
                    }
                } else {
                    emptyList()
                }
                val jobs = (d.jobs.active + d.jobs.completed + d.jobs.failed).map {
                    IntelJob(it.jobId, it.kind, it.status, it.stage, it.progress, it.error)
                }
                val rankings = if (configured) {
                    api.rankingLists().map { r -> "${r.name} (${r.disclaimer})" to listOf(r.criteria) + r.lines }
                } else {
                    emptyList()
                }
                _state.value = _state.value.copy(
                    loading = false,
                    offline = false,
                    error = null,
                    configured = configured,
                    liveTrading = d.liveTrading,
                    dispatching = d.overview.orchestrator.dispatching,
                    paused = d.overview.orchestrator.paused,
                    datasets = datasets,
                    selected = _state.value.selected ?: datasets.lastOrNull(),
                    sections = sections(d),
                    jobs = jobs,
                    reports = d.knowledge.reports.map { IntelReportRef(it.reportId, it.subject) },
                    rankings = rankings,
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

    private fun sections(d: IntelDashboardDto): Map<String, List<String>> = mapOf(
        "A" to listOf(
            "live trading: ${d.liveTrading}",
            "datasets: ${d.overview.datasets}",
            "jobs: " + d.overview.orchestrator.counts.entries.joinToString { "${it.key} ${it.value}" },
        ),
        "B" to listOf("active ${d.jobs.active.size}, completed ${d.jobs.completed.size}, failed ${d.jobs.failed.size}"),
        "C" to d.universe.map { "${it.instrument} ${it.timeframe} ${it.rows} bars ${it.series} (${it.datasetId})" },
        "D" to d.profiles.map {
            "${it.instrument} ${it.timeframe} v${it.profileVersion.take(8)} ${it.series ?: ""}: ${it.persistence ?: "n/a"}" +
                if (it.significantTests.isNotEmpty()) " | significant: ${it.significantTests.joinToString()}" else ""
        },
        "E" to listOf("levels: " + d.patterns.levels.entries.joinToString { "${it.key} ${it.value}" }) +
            d.patterns.recent.map { "${it.instrument} ${it.name} [${it.evidenceLevel}] ${it.series ?: ""}" },
        "F" to listOf("outcomes: " + d.hypotheses.outcomes.entries.joinToString { "${it.key} ${it.value}" }) +
            d.hypotheses.recent.map { "${it.instrument} [${it.outcome}] ${it.statement}" },
        "G" to d.relationships.map { "${it.pair} ${it.relationship} r=${it.r?.let { v -> "%.3f".format(v) } ?: "n/a"}" } +
            listOf("Associations only; none is causal."),
        "I" to listOf("negative knowledge records: ${d.knowledge.negative}"),
    )

    fun onTab(tab: Int) {
        _state.value = _state.value.copy(tab = tab)
    }

    fun onSelect(dataset: QuantDataset) {
        _state.value = _state.value.copy(selected = dataset)
    }

    fun onDepth(depth: String) {
        _state.value = _state.value.copy(depth = depth)
    }

    fun research() {
        val ds = _state.value.selected ?: return
        launchAction {
            val r = api.research(ResearchRequestDto(ds.datasetId, ds.version, depth = _state.value.depth))
            if (r.created) "Research job ${r.job.jobId.take(8)} queued." else "Same research is already queued: ${r.job.jobId.take(8)}."
        }
    }

    fun scan() = launchAction {
        val r = api.scan(ScanRequestDto())
        "Autonomous scan ${r.job.jobId.take(8)} ${if (r.created) "queued" else "already queued"}."
    }

    fun autonomous(action: String) = launchAction {
        val s = api.autonomous(action)
        "Autonomous $action: workers ${if (s.dispatching) "on" else "off"}${if (s.paused) ", paused" else ""}."
    }

    fun job(id: String, action: String) = launchAction {
        val j = api.jobAction(id, action)
        "Job ${j.jobId.take(8)} is ${j.status}."
    }

    fun chart() {
        val ds = _state.value.selected ?: return
        launchAction(refreshAfter = false) {
            val c = api.chart(IntelChartRequestDto(ds.datasetId, ds.version, start = 0, end = 400))
            val start = c.range.firstOrNull() ?: 0
            val candles = c.bars.t.indices.map { i ->
                IntelCandle(start + i, c.bars.t[i], c.bars.open[i], c.bars.high[i], c.bars.low[i], c.bars.close[i])
            }
            val step = if (c.bars.t.size > 1) c.bars.t[1] - c.bars.t[0] else 3600
            _state.value = _state.value.copy(
                series = c.series,
                candles = candles,
                stepSeconds = step,
                annotations = c.annotations.map {
                    IntelAnnotation(it.annotationId, it.kind, it.label, it.index, it.visibleFrom, it.price, it.direction)
                },
                replayTo = candles.lastOrNull()?.index ?: 0,
                eventsHash = c.eventsHash,
            )
            if (c.problems.isEmpty()) "Chart: ${c.annotations.size} annotations on ${c.dataset}." else "Chart problems: ${c.problems.take(3)}"
        }
    }

    fun onReplay(index: Int) {
        _state.value = _state.value.copy(replayTo = index)
    }

    fun onFinding(index: Int) {
        _state.value = _state.value.copy(replayTo = index, tab = IntelTabsChart)
    }

    fun onKind(kind: String) {
        val k = _state.value.kinds
        _state.value = _state.value.copy(kinds = if (kind in k) k - kind else k + kind)
    }

    fun report(id: String) = launchAction(refreshAfter = false) {
        val r = api.report(id)
        _state.value = _state.value.copy(report = reportLines(r))
        "Report ${r.reportHash.take(12)}: ${r.subject}"
    }

    private fun launchAction(refreshAfter: Boolean = true, block: suspend () -> String) {
        viewModelScope.launch {
            try {
                val message = block()
                _state.value = _state.value.copy(lastAction = message)
                if (refreshAfter) refresh()
            } catch (error: Exception) {
                _state.value = _state.value.copy(lastAction = describe(error))
            }
        }
    }

    private fun describe(error: Exception): String = when (error) {
        is IOException -> "Offline: the backend did not answer."
        else -> error.message ?: "The research request failed."
    }

    private companion object {
        const val IntelTabsChart = 9
    }
}

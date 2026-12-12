package ai.thanos.app

import ai.thanos.core.network.AmqiProgramRequestDto
import ai.thanos.core.network.BacktestResponseDto
import ai.thanos.core.network.RetrofitAmqiApiFactory
import ai.thanos.core.network.amqiStatusLines
import ai.thanos.core.network.calibrationLine
import ai.thanos.core.network.controlProgram
import ai.thanos.core.network.gradeIsWeak
import ai.thanos.core.network.opportunityLine
import ai.thanos.core.network.programActions
import ai.thanos.core.network.programLine
import ai.thanos.core.network.programResultLines
import ai.thanos.core.network.recommendationLine
import ai.thanos.core.network.recordDetailLines
import ai.thanos.core.network.recordLine
import ai.thanos.core.network.CycleRequestDto
import ai.thanos.core.network.ExperimentKinds
import ai.thanos.core.network.QuantAcquisitionRequestDto
import ai.thanos.core.network.QuantComparisonRequestDto
import ai.thanos.core.network.QuantSections
import ai.thanos.core.network.RetrofitQuantApiFactory
import ai.thanos.core.network.RetrofitDiscoveryApiFactory
import ai.thanos.core.network.SyntheticDatasetRequestDto
import ai.thanos.core.network.backtestSpec
import ai.thanos.core.network.acquisitionLine
import ai.thanos.core.network.comparisonLines
import ai.thanos.core.network.controlAcquisition
import ai.thanos.core.network.controlFeed
import ai.thanos.core.network.createExperimentFrom
import ai.thanos.core.network.cycleStatus
import ai.thanos.core.network.datasetLine
import ai.thanos.core.network.feedActions
import ai.thanos.core.network.feedDetailLines
import ai.thanos.core.network.feedLine
import ai.thanos.core.network.feedRequest
import ai.thanos.core.network.ResolveNeeds
import ai.thanos.core.network.catalogueHoldings
import ai.thanos.core.network.catalogueLines
import ai.thanos.core.network.resolveLines
import ai.thanos.core.network.instrumentLine
import ai.thanos.core.network.lineageLines
import ai.thanos.core.network.CostsRequestDto
import ai.thanos.core.network.MicrostructureRequestDto
import ai.thanos.core.network.ReplayFramesDto
import ai.thanos.core.network.costsLines
import ai.thanos.core.network.eventLines
import ai.thanos.core.network.frameText
import ai.thanos.core.network.nextSpeed
import ai.thanos.core.network.replayChart
import ai.thanos.core.network.replayRequest
import ai.thanos.core.network.replayLines
import ai.thanos.core.network.utcMsText
import ai.thanos.core.network.TimelineRequestDto
import ai.thanos.core.network.microstructureLines
import ai.thanos.core.network.timelineBands
import ai.thanos.core.network.timelineLines
import ai.thanos.core.network.vpinSeries
import ai.thanos.core.network.RetrofitInfinityApiFactory
import ai.thanos.core.network.RetrofitIntelligenceApiFactory
import ai.thanos.core.network.latestSnapshot
import ai.thanos.core.network.physicsGaugeText
import ai.thanos.core.network.physicsGauges
import ai.thanos.core.network.physicsLines
import ai.thanos.core.network.physicsRequest
import ai.thanos.core.network.priceLine
import ai.thanos.core.network.priceLineText
import ai.thanos.core.network.snapshotChartRequest
import ai.thanos.feature.command.PhysicsGauge
import ai.thanos.feature.command.PriceLineView
import ai.thanos.core.network.providerLine
import ai.thanos.core.network.qualityLines
import ai.thanos.core.network.quantSectionOrDefault
import ai.thanos.core.network.quantViewState
import ai.thanos.core.network.reportLines
import ai.thanos.core.network.statusLines
import ai.thanos.core.network.workflowErrorMessage
import ai.thanos.core.network.CrossCheckRequestDto
import ai.thanos.core.network.FocusAcquireRequestDto
import ai.thanos.core.network.FocusTargetDto
import ai.thanos.core.network.QuantDatasetDto
import ai.thanos.core.network.QuantFocusOptionsDto
import ai.thanos.core.network.QuantFocusRequestDto
import ai.thanos.core.network.addFocusTarget
import ai.thanos.core.network.crossCheckDatasets
import ai.thanos.core.network.crossCheckLines
import ai.thanos.core.network.focusAcquireLines
import ai.thanos.core.network.focusLabel
import ai.thanos.core.network.focusSourceLines
import ai.thanos.core.network.focusTimeframes
import ai.thanos.feature.command.AcquisitionForm
import ai.thanos.feature.command.FocusState
import ai.thanos.feature.command.AmqiProgramItem
import ai.thanos.feature.command.AmqiRecordItem
import ai.thanos.feature.command.AmqiState
import ai.thanos.feature.command.FeedForm
import ai.thanos.feature.command.QuantAcquisitionItem
import ai.thanos.feature.command.QuantExperimentItem
import ai.thanos.feature.command.QuantFeedItem
import ai.thanos.feature.command.QuantCandle
import ai.thanos.feature.command.QuantDataset
import ai.thanos.feature.command.QuantLabUiState
import ai.thanos.feature.command.QuantTrade
import ai.thanos.feature.command.QuantWorkspaceState
import ai.thanos.feature.command.RegimeBand
import ai.thanos.feature.command.RegimeSpan
import ai.thanos.feature.command.ReplayMarkView
import ai.thanos.feature.command.ReplayPlayerState
import ai.thanos.feature.command.ReplayPoint
import ai.thanos.feature.command.ResolveForm
import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import dagger.hilt.android.lifecycle.HiltViewModel
import java.io.IOException
import javax.inject.Inject
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.launch

@HiltViewModel
class QuantLabViewModel @Inject constructor() : ViewModel() {
    private val api = RetrofitDiscoveryApiFactory().create(BuildConfig.API_BASE_URL)
    private val quant = RetrofitQuantApiFactory().create(BuildConfig.API_BASE_URL)
    // M23 analyses run synchronously on the backend; on a phone they can take minutes.
    private val analysis = RetrofitQuantApiFactory().create(BuildConfig.API_BASE_URL, callTimeoutSeconds = 300)
    private var liquidityJob: Job? = null
    private var regimesJob: Job? = null
    private var physicsJob: Job? = null
    private var feedJob: Job? = null
    // M26: the physics profile computes its surrogates synchronously; a chart is bars only.
    private val infinity = RetrofitInfinityApiFactory().create(BuildConfig.API_BASE_URL, callTimeoutSeconds = 300)
    private val charts = RetrofitIntelligenceApiFactory().create(BuildConfig.API_BASE_URL)
    private var replayJob: Job? = null
    private var playJob: Job? = null
    private var replayId: String? = null
    private var page: ReplayFramesDto? = null
    private val amqi = RetrofitAmqiApiFactory().create(BuildConfig.API_BASE_URL)
    // M27: the research focus as the server holds it, its options and the stored datasets.
    private var focusOptions: QuantFocusOptionsDto? = null
    /** The message the last workspace load put on screen, so a later clean load can clear it. */
    private var loadMessage = ""
    private var focusTargets: List<FocusTargetDto> = emptyList()
    private var quantDatasets: List<QuantDatasetDto> = emptyList()
    private val _state = MutableStateFlow(
        QuantLabUiState(workspace = QuantWorkspaceState(sections = QuantSections, experimentKinds = ExperimentKinds)),
    )
    val state: StateFlow<QuantLabUiState> = _state.asStateFlow()

    init {
        refresh()
    }

    fun refresh() {
        loadWorkspace()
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

    // ------------------------------------------------------------ workspace (sections A-E)
    private fun ws(change: (QuantWorkspaceState) -> QuantWorkspaceState) {
        _state.value = _state.value.copy(workspace = change(_state.value.workspace))
    }

    fun onSection(name: String) {
        ws { it.copy(section = quantSectionOrDefault(name)) }
    }

    /** Loads every list independently so one failure shows as partial, not as empty. */
    fun loadWorkspace() {
        viewModelScope.launch {
            ws { it.copy(view = "loading") }
            var failures = 0
            var offline = false
            var firstError: String? = null
            suspend fun <T> attempt(block: suspend () -> T): T? = try {
                block()
            } catch (error: Exception) {
                failures += 1
                if (error is IOException) offline = true else if (firstError == null) firstError = describe(error)
                null
            }
            val status = attempt { quant.status() }
            val configured = status?.status == "configured"
            val providers = if (configured) attempt { quant.providers().providers } else null
            val instruments = if (configured) attempt { quant.instruments().instruments } else null
            val datasets = if (configured) attempt { quant.datasets().datasets } else null
            val options = if (configured) attempt { quant.focusOptions() } else null
            val focus = if (configured) attempt { quant.focus() } else null
            options?.let { focusOptions = it }
            focus?.let { focusTargets = it.targets }
            datasets?.let { quantDatasets = it }
            val acquisitions = if (configured) attempt { quant.acquisitions().acquisitions } else null
            val feeds = if (configured) attempt { quant.feeds().feeds } else null
            val catalogue = if (configured) attempt { quant.catalogue() } else null
            val experiments = if (configured) attempt { quant.experiments().experiments } else null
            val amqiStatus = attempt { amqi.status() }
            val amqiOn = amqiStatus?.status == "configured"
            val opps = if (amqiOn) attempt { amqi.opportunities() } else null
            val programs = if (amqiOn) attempt { amqi.programs().programs } else null
            val records = if (amqiOn) attempt { amqi.knowledge().records } else null
            val calibrations = if (amqiOn) attempt { amqi.calibration().calibrations } else null
            val allFailed = failures > 0 && status == null
            ws { cur ->
                cur.copy(
                    view = quantViewState(
                        loading = false,
                        offline = offline && allFailed,
                        error = if (allFailed) firstError ?: "unreachable" else null,
                        items = (providers?.size ?: 0) + (datasets?.size ?: 0),
                        partial = failures > 0 && !allFailed,
                    ),
                    status = status?.let(::statusLines).orEmpty(),
                    focus = focusState(cur.focus),
                    providers = providers.orEmpty().map(::providerLine),
                    instruments = instruments.orEmpty().map(::instrumentLine),
                    datasets = datasets.orEmpty().map {
                        QuantDataset(datasetLine(it), it.datasetId, it.version)
                    },
                    acquisitions = acquisitions.orEmpty().map {
                        QuantAcquisitionItem(
                            id = it.acquisitionId,
                            label = acquisitionLine(it),
                            cancellable = it.status in setOf("queued", "running") && !it.cancelRequested,
                            resumable = it.status in setOf("partial", "failed", "cancelled"),
                        )
                    },
                    followable = status?.followableProviders.orEmpty(),
                    feeds = feeds.orEmpty().map { QuantFeedItem(it.feedId, feedLine(it), feedActions(it)) },
                    catalogue = catalogue?.let(::catalogueHoldings).orEmpty().map(::catalogueLines),
                    catalogueSources = catalogue?.entries.orEmpty().count { it.sources.isNotEmpty() },
                    resolveNeeds = ResolveNeeds,
                    experiments = experiments.orEmpty().map {
                        QuantExperimentItem(
                            it.experimentId,
                            "${it.name} (${it.kind}) config ${it.configHash.take(12)}" +
                                (it.repeatOf?.let { r -> " repeat of $r" } ?: ""),
                        )
                    },
                    amqi = cur.amqi.copy(
                        status = amqiStatus?.let(::amqiStatusLines).orEmpty(),
                        configured = amqiOn,
                        opportunities = opps?.opportunities.orEmpty().map(::opportunityLine),
                        recommendations = opps?.dataRecommendations.orEmpty().map(::recommendationLine),
                        programs = programs.orEmpty().map {
                            AmqiProgramItem(it.programId, programLine(it), programResultLines(it), programActions(it))
                        },
                        records = records.orEmpty().map {
                            AmqiRecordItem(it.recordId, recordLine(it), gradeIsWeak(it.evidenceGrade))
                        },
                        calibration = calibrations.orEmpty().take(1).map(::calibrationLine),
                    ),
                    message = nextWorkspaceMessage(cur.message, loadMessage, firstError, offline && allFailed)
                        .also { loadMessage = if (firstError != null) it else "" },
                )
            }
        }
    }

    fun inspect(dataset: QuantDataset) {
        viewModelScope.launch {
            val lines = mutableListOf("${dataset.datasetId}@${dataset.version}")
            try {
                lines += qualityLines(quant.quality(dataset.datasetId, dataset.version))
            } catch (error: Exception) {
                lines += "Quality unavailable: ${describe(error)}"
            }
            try {
                lines += lineageLines(quant.lineage(dataset.datasetId, dataset.version))
            } catch (error: Exception) {
                lines += "Lineage unavailable: ${describe(error)}"
            }
            ws { it.copy(datasetDetail = lines) }
        }
    }

    // ------------------------------------------------- M23: liquidity and regimes
    /** A later choice cancels an earlier one, so an old result never replaces a newer one. */
    fun liquidity(dataset: QuantDataset) {
        liquidityJob?.cancel()
        liquidityJob = viewModelScope.launch {
            ws { it.copy(liquidity = listOf("Computing on ${dataset.label}; this can take a minute."), vpin = emptyList()) }
            val (lines, series) = try {
                val m = analysis.microstructure(MicrostructureRequestDto(dataset.datasetId, dataset.version))
                microstructureLines(m) to vpinSeries(m)
            } catch (error: CancellationException) {
                throw error
            } catch (error: Exception) {
                listOf("Liquidity unavailable: ${describe(error)}") to emptyList()
            }
            ws { it.copy(liquidity = lines, vpin = series) }
        }
    }

    fun regimes(dataset: QuantDataset) {
        regimesJob?.cancel()
        regimesJob = viewModelScope.launch {
            ws {
                it.copy(regimes = listOf("Computing on ${dataset.label}; this can take a minute."),
                    regimeBands = emptyList(), regimesFor = dataset.label)
            }
            val (lines, bands) = try {
                val t = analysis.regimeTimeline(TimelineRequestDto(dataset.datasetId, dataset.version))
                timelineLines(t) to timelineBands(t).map { b ->
                    RegimeBand(b.name, b.causal, b.spans.map { (from, to, st) -> RegimeSpan(from, to, st) }, b.marks)
                }
            } catch (error: CancellationException) {
                throw error
            } catch (error: Exception) {
                listOf("Regime timeline unavailable: ${describe(error)}") to emptyList()
            }
            ws { it.copy(regimes = lines, regimeBands = bands) }
        }
    }

    // ------------------------------------------------------ M26: market physics
    fun physics(dataset: QuantDataset) {
        physicsJob?.cancel()
        physicsJob = viewModelScope.launch {
            ws {
                it.copy(physics = listOf("Computing on ${dataset.label} against 19 surrogates; this can take minutes."),
                    physicsGauges = emptyList(), physicsFor = dataset.label)
            }
            val (lines, gauges) = try {
                val p = infinity.physicsProfile(physicsRequest(dataset.datasetId, dataset.version))
                physicsLines(p) to physicsGauges(p).map {
                    PhysicsGauge(it.name, it.z, it.reliable, physicsGaugeText(it), it.meaning)
                }
            } catch (error: CancellationException) {
                throw error
            } catch (error: Exception) {
                listOf("Physics profile unavailable: ${describe(error)}") to emptyList()
            }
            ws { it.copy(physics = lines, physicsGauges = gauges) }
        }
    }

    // ------------------------------------------------------ M24: tick replay
    fun replayLatency(text: String) {
        ws { it.copy(replayLatency = text.filter(Char::isDigit).take(5)) }
    }

    /** Replays the Backtest rule on the dataset's stored quotes, then loads its first page and costs. */
    fun replay(dataset: QuantDataset) {
        replayJob?.cancel()
        playJob?.cancel()
        replayJob = viewModelScope.launch {
            ws { it.copy(replay = listOf("Replaying on ${dataset.label}; this can take a minute."),
                player = ReplayPlayerState()) }
            val latency = _state.value.workspace.replayLatency.toIntOrNull() ?: 250
            val lines = mutableListOf<String>()
            try {
                val r = analysis.createReplay(
                    replayRequest(dataset.datasetId, dataset.version, _state.value.spec, latency),
                )
                replayId = r.replayId
                lines += replayLines(r)
                val first = r.trades.firstOrNull()?.entryMs?.let { it - it % 3_600_000 }
                showPage(analysis.replayFrames(r.replayId, fromMs = first))
            } catch (error: CancellationException) {
                throw error
            } catch (error: Exception) {
                lines += "Replay unavailable: ${describe(error)}"
            }
            try {
                lines += costsLines(analysis.costs(CostsRequestDto(dataset.datasetId, dataset.version)))
            } catch (error: CancellationException) {
                throw error
            } catch (error: Exception) {
                lines += "Measured costs unavailable: ${describe(error)}"
            }
            ws { it.copy(replay = lines) }
        }
    }

    private fun showPage(p: ReplayFramesDto, cursor: Int = 0) {
        page = p
        drawCursor(cursor, playing = false)
    }

    private fun drawCursor(cursor: Int, playing: Boolean) {
        val p = page ?: return
        val at = cursor.coerceIn(0, (p.frames.size - 1).coerceAtLeast(0))
        val chart = replayChart(p, at)
        ws {
            it.copy(player = it.player.copy(
                ready = true,
                frames = p.frames.size,
                cursor = at,
                playing = playing,
                bid = chart.bid.map { (x, y) -> ReplayPoint(x, y) },
                ask = chart.ask.map { (x, y) -> ReplayPoint(x, y) },
                marks = chart.marks.map { m -> ReplayMarkView(m.x, m.y, m.entry, m.direction > 0) },
                now = frameText(p, at),
                page = "${utcMsText(p.fromMs)} - ${utcMsText(p.toMs)}: ${p.quotes} quotes; " +
                    "prices %.5f - %.5f".format(chart.low, chart.high),
                events = eventLines(p),
                canPrev = p.prevFromMs != null,
                canNext = p.nextFromMs != null,
            ))
        }
    }

    fun play() {
        val p = page ?: return
        if (playJob?.isActive == true) {
            playJob?.cancel()
            drawCursor(_state.value.workspace.player.cursor, playing = false)
            return
        }
        playJob = viewModelScope.launch {
            var at = _state.value.workspace.player.cursor
            if (at >= p.frames.size - 1) at = 0
            while (at < p.frames.size - 1) {
                at = (at + _state.value.workspace.player.speed).coerceAtMost(p.frames.size - 1)
                drawCursor(at, playing = true)
                delay(250)
            }
            drawCursor(at, playing = false)
        }
    }

    fun speed() {
        ws { it.copy(player = it.player.copy(speed = nextSpeed(it.player.speed))) }
    }

    fun scrub(fraction: Float) {
        val p = page ?: return
        playJob?.cancel()
        drawCursor((fraction * (p.frames.size - 1)).toInt(), playing = false)
    }

    /** -1: the previous hour, +1: the next hour of the replay. */
    fun replayPage(step: Int) {
        val id = replayId ?: return
        val from = (if (step < 0) page?.prevFromMs else page?.nextFromMs) ?: return
        playJob?.cancel()
        viewModelScope.launch {
            try {
                showPage(analysis.replayFrames(id, fromMs = from))
            } catch (error: CancellationException) {
                throw error
            } catch (error: Exception) {
                ws { it.copy(player = it.player.copy(now = "Page unavailable: ${describe(error)}")) }
            }
        }
    }

    // ------------------------------------------------------------ M27 research focus
    private fun focusState(cur: FocusState): FocusState {
        val o = focusOptions ?: return cur.copy(loaded = false)
        val labels = focusTargets.map(::focusLabel)
        return cur.copy(
            pairs = o.instruments.map { it.instrument },
            timeframes = o.instruments.associate { i -> i.instrument to i.timeframes.map { it.timeframe } },
            maxTargets = o.maxTargets,
            targets = labels,
            sources = focusTargets.associate { focusLabel(it) to focusSourceLines(o, it) },
            loaded = true,
        )
    }

    private fun refreshFocus() {
        ws { it.copy(focus = focusState(it.focus)) }
    }

    private fun target(label: String): FocusTargetDto? = focusTargets.firstOrNull { focusLabel(it) == label }

    /** The chosen target fills the acquisition, feed and resolve forms. */
    private fun prefill(t: FocusTargetDto) {
        ws {
            it.copy(
                form = it.form.copy(instrument = t.instrument, timeframe = t.timeframe),
                feedForm = it.feedForm.copy(instrument = t.instrument, timeframe = t.timeframe),
                resolveForm = it.resolveForm.copy(instrument = t.instrument, timeframe = t.timeframe),
            )
        }
    }

    fun onFocusPair(pair: String) {
        ws {
            val tfs = focusOptions?.let { o -> focusTimeframes(o, pair) }.orEmpty()
            val keep = it.focus.timeframe.takeIf { tf -> tf in tfs } ?: ""
            it.copy(focus = it.focus.copy(pair = pair, timeframe = keep))
        }
    }

    fun onFocusTimeframe(timeframe: String) {
        ws { it.copy(focus = it.focus.copy(timeframe = timeframe)) }
    }

    private fun putFocus(targets: List<FocusTargetDto>, done: String) {
        viewModelScope.launch {
            try {
                focusTargets = quant.setFocus(QuantFocusRequestDto(targets)).targets
                refreshFocus()
                ws { it.copy(message = done) }
            } catch (error: Exception) {
                ws { it.copy(message = describe(error)) }
            }
        }
    }

    fun addTarget() {
        val f = _state.value.workspace.focus
        val t = FocusTargetDto(f.pair, f.timeframe)
        addFocusTarget(focusTargets, t, f.maxTargets).fold(
            onSuccess = {
                prefill(t)
                putFocus(it, "Target ${focusLabel(t)} set. Research outside the targets is refused.")
            },
            onFailure = { e -> ws { it.copy(message = e.message.orEmpty()) } },
        )
    }

    fun removeTarget(label: String) {
        putFocus(focusTargets.filterNot { focusLabel(it) == label }, "Target $label removed.")
    }

    fun acquireTarget(label: String) {
        val t = target(label) ?: return
        prefill(t)
        viewModelScope.launch {
            try {
                val res = quant.acquireTarget(t.instrument, FocusAcquireRequestDto())
                ws { it.copy(focus = it.focus.copy(acquireLines = focusAcquireLines(res))) }
                loadWorkspace()
            } catch (error: Exception) {
                ws { it.copy(focus = it.focus.copy(acquireLines = listOf(describe(error)))) }
            }
        }
    }

    fun crossCheck(label: String) {
        val t = target(label) ?: return
        val refs = crossCheckDatasets(quantDatasets, t.instrument)
        if (refs.isEmpty()) {
            ws { it.copy(focus = it.focus.copy(crossCheckFor = label, crossCheck = listOf("No stored ${t.instrument} dataset yet; acquire the target first."))) }
            return
        }
        ws { it.copy(focus = it.focus.copy(crossCheckFor = label, crossCheck = listOf("Comparing ${refs.size} sources..."))) }
        viewModelScope.launch {
            val lines = try {
                crossCheckLines(analysis.crossCheck(CrossCheckRequestDto(t.instrument, refs)))
            } catch (error: Exception) {
                listOf(describe(error))
            }
            ws { it.copy(focus = it.focus.copy(crossCheck = lines)) }
        }
    }

    fun onForm(form: AcquisitionForm) {
        ws { it.copy(form = form) }
    }

    fun acquire() {
        val f = _state.value.workspace.form
        viewModelScope.launch {
            try {
                val created = quant.acquire(
                    QuantAcquisitionRequestDto(f.provider, f.instrument.uppercase(), f.timeframe.uppercase(), f.start, f.end),
                )
                val verb = if (created.created) "Queued" else "Already known:"
                ws { it.copy(message = "$verb ${acquisitionLine(created.acquisition)}") }
                loadWorkspace()
            } catch (error: Exception) {
                ws { it.copy(message = describe(error)) }
            }
        }
    }

    fun controlAcquisition(id: String, action: String) {
        viewModelScope.launch {
            try {
                val a = quant.controlAcquisition(id, action)
                ws { it.copy(message = "${action.replaceFirstChar(Char::uppercase)}: ${acquisitionLine(a)}") }
                loadWorkspace()
            } catch (error: Exception) {
                ws { it.copy(message = describe(error)) }
            }
        }
    }

    fun onFeedForm(form: FeedForm) {
        ws { it.copy(feedForm = form) }
    }

    fun follow() {
        val f = _state.value.workspace.feedForm
        viewModelScope.launch {
            try {
                val request = feedRequest(
                    f.provider, f.instrument, f.timeframe, f.backfillDays, f.pollMinutes, f.extendsLabel, f.until,
                )
                val created = quant.follow(request)
                val verb = if (created.created) "Following" else "Already followed:"
                ws { it.copy(message = "$verb ${feedLine(created.feed)}") }
                loadWorkspace()
            } catch (error: IllegalArgumentException) {
                ws { it.copy(message = error.message.orEmpty()) }
            } catch (error: Exception) {
                ws { it.copy(message = describe(error)) }
            }
        }
    }

    fun onResolveForm(form: ResolveForm) {
        ws { it.copy(resolveForm = form) }
    }

    fun resolve() {
        val r = _state.value.workspace.resolveForm
        viewModelScope.launch {
            try {
                val needs = ResolveNeeds.filter { it in r.needs }.joinToString(",")
                val res = quant.resolve(r.instrument.trim().uppercase(), r.timeframe.trim().uppercase(), needs)
                ws { it.copy(resolve = resolveLines(res)) }
            } catch (error: Exception) {
                ws { it.copy(resolve = listOf("Resolve failed: ${describe(error)}")) }
            }
        }
    }

    fun controlFeed(id: String, action: String) {
        viewModelScope.launch {
            try {
                val f = quant.controlFeed(id, action)
                val verb = if (action == "snapshot") "Snapshot requested" else action.replaceFirstChar(Char::uppercase)
                ws { it.copy(message = "$verb: ${feedLine(f)}") }
                loadWorkspace()
            } catch (error: Exception) {
                ws { it.copy(message = describe(error)) }
            }
        }
    }

    /** Opens a feed and, when it has a snapshot, the newest snapshot's price line (M26). */
    fun openFeed(id: String) {
        feedJob?.cancel()
        feedJob = viewModelScope.launch {
            val f = try {
                quant.feed(id)
            } catch (error: CancellationException) {
                throw error
            } catch (error: Exception) {
                ws { it.copy(feedDetail = listOf("Feed unavailable: ${describe(error)}"), liveDataset = null,
                    livePrice = null, livePriceText = "") }
                return@launch
            }
            val snap = latestSnapshot(f)
            val ds = snap?.let { QuantDataset("${it.datasetId}@${it.version}", it.datasetId, it.version) }
            ws { it.copy(feedDetail = feedDetailLines(f), liveDataset = ds, livePrice = null,
                livePriceText = if (snap == null) "" else "Loading the price line") }
            if (snap == null) return@launch
            val (line, text) = try {
                val chart = charts.chart(snapshotChartRequest(snap))
                val pl = priceLine(chart)
                if (pl == null) {
                    null to "Fewer than two closed bars in this snapshot; no line is drawn."
                } else {
                    PriceLineView(pl.points.map { (x, y) -> ReplayPoint(x, y) }, priceLineText(pl)) to priceLineText(pl)
                }
            } catch (error: CancellationException) {
                throw error
            } catch (error: Exception) {
                null to "Price line unavailable: ${describe(error)}"
            }
            ws { it.copy(livePrice = line, livePriceText = text) }
        }
    }

    fun choose(key: String) {
        ws { it.copy(chosen = if (key in it.chosen) it.chosen - key else it.chosen + key) }
    }

    fun onKind(kind: String) {
        ws { it.copy(experimentKind = kind) }
    }

    fun onSpread(value: String) {
        ws { it.copy(spread = value) }
    }

    fun createExperiment() {
        val cur = _state.value
        val w = cur.workspace
        val spread = w.spread.trim().takeIf { it.isNotEmpty() }?.toDoubleOrNull()
        if (w.spread.isNotBlank() && spread == null) {
            ws { it.copy(message = "Spread must be a number, or blank for observed spreads.") }
            return
        }
        val datasets = w.chosen.map { it.substringBefore('@') to it.substringAfter('@') }
        viewModelScope.launch {
            try {
                val e = quant.createExperimentFrom(w.experimentKind, w.experimentKind, datasets, cur.spec, spread)
                val repeat = e.repeatOf?.let { " (repeat of $it; not new evidence)" } ?: ""
                ws { it.copy(message = "Experiment ${e.experimentId} created$repeat") }
                loadWorkspace()
            } catch (error: Exception) {
                ws { it.copy(message = describe(error)) }
            }
        }
    }

    fun runExperiment(id: String) {
        viewModelScope.launch {
            try {
                var run = quant.run(id)
                repeat(400) {
                    ws {
                        it.copy(run = listOfNotNull(
                            "Run ${run.runId} ${run.status} ${run.unitsDone}/${run.unitsTotal} units",
                            run.error,
                        ))
                    }
                    if (run.status !in setOf("queued", "running")) {
                        if (run.status == "completed") report(id)
                        return@launch
                    }
                    delay(2000)
                    run = quant.runStatus(run.runId)
                }
            } catch (error: Exception) {
                ws { it.copy(run = listOf(describe(error))) }
            }
        }
    }

    fun report(id: String) {
        viewModelScope.launch {
            try {
                val lines = reportLines(quant.report(id))
                ws { it.copy(report = lines, section = "Reports") }
            } catch (error: Exception) {
                ws { it.copy(message = describe(error)) }
            }
        }
    }

    fun toggleCompare(id: String) {
        ws { it.copy(compare = if (id in it.compare) it.compare - id else it.compare + id) }
    }

    fun compare() {
        val ids = _state.value.workspace.compare.toList()
        if (ids.size < 2) return
        viewModelScope.launch {
            try {
                val lines = comparisonLines(quant.compare(QuantComparisonRequestDto(ids)))
                ws { it.copy(comparison = lines) }
            } catch (error: Exception) {
                ws { it.copy(message = describe(error)) }
            }
        }
    }

    // ------------------------------------------------------------ section F: AMQI X
    private fun startAmqi(request: AmqiProgramRequestDto) {
        viewModelScope.launch {
            try {
                val created = amqi.createProgram(request)
                val verb = if (created.created) "Queued" else "Already known:"
                ws { it.copy(message = "$verb ${programLine(created.program)}") }
                loadWorkspace()
            } catch (error: Exception) {
                ws { it.copy(message = describe(error)) }
            }
        }
    }

    /** The director picks the studies; the app does not choose by profit or by anything else. */
    fun startAmqiProgram() = startAmqi(AmqiProgramRequestDto(name = "android"))

    fun startAmqiCalibration() = startAmqi(AmqiProgramRequestDto(name = "android-calibration", calibrate = true))

    fun controlAmqi(id: String, action: String) {
        viewModelScope.launch {
            try {
                val p = amqi.controlProgram(id, action)
                ws { it.copy(message = "${action.replaceFirstChar(Char::uppercase)}: ${programLine(p)}") }
                loadWorkspace()
            } catch (error: Exception) {
                ws { it.copy(message = describe(error)) }
            }
        }
    }

    fun openAmqiRecord(id: String) {
        viewModelScope.launch {
            val lines = try {
                recordDetailLines(amqi.record(id))
            } catch (error: Exception) {
                listOf("Record unavailable: ${describe(error)}")
            }
            ws { it.copy(amqi = it.amqi.copy(recordDetail = lines)) }
        }
    }

    private fun describe(error: Exception): String = workflowErrorMessage(error) ?: when (error) {
        is IOException -> "Offline: the backend did not answer."
        is IllegalArgumentException -> "Spec is not a JSON object: ${error.message}"
        else -> error.message ?: "The research request failed."
    }
}

/**
 * The workspace message after a load. A load error replaces it; a clean load clears an error
 * that an earlier load put there (an "unauthenticated" from before sign-in must not stay on
 * screen), and keeps a message that an action wrote.
 */
internal fun nextWorkspaceMessage(current: String, lastLoadMessage: String, loadError: String?, allOffline: Boolean): String =
    when {
        allOffline -> ""
        loadError != null -> loadError
        lastLoadMessage.isNotEmpty() && current == lastLoadMessage -> ""
        else -> current
    }

package ai.thanos.app

import ai.thanos.core.network.AcquireBestRequestDto
import ai.thanos.core.network.CommandApi
import ai.thanos.core.network.CommandSummaryDto
import ai.thanos.core.network.FocusRunDto
import ai.thanos.core.network.ImproveSummaryDto
import ai.thanos.core.network.IdeaRequestBody
import ai.thanos.core.network.RetrofitIdeaLabApiFactory
import ai.thanos.core.network.QuantTestRequestDto
import ai.thanos.core.network.QuantTestRecordDto
import ai.thanos.core.network.RetrofitCommandApiFactory
import ai.thanos.core.network.TestReportDto
import ai.thanos.core.network.defaultAssumptions
import ai.thanos.core.network.improveSummaryFrom
import ai.thanos.core.network.reportView
import ai.thanos.core.network.strategyRefDna
import ai.thanos.core.network.strategyRefIdea
import ai.thanos.core.network.strategyRefSpec
import ai.thanos.feature.command.AiBar
import ai.thanos.feature.command.AiMark
import ai.thanos.feature.command.CommandHomeActions
import ai.thanos.feature.command.CommandHomeState
import ai.thanos.feature.command.CommandImproveActions
import ai.thanos.feature.command.CommandImproveState
import ai.thanos.feature.command.CommandLabActions
import ai.thanos.feature.command.CommandLabForm
import ai.thanos.feature.command.CommandLabState
import ai.thanos.feature.command.CommandLatestReport
import ai.thanos.feature.command.QuantTestItem
import ai.thanos.feature.command.TestReportUiView
import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import dagger.hilt.android.lifecycle.HiltViewModel
import java.io.IOException
import javax.inject.Inject
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.collect
import kotlinx.coroutines.launch

private fun testItem(t: QuantTestRecordDto): QuantTestItem = QuantTestItem(
    id = t.id,
    title = "${t.instrument} ${t.timeframe} ${t.window}" + if (t.depth.isNotBlank()) " · ${t.depth}" else "",
    stage = t.stage.ifBlank { "queued" },
    state = t.effectiveState.ifBlank { "queued" },
    progress = t.progress,
    detail = listOfNotNull(t.error, t.verdict.takeIf { it.isNotBlank() }, t.reportHash?.let { "hash ${it.take(12)}" }).joinToString(" · "),
)

private fun reportUi(dto: TestReportDto): TestReportUiView {
    val v = reportView(dto)
    return TestReportUiView(
        testId = v.testId.ifBlank { dto.testId },
        reportHash = v.reportHash,
        deterministicHash = v.deterministicHash,
        symbol = v.symbol, timeframe = v.timeframe, window = v.window, verdict = v.verdict,
        dataLines = v.dataLines, performanceLines = v.performanceLines, riskLines = v.riskLines,
        costLines = v.costLines, stressLines = v.stressLines, limitationLines = v.limitationLines,
        equity = v.equity,
        priceBars = v.priceBars.map { AiBar(it.index, it.open, it.high, it.low, it.close) },
        priceMarks = v.priceMarks.map { AiMark(it.index, it.price, it.entry, it.long) },
        priceDescription = v.priceDescription,
        histogram = v.histogram, regimeNote = v.regimeNote,
        maxDrawdown = v.maxDrawdown, winRate = v.winRate, trades = v.trades,
        source = v.source, singleSource = v.singleSource,
    )
}

@HiltViewModel
class CommandHomeViewModel @Inject constructor(
    private val tokens: KeystoreTokenStore,
) : ViewModel() {
    private val api: CommandApi = RetrofitCommandApiFactory().create(BuildConfig.API_BASE_URL)
    private val _state = MutableStateFlow(CommandHomeState())
    val state: StateFlow<CommandHomeState> = _state.asStateFlow()

    init {
        refresh()
        // CP-057: keep the shell's AI core and connection status on real state.
        viewModelScope.launch { state.collect { ShellStatus.sync(it) } }
    }

    fun refresh() {
        viewModelScope.launch {
            _state.value = _state.value.copy(backend = "starting", offline = false)
            try {
                val summary: CommandSummaryDto = api.commandSummary()
                _state.value = _state.value.copy(
                    backend = "running",
                    backendDetail = summary.status,
                    targets = summary.targets.map { "${it.instrument} ${it.timeframe}" }
                        .ifEmpty { summary.focus.flatMap { f -> f.targets.map { "${it.instrument} ${it.timeframe}" } } },
                    robust = summary.robust, rejected = summary.rejected, running = summary.running,
                    latest = summary.latestReport?.takeIf { it.id.isNotBlank() }?.let { t ->
                        CommandLatestReport(
                            testId = t.id, symbol = t.instrument, timeframe = t.timeframe, window = t.window,
                            verdict = t.verdict, maxDrawdown = "-", winRate = "-", trades = "-",
                        )
                    },
                    loaded = true, offline = false,
                )
            } catch (e: IOException) {
                _state.value = _state.value.copy(backend = "failed", backendDetail = "Backend not answering", offline = true)
            } catch (e: Exception) {
                _state.value = _state.value.copy(backend = "failed", backendDetail = e.message ?: "Backend not answering", offline = true)
            }
        }
    }

    fun runFocus() {
        viewModelScope.launch {
            _state.value = _state.value.copy(message = "Running the focus: acquire, follow, programme…")
            try {
                val out: FocusRunDto = api.focusRun()
                _state.value = _state.value.copy(message = out.message.ifBlank { "Focus run ${out.state}" })
                refresh()
            } catch (e: Exception) {
                _state.value = _state.value.copy(message = e.message ?: "The focus run was refused")
            }
        }
    }

    val actions = CommandHomeActions(
        onRefresh = ::refresh,
        onRun = ::runFocus,
        onSetFocus = ::refresh,
        onOpenModels = ::refresh,
        onMore = {},
        onSettings = {},
        onOpenReport = {},
    )
}

@HiltViewModel
class CommandLabViewModel @Inject constructor(
    private val tokens: KeystoreTokenStore,
) : ViewModel() {
    private val api: CommandApi = RetrofitCommandApiFactory().create(BuildConfig.API_BASE_URL)
    private val _state = MutableStateFlow(CommandLabState())
    val state: StateFlow<CommandLabState> = _state.asStateFlow()

    init { refresh() }

    fun onForm(form: CommandLabForm) { _state.value = _state.value.copy(form = form, message = "") }

    fun refresh() {
        viewModelScope.launch {
            try {
                val list = api.tests().tests
                _state.value = _state.value.copy(tests = list.map(::testItem), offline = false)
            } catch (e: IOException) {
                _state.value = _state.value.copy(offline = true, message = "Backend not answering. Nothing is shown rather than a guess.")
            } catch (e: Exception) {
                _state.value = _state.value.copy(message = e.message ?: "The tests could not be loaded")
            }
        }
    }

    fun submit() {
        val f = _state.value.form
        val ref = when (f.strategyKind) {
            "spec" -> if (f.strategyValue.isBlank()) null else runCatching { strategyRefSpec(f.strategyValue) }.getOrElse {
                _state.value = _state.value.copy(message = "The strategy spec is not valid JSON")
                return
            }
            "dna" -> strategyRefDna(f.strategyValue)
            "idea" -> strategyRefIdea(f.ideaCandidateId)
            else -> null
        }
        viewModelScope.launch {
            _state.value = _state.value.copy(submitting = true, message = "")
            try {
                val created = api.createTest(
                    QuantTestRequestDto(
                        instrument = f.instrument, timeframe = f.timeframe, window = f.window,
                        strategyRef = ref, riskPerTrade = 0.01, assumptions = defaultAssumptions(), depth = f.depth,
                    ),
                )
                _state.value = _state.value.copy(
                    submitting = false,
                    tests = listOf(testItem(created)) + _state.value.tests.filterNot { it.id == created.id },
                    message = "Test accepted by the backend (${created.id}).",
                )
                refresh()
            } catch (e: Exception) {
                _state.value = _state.value.copy(
                    submitting = false,
                    message = e.message ?: "The test request was refused; nothing was run.",
                )
            }
        }
    }

    fun openTest(id: String) {
        viewModelScope.launch {
            try {
                val dto = api.report(id)
                _state.value = _state.value.copy(selectedTestId = id, report = ai.thanos.feature.command.TestReportUi(reportUi(dto)))
            } catch (e: Exception) {
                _state.value = _state.value.copy(message = e.message ?: "The report is not ready")
            }
        }
    }

    fun closeReport() { _state.value = _state.value.copy(report = null, selectedTestId = null) }

    fun reproduce(id: String) {
        viewModelScope.launch {
            try {
                val out = api.reproduce(id)
                _state.value = _state.value.copy(
                    message = if (out.same) "Reproduced: the deterministic hash matches (${out.deterministicHash.take(12)})."
                    else out.message.ifBlank { "Reproduced: hashes differ; the report records both." },
                )
            } catch (e: Exception) {
                _state.value = _state.value.copy(message = e.message ?: "Reproduce failed")
            }
        }
    }

    fun share(view: TestReportUiView) {
        // The activity route writes the PNG to cacheDir/share and opens ACTION_SEND.
        _state.value = _state.value.copy(message = "Preparing the share card…")
    }

    val actions = CommandLabActions(
        onForm = ::onForm, onSubmit = ::submit, onOpenTest = ::openTest,
        onRefresh = ::refresh, onReproduce = ::reproduce, onBack = ::closeReport, onShare = ::share,
    )
}

@HiltViewModel
class CommandImproveViewModel @Inject constructor(
    private val tokens: KeystoreTokenStore,
) : ViewModel() {
    private val api: CommandApi = RetrofitCommandApiFactory().create(BuildConfig.API_BASE_URL)
    private val ideaApi = RetrofitIdeaLabApiFactory().create(BuildConfig.API_BASE_URL)
    private val _state = MutableStateFlow(CommandImproveState())
    val state: StateFlow<CommandImproveState> = _state.asStateFlow()

    init { refresh() }

    fun onProposalText(text: String) { _state.value = _state.value.copy(proposalText = text.take(4000), message = "") }

    private fun lines(items: List<kotlinx.serialization.json.JsonElement>): List<String> = items.map { el ->
        val o = el as? kotlinx.serialization.json.JsonObject
        if (o == null) el.toString()
        else listOfNotNull(
            (o["title"] ?: o["reason"] ?: o["summary"] ?: o["name"])?.let { (it as? kotlinx.serialization.json.JsonPrimitive)?.content },
            (o["verdict"] ?: o["state"] ?: o["id"])?.let { (it as? kotlinx.serialization.json.JsonPrimitive)?.content },
        ).joinToString(" · ").ifBlank { el.toString().take(160) }
    }

    fun refresh() {
        viewModelScope.launch {
            try {
                val dto: ImproveSummaryDto = improveSummaryFrom(api.improveSummary())
                _state.value = _state.value.copy(
                    failures = lines(dto.failures),
                    negativeKnowledge = lines(dto.negativeKnowledge),
                    eligibleParents = lines(dto.eligibleParents),
                    openProposals = lines(dto.openProposals),
                    canMutate = dto.canMutate && dto.eligibleParents.isNotEmpty(),
                    gateReason = dto.gateReason,
                    notes = dto.notes,
                    loaded = true,
                )
            } catch (e: Exception) {
                _state.value = _state.value.copy(loaded = true, message = e.message ?: "The improve summary could not be loaded")
            }
        }
    }

    fun submitProposal() {
        val text = _state.value.proposalText.trim()
        if (text.isEmpty() || _state.value.submitting) return
        viewModelScope.launch {
            _state.value = _state.value.copy(submitting = true, message = "")
            try {
                // Preserve the user's complete wording as a real Idea Lab draft.
                // The backend remains responsible for authorization and validation.
                val title = text.lineSequence().first().trim().take(300).ifBlank { "Command hypothesis" }
                val created = ideaApi.createIdea(
                    IdeaRequestBody(
                        title = title,
                        description = text,
                        submit = false,
                    ),
                )
                _state.value = _state.value.copy(
                    submitting = false,
                    proposalText = "",
                    message = "Saved in Idea Lab as a draft: ${created.title.ifBlank { title }} · ID ${created.ideaId}. Open Infinity → Ideas to formalize it; no test or approval was started.",
                )
                refresh()
            } catch (e: Exception) {
                _state.value = _state.value.copy(
                    submitting = false,
                    message = e.message ?: "Idea Lab refused the draft; the text was kept so you can retry.",
                )
            }
        }
    }

    fun mutate() {
        if (!_state.value.canMutate) return
        _state.value = _state.value.copy(
            message = "Mutation needs a robust Strategy DNA parent through the M15 gate; the Lab tab shows eligible parents from the backend.",
        )
    }

    val actions = CommandImproveActions(
        onProposalText = ::onProposalText, onSubmitProposal = ::submitProposal,
        onMutate = ::mutate, onRefresh = ::refresh,
    )
}

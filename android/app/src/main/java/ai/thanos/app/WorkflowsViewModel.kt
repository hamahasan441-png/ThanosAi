package ai.thanos.app

import ai.thanos.core.network.RetrofitWorkflowApiFactory
import ai.thanos.core.network.WorkflowRunDto
import ai.thanos.core.network.WorkflowSystemDto
import ai.thanos.core.network.controlRun
import ai.thanos.core.network.decideApproval
import ai.thanos.core.network.executeWithoutInputs
import ai.thanos.core.network.outputsText
import ai.thanos.core.network.workflowErrorMessage
import ai.thanos.feature.command.WorkflowApprovalItem
import ai.thanos.feature.command.WorkflowItem
import ai.thanos.feature.command.WorkflowRunItem
import ai.thanos.feature.command.WorkflowsUiState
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
class WorkflowsViewModel @Inject constructor() : ViewModel() {
    private val api = RetrofitWorkflowApiFactory().create(BuildConfig.API_BASE_URL)
    private val _state = MutableStateFlow(WorkflowsUiState())
    val state: StateFlow<WorkflowsUiState> = _state.asStateFlow()

    init {
        refresh()
    }

    fun onOperator(value: String) {
        _state.value = _state.value.copy(operator = value.take(OperatorMax))
    }

    fun refresh() {
        viewModelScope.launch {
            val keep = _state.value
            if (keep.system.isEmpty() && keep.error == null) {
                _state.value = keep.copy(loading = true)
            }
            try {
                val system = api.system()
                val workflows = api.workflows().workflows
                val runs = api.runs().runs
                val approvals = api.approvals().approvals
                val schedules = api.schedules().schedules
                _state.value = _state.value.copy(
                    loading = false,
                    error = null,
                    system = systemLines(system),
                    workflows = workflows.map {
                        WorkflowItem(
                            id = it.id,
                            label = "${it.name} (${it.id} v${it.latestVersion})" +
                                if (it.enabled) "" else " disabled",
                            enabled = it.enabled,
                        )
                    },
                    runs = runs.map(::runItem),
                    approvals = approvals.map {
                        WorkflowApprovalItem(
                            id = it.id,
                            label = "${it.action} [${it.risk} risk] run ${it.executionId} step ${it.stepId}: " +
                                it.reason,
                        )
                    },
                    schedules = schedules.map {
                        "${it.name}: ${it.kind} -> ${it.workflowId}" + if (it.enabled) "" else " (disabled)"
                    },
                )
                _state.value.selectedRun?.let { loadSteps(it) }
            } catch (error: Exception) {
                _state.value = _state.value.copy(loading = false, error = describe(error))
            }
        }
    }

    fun execute(workflowId: String) = act {
        val result = api.executeWithoutInputs(workflowId)
        val verb = if (result.created) "Started" else "Already running"
        "$verb run ${result.run.id} (${result.run.status})."
    }

    fun runAction(runId: String, action: String) = act {
        val run = api.controlRun(runId, action, operator())
        "Run ${run.id} is ${run.status}."
    }

    fun decide(approvalId: String, approve: Boolean) = act {
        val approval = api.approvals().approvals.firstOrNull { it.id == approvalId }
            ?: return@act "Approval $approvalId is no longer pending."
        val decided = api.decideApproval(approval, approve, operator())
        "Approval ${decided.id} is ${decided.status}."
    }

    fun selectRun(runId: String) {
        if (_state.value.selectedRun == runId) {
            _state.value = _state.value.copy(selectedRun = null, steps = emptyList())
            return
        }
        _state.value = _state.value.copy(selectedRun = runId, steps = listOf("Loading steps."))
        viewModelScope.launch { loadSteps(runId) }
    }

    private suspend fun loadSteps(runId: String) {
        val lines = try {
            api.steps(runId).steps.map { step ->
                val attempts = step.attempts.joinToString(", ") { a ->
                    "#${a.attempt} ${a.kind} ${a.status}" + (a.durationMs?.let { " ${it}ms" } ?: "") +
                        (a.errorCategory?.let { " ($it)" } ?: "")
                }
                val uncertain = if (step.outcomeUncertain) " OUTCOME UNCERTAIN" else ""
                val error = step.error?.let { " — ${it.category}: ${it.message}" } ?: ""
                "${step.stepId} [${step.type}] ${step.status}$uncertain$error" +
                    if (attempts.isEmpty()) "" else " | $attempts"
            }
        } catch (error: Exception) {
            listOf(describe(error))
        }
        if (_state.value.selectedRun == runId) {
            _state.value = _state.value.copy(steps = lines)
        }
    }

    private fun operator(): String = _state.value.operator.trim()

    private fun act(block: suspend () -> String) {
        if (_state.value.busy) return
        viewModelScope.launch {
            _state.value = _state.value.copy(busy = true)
            val message = try {
                block()
            } catch (error: Exception) {
                describe(error)
            }
            _state.value = _state.value.copy(busy = false, message = message)
            refresh()
        }
    }

    private fun systemLines(s: WorkflowSystemDto): List<String> {
        val queue = when (s.queue.mode) {
            "redis" -> if (s.queue.status == "unavailable") {
                "queue redis UNAVAILABLE: ${s.queue.reason}"
            } else {
                "queue redis: length ${s.queue.length ?: 0}, pending ${s.queue.pending ?: 0}"
            }
            else -> "queue ${s.queue.mode} (workers claim from the database)"
        }
        val workers = if (s.workers.isEmpty()) {
            "no workers registered: runs stay queued until a worker starts"
        } else {
            s.workers.joinToString("; ") { w ->
                "${w.id} ${w.status} ${w.queueMode} x${w.concurrency}" +
                    (w.heartbeatAgeS?.let { " heartbeat ${"%.0f".format(it)}s ago" } ?: "")
            }
        }
        val runs = s.executionsByStatus.entries.joinToString(", ") { "${it.key} ${it.value}" }.ifEmpty { "none" }
        return listOfNotNull(
            "database ${s.database}; $queue",
            "workers (${s.activeWorkers} active): $workers",
            "runs: $runs",
            "approvals pending ${s.approvalsPending}; outbox backlog ${s.outboxBacklog}; " +
                "dead letters ${s.deadLettersOpen}",
            "authenticated ${s.authenticated}; live trading ${s.liveTrading}",
            s.note,
        )
    }

    private fun runItem(run: WorkflowRunDto): WorkflowRunItem {
        val error = run.error?.let { " — ${it.category}: ${it.message}" } ?: ""
        val outputs = outputsText(run, OutputsMax).let { if (it.isEmpty()) "" else " outputs $it" }
        return WorkflowRunItem(
            id = run.id,
            label = "${run.workflowId} v${run.version} ${run.status} (${run.trigger}) ${run.id}$error$outputs",
            canPause = run.status in Pausable,
            canResume = run.status == "paused",
            canCancel = run.status !in Terminal,
        )
    }

    private fun describe(error: Exception): String = when (error) {
        is IOException -> "Offline: the backend did not answer."
        else -> workflowErrorMessage(error) ?: error.message ?: "The workflow request failed."
    }

    private companion object {
        const val OperatorMax = 64
        const val OutputsMax = 160
        val Pausable = setOf("queued", "running", "waiting", "waiting_approval", "retrying")
        val Terminal = setOf("completed", "failed", "cancelled", "timed_out")
    }
}

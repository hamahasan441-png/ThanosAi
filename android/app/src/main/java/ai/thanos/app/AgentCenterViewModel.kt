package ai.thanos.app

import ai.thanos.core.network.RetrofitAgentsApiFactory
import ai.thanos.feature.command.AgentCenterUiState
import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import dagger.hilt.android.lifecycle.HiltViewModel
import javax.inject.Inject
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.launch

@HiltViewModel
class AgentCenterViewModel @Inject constructor() : ViewModel() {
    private val api = RetrofitAgentsApiFactory().create(BuildConfig.API_BASE_URL)
    private val _state = MutableStateFlow(AgentCenterUiState())
    val state: StateFlow<AgentCenterUiState> = _state.asStateFlow()

    init {
        refresh()
    }

    fun onObjective(value: String) {
        _state.value = _state.value.copy(objective = value)
    }

    fun submit() {
        val objective = _state.value.objective.trim()
        if (objective.isEmpty() || _state.value.submitting) {
            return
        }
        viewModelScope.launch {
            _state.value = _state.value.copy(submitting = true)
            try {
                val run = api.start(ai.thanos.core.network.RunRequestDto(objective))
                val errors = run.tasks.mapNotNull { task ->
                    task.error?.let { "${task.agentId}: $it" }
                }
                val detail = if (errors.isEmpty()) "" else " " + errors.joinToString("; ")
                _state.value = _state.value.copy(
                    submitting = false,
                    lastRun = "Run ${run.runId} status ${run.status}. consensus ${run.consensus}.$detail",
                )
                refresh()
            } catch (error: Exception) {
                _state.value = _state.value.copy(
                    submitting = false,
                    lastRun = error.message ?: "The run request failed.",
                )
            }
        }
    }

    private fun refresh() {
        viewModelScope.launch {
            val keep = _state.value
            if (keep.agents.isEmpty() && keep.error == null) {
                _state.value = keep.copy(loading = true)
            }
            try {
                val catalog = api.catalog()
                val runs = api.runs()
                val approvals = api.approvals()
                val health = api.health()
                val current = _state.value
                _state.value = current.copy(
                    loading = false,
                    error = null,
                    langgraph = catalog.langgraph,
                    agents = catalog.agents.map { "${it.id} — ${it.name} (${it.health})" },
                    runs = if (runs.runs.isEmpty()) {
                        "No runs in this process."
                    } else {
                        runs.runs.joinToString("\n") { "${it.runId}: ${it.status}" }
                    },
                    approvals = if (approvals.approvals.isEmpty()) {
                        "No approvals."
                    } else {
                        approvals.approvals.joinToString("\n") {
                            "${it.approvalId}: ${it.status} ${it.toolId} authenticated=${it.approverAuthenticated}"
                        }
                    },
                    health = "orchestrator ${health.orchestrator}; mt5 ${health.mt5}; " +
                        "live_trading ${health.liveTrading}",
                )
            } catch (error: Exception) {
                _state.value = _state.value.copy(
                    loading = false,
                    error = error.message ?: "The agent catalog request failed.",
                )
            }
        }
    }
}

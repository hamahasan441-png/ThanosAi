package ai.thanos.app

import ai.thanos.core.network.DebugRequestDto
import ai.thanos.core.network.EngineeringDecisionDto
import ai.thanos.core.network.EngineeringRunRequestDto
import ai.thanos.core.network.RetrofitEngineeringApiFactory
import ai.thanos.feature.command.EngineeringCenterUiState
import ai.thanos.feature.command.PendingApproval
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
class EngineeringCenterViewModel @Inject constructor() : ViewModel() {
    private val api = RetrofitEngineeringApiFactory().create(BuildConfig.API_BASE_URL)
    private val _state = MutableStateFlow(EngineeringCenterUiState())
    val state: StateFlow<EngineeringCenterUiState> = _state.asStateFlow()

    init {
        refresh()
    }

    fun onSection(value: String) {
        _state.value = _state.value.copy(section = value)
    }

    fun onRequest(value: String) {
        _state.value = _state.value.copy(request = value)
    }

    fun onDebugInput(value: String) {
        _state.value = _state.value.copy(debugInput = value)
    }

    fun submit() {
        val current = _state.value
        val project = current.selectedProject ?: return
        val request = current.request.trim()
        if (request.isEmpty() || current.submitting) return
        viewModelScope.launch {
            _state.value = _state.value.copy(submitting = true)
            try {
                val run = api.start(EngineeringRunRequestDto(project, request))
                _state.value = _state.value.copy(
                    submitting = false,
                    request = "",
                    lastAction = "Run ${run.runId} is ${run.status}.",
                )
                refresh()
            } catch (error: Exception) {
                _state.value = _state.value.copy(submitting = false, lastAction = describe(error))
            }
        }
    }

    fun analyze() {
        val text = _state.value.debugInput
        if (text.isBlank()) return
        viewModelScope.launch {
            try {
                val result = api.debug(DebugRequestDto(_state.value.selectedProject, text))
                _state.value = _state.value.copy(
                    debugResult = listOf(
                        "${result.failure.kind}: ${result.failure.message}",
                    ) + result.hypotheses.map {
                        "${it.status} (${"%.2f".format(it.score)}): ${it.statement} " +
                            "Verify: ${it.verification}"
                    },
                )
            } catch (error: Exception) {
                _state.value = _state.value.copy(debugResult = listOf(describe(error)))
            }
        }
    }

    fun decide(approvalId: String, approve: Boolean) {
        viewModelScope.launch {
            try {
                val decided = api.decide(
                    approvalId,
                    EngineeringDecisionDto(if (approve) "approve" else "reject"),
                )
                _state.value = _state.value.copy(
                    lastAction = "Approval ${decided.approvalId} ${decided.status}.",
                )
                refresh()
            } catch (error: Exception) {
                _state.value = _state.value.copy(lastAction = describe(error))
            }
        }
    }

    fun refresh() {
        viewModelScope.launch {
            _state.value = _state.value.copy(loading = true, offline = false, error = null)
            try {
                val health = api.health()
                val projects = api.projects().projects
                val runs = api.runs().runs
                val approvals = api.approvals().approvals
                val workspaces = api.workspaces().workspaces
                val selected = _state.value.selectedProject?.takeIf { id ->
                    projects.any { it.projectId == id }
                } ?: projects.firstOrNull { it.error == null }?.projectId
                val latest = runs.firstOrNull()?.let { api.run(it.runId) }
                val git = selected?.let { api.git(it) }
                _state.value = _state.value.copy(
                    loading = false,
                    health = "sandbox ${health.sandbox.runtime} " +
                        (if (health.sandbox.available) "available" else "unavailable") +
                        "; network ${health.sandbox.network}; model ${health.modelCaller}; " +
                        "memory ${health.memory}; authenticated ${health.authenticated}",
                    sandboxBlocked = if (health.sandbox.available) null else health.sandbox.reason,
                    projects = projects.map {
                        it.error?.let { code -> "${it.name}: $code" }
                            ?: "${it.name} (${it.projectId}) ${it.branch ?: "detached"} " +
                            "${it.head?.take(8) ?: "no commit"}" +
                            if (it.dirty) " — ${it.uncommitted} uncommitted" else ""
                    },
                    selectedProject = selected,
                    runs = runs.map { "${it.runId}: ${it.status} — ${it.request.take(80)}" },
                    approvals = approvals.map {
                        PendingApproval(it.approvalId, "${it.kind} for run ${it.runId}")
                    },
                    review = latest?.review?.findings?.map {
                        "${it.severity}${if (it.accepted) " (accepted)" else ""} " +
                            "${it.path}:${it.line ?: "-"} ${it.message}"
                    } ?: emptyList(),
                    evidence = latest?.evidence?.map {
                        "${it.scope} ${it.command.joinToString(" ")}: ${it.status} — " +
                            (it.reason ?: it.outputSummary)
                    } ?: emptyList(),
                    diff = latest?.diff ?: "",
                    git = git?.let { view ->
                        listOf("${view.branch ?: "detached"} @ ${view.head?.take(8)}", view.writes) +
                            view.log.map { "${it.commit.take(8)} ${it.subject}" }
                    } ?: emptyList(),
                    workspaces = workspaces.map {
                        "${it.workspaceId} ${it.branch} ${it.status}" +
                            if (it.sourceDirty) " (source had uncommitted edits)" else ""
                    },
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

    private fun describe(error: Exception): String = when (error) {
        is IOException -> "Offline: the backend did not answer."
        else -> error.message ?: "The engineering request failed."
    }
}

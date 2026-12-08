package ai.thanos.app

import ai.thanos.core.network.RetrofitMemoryApiFactory
import ai.thanos.feature.command.MemoryCenterUiState
import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import dagger.hilt.android.lifecycle.HiltViewModel
import javax.inject.Inject
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.launch

@HiltViewModel
class MemoryCenterViewModel @Inject constructor() : ViewModel() {
    private val api = RetrofitMemoryApiFactory().create(BuildConfig.API_BASE_URL)
    private val _state = MutableStateFlow(MemoryCenterUiState())
    val state: StateFlow<MemoryCenterUiState> = _state.asStateFlow()

    init {
        viewModelScope.launch {
            try {
                val health = api.health()
                if (health.store == "not_configured") {
                    _state.value = MemoryCenterUiState(
                        loading = false,
                        error = "Memory store is not configured. Qdrant is ${health.qdrant}.",
                    )
                    return@launch
                }
                val listed = api.list("local-operator")
                _state.value = MemoryCenterUiState(
                    loading = false,
                    health = "store ${health.store}; qdrant ${health.qdrant}; " +
                        "embeddings ${health.embeddings}; authenticated ${health.authenticated}",
                    memories = listed.memories.map {
                        "${it.kind}: ${it.summary} (${it.verification}, ${it.trust})"
                    },
                )
            } catch (error: Exception) {
                _state.value = MemoryCenterUiState(
                    loading = false,
                    error = error.message ?: "The memory request failed.",
                )
            }
        }
    }
}

package ai.thanos.app

import ai.thanos.core.network.RetrofitResearchApiFactory
import ai.thanos.core.network.searchLine
import ai.thanos.feature.command.ResearchCenterUiState
import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import dagger.hilt.android.lifecycle.HiltViewModel
import javax.inject.Inject
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.launch

@HiltViewModel
class ResearchCenterViewModel @Inject constructor() : ViewModel() {
    private val api = RetrofitResearchApiFactory().create(BuildConfig.API_BASE_URL)
    private val _state = MutableStateFlow(ResearchCenterUiState())
    val state: StateFlow<ResearchCenterUiState> = _state.asStateFlow()

    init {
        viewModelScope.launch {
            try {
                val health = api.health()
                _state.value = ResearchCenterUiState(
                    loading = false,
                    health = "search ${health.searchLine()}; browser ${health.browser}; " +
                        "playwright ${health.playwright}; crawl4ai ${health.crawl4ai}; " +
                        "live_search_tested ${health.liveSearchTested}",
                )
            } catch (error: Exception) {
                _state.value = ResearchCenterUiState(
                    loading = false,
                    error = error.message ?: "The web health request failed.",
                )
            }
        }
    }
}

package ai.thanos.app

import ai.thanos.domain.DashboardUiState
import ai.thanos.domain.SystemSnapshot
import ai.thanos.domain.SystemStatusRepository
import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import dagger.hilt.android.lifecycle.HiltViewModel
import javax.inject.Inject
import kotlinx.coroutines.flow.SharingStarted
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.flow
import kotlinx.coroutines.flow.stateIn

@HiltViewModel
class DashboardViewModel @Inject constructor(
    repository: SystemStatusRepository,
) : ViewModel() {
    val state: StateFlow<DashboardUiState> = flow {
        emit(DashboardUiState.from(repository.current()))
    }.stateIn(
        viewModelScope,
        SharingStarted.WhileSubscribed(5_000),
        DashboardUiState.from(
            SystemSnapshot(
                backendProbed = false,
                backendHealthy = null,
                message = "No health request has been made. A missing check is not a healthy backend.",
            ),
        ),
    )
}

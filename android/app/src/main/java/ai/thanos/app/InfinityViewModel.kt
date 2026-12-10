package ai.thanos.app

import ai.thanos.domain.infinity.InfinityController
import ai.thanos.domain.infinity.InfinityRepository
import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import dagger.hilt.android.lifecycle.HiltViewModel
import javax.inject.Inject

/**
 * Hosts the Infinity controller for the whole nested graph, so the six
 * sections and the detail pages share one state and one set of in-flight
 * actions. All logic lives in the JVM-tested controller.
 */
@HiltViewModel
class InfinityViewModel @Inject constructor(repository: InfinityRepository) : ViewModel() {
    val controller = InfinityController(repository, viewModelScope)
}

package ai.thanos.app

import ai.thanos.domain.infinity.IdeaLabController
import ai.thanos.domain.infinity.IdeaLabRepository
import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import dagger.hilt.android.lifecycle.HiltViewModel
import javax.inject.Inject

/**
 * Hosts the Idea Lab controller for the Infinity graph, so the lab, a
 * hypothesis studio, a debate room and a proposal share one state. All logic
 * lives in the JVM-tested controller.
 */
@HiltViewModel
class IdeaLabViewModel @Inject constructor(repository: IdeaLabRepository) : ViewModel() {
    val controller = IdeaLabController(repository, viewModelScope)
}

package ai.thanos.app

import ai.thanos.domain.infinity.ObservatoryController
import ai.thanos.domain.infinity.ObservatoryRepository
import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import dagger.hilt.android.lifecycle.HiltViewModel
import javax.inject.Inject

/**
 * Hosts the M17 observatory controller. The stream itself runs only while
 * the Live screen is visible (the navigation starts and cancels it); the
 * feed survives leaving the screen so returning resumes from its cursor.
 */
@HiltViewModel
class ObservatoryViewModel @Inject constructor(repository: ObservatoryRepository) : ViewModel() {
    val controller = ObservatoryController(repository, viewModelScope)
}

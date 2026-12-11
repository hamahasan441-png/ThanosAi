package ai.thanos.app

import ai.thanos.core.design.infinity.InfinityTheme
import ai.thanos.embedded.EmbeddedRuntime
import ai.thanos.feature.embedded.EmbeddedController
import ai.thanos.feature.embedded.EmbeddedSetupScreen
import ai.thanos.feature.embedded.SetupActions
import android.app.Application
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import androidx.lifecycle.viewModelScope
import androidx.lifecycle.viewmodel.compose.viewModel
import kotlinx.coroutines.launch

class EmbeddedGateViewModel(app: Application) : AndroidViewModel(app) {
    val controller: EmbeddedController = EmbeddedRuntime.get(app)

    init {
        if (!controller.state.value.runtime.running) launch { controller.start() }
    }

    fun launch(block: suspend EmbeddedController.() -> Unit) {
        viewModelScope.launch { controller.block() }
    }
}

/**
 * The embedded flavor starts THANOS's own backend in this process and shows
 * the setup screen until it answers and has an owner. If the backend stops,
 * the setup screen comes back with the reason instead of a broken app.
 */
@Composable
fun RuntimeGate(content: @Composable () -> Unit) {
    val vm: EmbeddedGateViewModel = viewModel()
    val state by vm.controller.state.collectAsStateWithLifecycle()
    var opened by rememberSaveable { mutableStateOf(false) }
    if (opened && state.runtime.running) {
        content()
        return
    }
    InfinityTheme {
        EmbeddedSetupScreen(
            state,
            SetupActions(
                onStart = { vm.launch { start() } },
                onCreateOwner = { u, p, r -> vm.launch { createOwner(u, p, r) } },
                onSaveKey = { k, v -> vm.launch { saveKey(k, v) } },
                onClearKey = { k -> vm.launch { clearKey(k) } },
                onContinue = { opened = true },
                onDismissNotice = vm.controller::dismissNotice,
            ),
        )
    }
}

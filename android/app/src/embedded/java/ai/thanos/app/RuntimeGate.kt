package ai.thanos.app

import ai.thanos.core.design.infinity.InfinityTheme
import ai.thanos.embedded.EmbeddedRuntime
import ai.thanos.feature.embedded.EmbeddedController
import ai.thanos.feature.embedded.EmbeddedSettingsScreen
import ai.thanos.feature.embedded.EmbeddedSetupScreen
import ai.thanos.feature.embedded.SetupActions
import android.app.Application
import android.net.Uri
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import androidx.lifecycle.viewModelScope
import androidx.lifecycle.viewmodel.compose.viewModel
import dagger.hilt.EntryPoint
import dagger.hilt.InstallIn
import dagger.hilt.android.EntryPointAccessors
import dagger.hilt.components.SingletonComponent
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.io.File
import java.time.LocalDate

/** Reaches the Hilt-provided token store from this plain AndroidViewModel. */
@EntryPoint
@InstallIn(SingletonComponent::class)
interface TokenStoreEntryPoint {
    fun tokenStore(): KeystoreTokenStore
}

class EmbeddedGateViewModel(app: Application) : AndroidViewModel(app) {
    val controller: EmbeddedController = EmbeddedRuntime.get(app)

    init {
        // WP0: the in-process backend mints the owner's session; the token is
        // stored in the Android Keystore, and a 401 re-mints through the bridge.
        // No password is ever typed, and the token never reaches a log.
        val tokens = EntryPointAccessors.fromApplication(app, TokenStoreEntryPoint::class.java).tokenStore()
        controller.tokenSink = { tokens.save(it) }
        tokens.refresher = { controller.refreshToken() }
        if (!controller.state.value.runtime.running) launch { controller.start() }
    }

    fun launch(block: suspend EmbeddedController.() -> Unit) {
        viewModelScope.launch { controller.block() }
    }

    // Pillar 1: the passphrase waits here, in memory only, while the system file
    // picker is open; it is wiped when the picker returns or is cancelled.
    private var pending: CharArray? = null
    private var pendingRepeat: CharArray? = null

    fun holdForExport(passphrase: CharArray, repeat: CharArray) {
        dropPending()
        pending = passphrase
        pendingRepeat = repeat
    }

    fun holdForImport(passphrase: CharArray) {
        dropPending()
        pending = passphrase
    }

    private fun dropPending() {
        pending?.fill('\u0000')
        pendingRepeat?.fill('\u0000')
        pending = null
        pendingRepeat = null
    }

    override fun onCleared() = dropPending()

    /** The archive is written to the app's private cache, then copied to [uri]. */
    fun exportTo(uri: Uri?) {
        val p = pending
        val r = pendingRepeat
        pending = null
        pendingRepeat = null
        if (uri == null || p == null || r == null) {
            p?.fill('\u0000'); r?.fill('\u0000')
            if (uri != null) controller.showNotice("Enter the passphrase again, then export")
            return
        }
        viewModelScope.launch {
            val ctx = getApplication<Application>()
            val tmp = File(ctx.cacheDir, "thanos-export.thanosx")
            try {
                if (controller.exportTo(tmp.absolutePath, p, r)) {
                    withContext(Dispatchers.IO) {
                        val out = ctx.contentResolver.openOutputStream(uri, "w") ?: error("the chosen place cannot be written")
                        out.use { o -> tmp.inputStream().use { it.copyTo(o) } }
                    }
                }
            } catch (e: Exception) {
                controller.showNotice("The export could not be saved there: ${e.message ?: e.javaClass.simpleName}")
            } finally {
                tmp.delete()
            }
        }
    }

    /** The chosen file is copied to the app's private cache, then imported. */
    fun importFrom(uri: Uri?) {
        val p = pending
        pending = null
        dropPending()
        if (uri == null || p == null) {
            p?.fill('\u0000')
            if (uri != null) controller.showNotice("Enter the passphrase again, then import")
            return
        }
        viewModelScope.launch {
            val ctx = getApplication<Application>()
            val tmp = File(ctx.cacheDir, "thanos-import.thanosx")
            try {
                withContext(Dispatchers.IO) {
                    val src = ctx.contentResolver.openInputStream(uri) ?: error("the chosen file cannot be read")
                    src.use { i -> tmp.outputStream().use { i.copyTo(it) } }
                }
                controller.importFrom(tmp.absolutePath, p)
            } catch (e: Exception) {
                p.fill('\u0000')
                controller.showNotice("The file could not be read: ${e.message ?: e.javaClass.simpleName}")
            } finally {
                tmp.delete()
            }
        }
    }
}

/**
 * WP0: the embedded flavor starts THANOS's own backend in this process and signs
 * the owner in automatically (no login). Once the backend answers and a session
 * is minted the app opens straight to THANOS Command — no press. While it starts,
 * the setup screen shows the backend status and any error with Retry. If the
 * owner has two-factor sign-in (an imported older install), a manual "Open THANOS
 * to sign in" button falls back to the in-app Security Center. If the backend
 * stops, the setup screen comes back with the reason instead of a broken app.
 *
 * Provider keys, data export/import and backend status move into THANOS's own
 * Settings route, provided here through [LocalEmbeddedSettings].
 */
@Composable
fun RuntimeGate(content: @Composable () -> Unit) {
    val vm: EmbeddedGateViewModel = viewModel()
    val state by vm.controller.state.collectAsStateWithLifecycle()
    var opened by rememberSaveable { mutableStateOf(false) }
    val exportPicker = rememberLauncherForActivityResult(ActivityResultContracts.CreateDocument("application/octet-stream")) {
        vm.exportTo(it)
    }
    val importPicker = rememberLauncherForActivityResult(ActivityResultContracts.OpenDocument()) { vm.importFrom(it) }
    // Pillar 1: measured memory, CPU, data size and free space while the backend runs.
    LaunchedEffect(state.runtime.running) {
        while (state.runtime.running) {
            vm.controller.measure()
            delay(5_000)
        }
    }
    val actions = remember(vm, exportPicker, importPicker) {
        SetupActions(
            onStart = { vm.launch { start() } },
            onCreateOwner = { u, p, r -> vm.launch { createOwner(u, p, r) } },
            onSaveKey = { k, v -> vm.launch { saveKey(k, v) } },
            onClearKey = { k -> vm.launch { clearKey(k) } },
            onContinue = { opened = true },
            onDismissNotice = vm.controller::dismissNotice,
            onExport = { p, r ->
                vm.holdForExport(p, r)
                exportPicker.launch("thanos-${LocalDate.now()}.thanosx")
            },
            onImport = { p ->
                vm.holdForImport(p)
                importPicker.launch(arrayOf("*/*"))
            },
        )
    }
    // Open automatically once signed in; the manual fallback keeps its press.
    if (state.ready || (opened && state.runtime.running)) {
        CompositionLocalProvider(
            LocalEmbeddedSettings provides { InfinityTheme { EmbeddedSettingsScreen(state, actions) } },
        ) { content() }
        return
    }
    InfinityTheme { EmbeddedSetupScreen(state, actions) }
}

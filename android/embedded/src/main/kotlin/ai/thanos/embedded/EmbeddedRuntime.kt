package ai.thanos.embedded

import ai.thanos.feature.embedded.EmbeddedController
import ai.thanos.feature.embedded.ProviderKeyVault
import android.content.Context
import kotlinx.coroutines.Dispatchers
import java.io.File

object EmbeddedRuntime {
    /** The port the embedded flavor's API base URL names. Loopback only. */
    const val PORT = 8765

    @Volatile private var instance: EmbeddedController? = null

    /** The process's controller, made on first use. */
    fun get(context: Context): EmbeddedController =
        instance ?: synchronized(this) { instance ?: controller(context).also { instance = it } }

    /**
     * One controller per process. The backend's data lives in the app's
     * private `files/thanos`, which the app excludes from backup and transfer.
     */
    private fun controller(context: Context): EmbeddedController {
        val app = context.applicationContext
        val home = File(app.filesDir, "thanos").apply { mkdirs() }
        return EmbeddedController(
            bridge = ChaquopyBridge(app),
            vault = ProviderKeyVault(PrefsSealedStore(app), KeystoreSecretBox()),
            home = home.absolutePath,
            port = PORT,
            io = Dispatchers.IO,
            onRunningChanged = { EmbeddedService.setRunning(app, it) },
        )
    }
}

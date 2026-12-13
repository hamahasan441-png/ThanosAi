package ai.thanos.embedded

import ai.thanos.feature.embedded.PythonBridge
import android.content.Context
import com.chaquo.python.Python
import com.chaquo.python.android.AndroidPlatform

/**
 * The `thanos_phone.bridge` object (`app.embedded.Bridge`) through Chaquopy.
 * Python starts once per process; every call returns the bridge's JSON text.
 * Call from a background thread: starting the interpreter and the backend
 * takes seconds.
 */
class ChaquopyBridge(context: Context) : PythonBridge {
    private val app = context.applicationContext

    private val bridge by lazy {
        if (!Python.isStarted()) Python.start(AndroidPlatform(app))
        Python.getInstance().getModule("thanos_phone")["bridge"]!!
    }

    override fun start(home: String, port: Int, providerKeysJson: String): String =
        bridge.callAttr("start", home, port, providerKeysJson).toString()

    override fun stop(): String = bridge.callAttr("stop").toString()

    override fun status(): String = bridge.callAttr("status").toString()

    override fun hasOwner(home: String): String = bridge.callAttr("has_owner", home).toString()

    override fun createOwner(home: String, username: String, password: String): String =
        bridge.callAttr("create_owner", home, username, password).toString()

    override fun localSession(home: String): String =
        bridge.callAttr("local_session", home).toString()

    override fun exportData(home: String, dest: String, passphrase: String): String =
        bridge.callAttr("export_data", home, dest, passphrase).toString()

    override fun importData(home: String, src: String, passphrase: String): String =
        bridge.callAttr("import_data", home, src, passphrase).toString()
}

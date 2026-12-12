package ai.thanos.embedded

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.os.Build
import android.os.IBinder
import androidx.core.app.NotificationCompat
import androidx.core.app.ServiceCompat
import androidx.core.content.ContextCompat
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.launch

/**
 * Keeps the app's process in the foreground while its own backend runs, so
 * Android does not stop long research work when the screen is off.
 *
 * Pillar 1: the service is sticky. If Android kills the process anyway, it
 * restarts the service with no intent; the service then starts the backend
 * itself, and the backend hands the dead process's running steps back to the
 * workflow engine (retry if idempotent, review otherwise). The notification's
 * Stop action stops the backend and the service, which is the only way the
 * owner ends a sticky run besides the setup screen.
 */
class EmbeddedService : Service() {
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Default)

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        ServiceCompat.startForeground(this, ID, notification(), foregroundType())
        when {
            intent?.action == ACTION_STOP -> scope.launch {
                EmbeddedRuntime.get(applicationContext).stop()
                stopSelf()
            }
            // A null intent is Android restarting the sticky service after it
            // killed the process: nobody else will start the backend.
            intent == null -> scope.launch {
                val controller = EmbeddedRuntime.get(applicationContext)
                if (!controller.state.value.runtime.running) controller.start()
            }
        }
        return START_STICKY
    }

    override fun onDestroy() {
        scope.cancel()
        super.onDestroy()
    }

    private fun notification(): Notification {
        val nm = getSystemService(NotificationManager::class.java)
        nm.createNotificationChannel(NotificationChannel(CHANNEL, "THANOS backend", NotificationManager.IMPORTANCE_LOW))
        val open = packageManager.getLaunchIntentForPackage(packageName)?.let {
            PendingIntent.getActivity(this, 0, it, PendingIntent.FLAG_IMMUTABLE)
        }
        val stop = PendingIntent.getService(
            this,
            1,
            Intent(this, EmbeddedService::class.java).setAction(ACTION_STOP),
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
        )
        return NotificationCompat.Builder(this, CHANNEL)
            .setSmallIcon(android.R.drawable.stat_notify_sync)
            .setContentTitle("THANOS is running on this phone")
            .setContentText("Its backend answers only this app, on 127.0.0.1")
            .setOngoing(true)
            .setContentIntent(open)
            .addAction(0, "Stop", stop)
            .build()
    }

    private fun foregroundType(): Int =
        if (Build.VERSION.SDK_INT >= 34) ServiceInfo.FOREGROUND_SERVICE_TYPE_SPECIAL_USE else 0

    companion object {
        private const val CHANNEL = "thanos_backend"
        private const val ID = 18
        const val ACTION_STOP = "ai.thanos.embedded.STOP"

        fun setRunning(context: Context, running: Boolean) {
            val intent = Intent(context, EmbeddedService::class.java)
            if (running) ContextCompat.startForegroundService(context, intent) else context.stopService(intent)
        }
    }
}

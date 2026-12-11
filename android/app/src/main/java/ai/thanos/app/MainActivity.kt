package ai.thanos.app

import android.os.Bundle
import android.view.WindowManager
import androidx.activity.ComponentActivity
import androidx.activity.enableEdgeToEdge
import androidx.activity.compose.setContent
import dagger.hilt.android.AndroidEntryPoint

@AndroidEntryPoint
class MainActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        enableEdgeToEdge()
        super.onCreate(savedInstanceState)
        // Security, trading and audit data must not appear in screenshots,
        // screen recordings or the recent-apps thumbnail.
        window.setFlags(WindowManager.LayoutParams.FLAG_SECURE, WindowManager.LayoutParams.FLAG_SECURE)
        setContent {
            // The remote flavor shows THANOS at once; the embedded flavor first
            // starts its own backend and sets up the owner (src/<flavor>/RuntimeGate.kt).
            RuntimeGate { ThanosApp() }
        }
    }
}

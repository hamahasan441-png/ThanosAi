package ai.thanos.app

import ai.thanos.core.network.AuthTokens
import android.app.Application
import dagger.hilt.android.HiltAndroidApp
import javax.inject.Inject

@HiltAndroidApp
class ThanosApplication : Application() {
    @Inject
    lateinit var tokens: KeystoreTokenStore

    override fun onCreate() {
        super.onCreate()
        // Every Retrofit client reads the session token through this source.
        AuthTokens.source = tokens
    }
}

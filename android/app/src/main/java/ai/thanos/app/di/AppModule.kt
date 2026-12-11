package ai.thanos.app.di

import ai.thanos.app.BuildConfig
import ai.thanos.app.KeystoreTokenStore
import ai.thanos.core.network.RetrofitDiscoveryApiFactory
import ai.thanos.core.network.RetrofitIdeaLabApiFactory
import ai.thanos.core.network.observatoryStreamClient
import ai.thanos.core.network.RetrofitInfinityApiFactory
import ai.thanos.core.network.RetrofitObservatoryApiFactory
import ai.thanos.core.network.RetrofitSecurityApiFactory
import ai.thanos.core.network.RetrofitWorkflowApiFactory
import ai.thanos.data.UnprobedStatusRepository
import ai.thanos.data.infinity.IdeaLabRemoteRepository
import ai.thanos.data.infinity.InfinityRemoteRepository
import ai.thanos.data.infinity.ObservatoryRemoteRepository
import ai.thanos.data.infinity.asSource
import ai.thanos.domain.SystemStatusRepository
import ai.thanos.domain.infinity.IdeaLabRepository
import ai.thanos.domain.infinity.InfinityRepository
import ai.thanos.domain.infinity.ObservatoryRepository
import dagger.Module
import dagger.Provides
import android.content.Context
import dagger.hilt.InstallIn
import dagger.hilt.android.qualifiers.ApplicationContext
import dagger.hilt.components.SingletonComponent
import javax.inject.Singleton

@Module
@InstallIn(SingletonComponent::class)
object AppModule {
    @Provides
    @Singleton
    fun provideApiBaseUrl(): String = BuildConfig.API_BASE_URL

    @Provides
    @Singleton
    fun provideSystemStatusRepository(): SystemStatusRepository = UnprobedStatusRepository()

    @Provides
    @Singleton
    fun provideTokenStore(@ApplicationContext context: Context): KeystoreTokenStore = KeystoreTokenStore(context)

    /** The Infinity command center talks only to the real backend through the shared secure client (token, idempotency, no cookies). */
    @Provides
    @Singleton
    fun provideInfinityRepository(): InfinityRepository = InfinityRemoteRepository(
        RetrofitInfinityApiFactory().create(BuildConfig.API_BASE_URL),
        RetrofitWorkflowApiFactory().create(BuildConfig.API_BASE_URL),
        RetrofitDiscoveryApiFactory().create(BuildConfig.API_BASE_URL),
        RetrofitSecurityApiFactory().create(BuildConfig.API_BASE_URL),
    )

    /** The Idea Lab and provider intelligence (M12), over the same secure client. */
    @Provides
    @Singleton
    fun provideIdeaLabRepository(): IdeaLabRepository = IdeaLabRemoteRepository(
        RetrofitIdeaLabApiFactory().create(BuildConfig.API_BASE_URL),
        RetrofitDiscoveryApiFactory().create(BuildConfig.API_BASE_URL),
    )

    /** M17 live observatory: REST snapshot and feed plus the SSE stream, over the same secure client. */
    @Provides
    @Singleton
    fun provideObservatoryRepository(): ObservatoryRepository = ObservatoryRemoteRepository(
        RetrofitObservatoryApiFactory().create(BuildConfig.API_BASE_URL),
        observatoryStreamClient(BuildConfig.API_BASE_URL).asSource(),
    )
}

package ai.thanos.app.di

import ai.thanos.app.BuildConfig
import ai.thanos.data.UnprobedStatusRepository
import ai.thanos.domain.SystemStatusRepository
import dagger.Module
import dagger.Provides
import dagger.hilt.InstallIn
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
}

package ai.thanos.data.infinity

import ai.thanos.core.network.ApiFailure
import ai.thanos.core.network.ObservatoryApi
import ai.thanos.core.network.ObservatoryStreamClient
import ai.thanos.core.network.StreamEvent
import ai.thanos.core.network.StreamRefused
import ai.thanos.core.network.apiFailure
import ai.thanos.domain.infinity.FeedPage
import ai.thanos.domain.infinity.InfinityException
import ai.thanos.domain.infinity.LiveSignal
import ai.thanos.domain.infinity.LiveSnapshot
import ai.thanos.domain.infinity.ObservatoryRepository
import java.util.concurrent.atomic.AtomicReference
import kotlin.coroutines.cancellation.CancellationException
import kotlinx.coroutines.CoroutineDispatcher
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.awaitCancellation
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.currentCoroutineContext
import kotlinx.coroutines.ensureActive
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

/** The stream as a callback-driven source, so the repository is tested without a socket. */
fun interface StreamSource {
    fun open(cursor: String?, backfill: Int, onOpen: (ObservatoryStreamClient.Cancel) -> Unit, onEvent: (StreamEvent) -> Unit)
}

fun ObservatoryStreamClient.asSource(): StreamSource =
    StreamSource { cursor, backfill, onOpen, onEvent -> open(cursor, null, backfill, onOpen, onEvent) }

class ObservatoryRemoteRepository(
    private val api: ObservatoryApi,
    private val source: StreamSource,
    private val io: CoroutineDispatcher = Dispatchers.IO,
) : ObservatoryRepository {

    private suspend fun <T> call(block: suspend () -> T): T = try {
        block()
    } catch (e: CancellationException) {
        throw e
    } catch (e: InfinityException) {
        throw e
    } catch (e: Exception) {
        throw InfinityException(problemOf(apiFailure(e)))
    }

    override suspend fun snapshot(): LiveSnapshot = call { api.snapshot().toSnapshot() }

    override suspend fun feed(cursor: String?, backfill: Int): FeedPage =
        call { api.feed(cursor = cursor, backfill = backfill).toFeedPage() }

    override suspend fun stream(cursor: String?, backfill: Int, onSignal: (LiveSignal) -> Unit) = coroutineScope {
        val handle = AtomicReference<ObservatoryStreamClient.Cancel?>()
        // The read blocks a thread; cancelling the caller closes the socket through this watcher.
        val watcher = launch {
            try { awaitCancellation() } finally { handle.get()?.cancel() }
        }
        try {
            withContext(io) {
                source.open(cursor, backfill, onOpen = { c ->
                    handle.set(c)
                    if (!watcher.isActive) c.cancel()
                }) { event ->
                    if (event is StreamEvent.Error) {
                        throw InfinityException(problemOf(ApiFailure(null, event.value.code, event.value.message)))
                    }
                    event.toSignal()?.let(onSignal)
                }
            }
        } catch (e: CancellationException) {
            throw e
        } catch (e: Exception) {
            // Closing the socket on cancellation surfaces as an IOException: that is leaving, not a failure.
            currentCoroutineContext().ensureActive()
            throw when (e) {
                is InfinityException -> e
                is StreamRefused -> InfinityException(problemOf(e.failure))
                else -> InfinityException(problemOf(apiFailure(e)))
            }
        } finally {
            watcher.cancel()
        }
    }
}

package ai.thanos.feature.infinity

import ai.thanos.core.design.infinity.InfinityTheme
import ai.thanos.domain.infinity.FeedPage
import ai.thanos.domain.infinity.IdentityView
import ai.thanos.domain.infinity.InfinityException
import ai.thanos.domain.infinity.Lane
import ai.thanos.domain.infinity.LiveRun
import ai.thanos.domain.infinity.LiveSignal
import ai.thanos.domain.infinity.LiveSnapshot
import ai.thanos.domain.infinity.LiveWorker
import ai.thanos.domain.infinity.Observation
import ai.thanos.domain.infinity.ObservatoryController
import ai.thanos.domain.infinity.ObservatoryRepository
import ai.thanos.domain.infinity.Problem
import ai.thanos.domain.infinity.ProblemKind
import ai.thanos.domain.infinity.Section
import ai.thanos.domain.infinity.Target
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableLongStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.test.hasScrollToIndexAction
import androidx.compose.ui.test.hasTestTag
import androidx.compose.ui.test.hasText
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performScrollToNode
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.awaitCancellation
import kotlinx.coroutines.cancel
import kotlinx.coroutines.channels.Channel
import kotlinx.coroutines.launch
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config

// Explicit test data built in this file, not backend output.
private fun item(n: Int, lane: Lane, exec: String? = null, record: String? = null, title: String = "item $n") = Observation(
    "id:$n", if (record != null) "record" else "transition", lane, lane.wire, 1_796_937_552.0 + n, title, "running",
    exec, exec?.let { "demo" }, record, record?.let { "debate_round" }, emptyList(), false, "c$n",
)

private val snapshot = LiveSnapshot(
    1_796_937_555.0, mapOf("workflows" to "ok", "knowledge" to "not_configured"),
    listOf(LiveWorker("w1", "worker-a", "active", 4.0, true), LiveWorker("w2", "worker-b", "active", 120.0, false)), 1,
    mapOf("running" to 1), listOf(LiveRun("wfx_9", "infinity.cycle", "running", 3.0)), null, emptyMap(), null, "disabled", 1,
)

/** Signals sent by the test reach the controller through its real stream path. */
private class ChannelRepo : ObservatoryRepository {
    val signals = Channel<LiveSignal>(Channel.UNLIMITED)
    var failWith: Problem? = null
    override suspend fun snapshot() = snapshot
    override suspend fun feed(cursor: String?, backfill: Int) = FeedPage(emptyList(), "c", 0.0, emptyMap(), false)
    override suspend fun stream(cursor: String?, backfill: Int, onSignal: (LiveSignal) -> Unit) {
        failWith?.let { throw InfinityException(it) }
        for (s in signals) onSignal(s)
    }
}

@RunWith(RobolectricTestRunner::class)
@Config(sdk = [34], qualifiers = "w411dp-h2400dp")
class LiveScreenTest {
    @get:Rule
    val rule = createComposeRule()

    private var clock = 1_000_000L
    private val repo = ChannelRepo()
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Unconfined)
    // Backoff waits until the test ends, so the screen is checked in one known state.
    private val c = ObservatoryController(repo, scope, now = { clock }, sleep = { awaitCancellation() })
    private val opened = mutableListOf<Target>()
    private val nav = InfinityNav({}, { opened += it }, {})
    private var nowMs by mutableLongStateOf(clock)

    private fun show() = rule.setContent {
        val s by c.state.collectAsState()
        InfinityTheme { LiveScreen(s, Section(IdentityView("tester", "observer", false, false)), c, nav, nowMs) }
    }

    /** Opens the stream as the Live route does; the test then speaks for the backend. */
    private fun watch() = scope.launch { c.watch() }

    private fun send(signal: LiveSignal) {
        repo.signals.trySend(signal)
        rule.waitForIdle()
    }

    @After
    fun stop() = scope.cancel()

    private fun scrollTo(text: String) =
        rule.onNode(hasScrollToIndexAction()).performScrollToNode(hasText(text, substring = true))

    @Test
    fun beforeAnyFrameNothingIsShownAsLive() {
        show()
        rule.onNodeWithText("not connected").assertExists()
        rule.onNodeWithText("live").assertDoesNotExist()
        rule.onNodeWithText("live trading disabled").assertExists()
        rule.onNodeWithText("Nothing recorded yet in the selected lanes.").assertExists()
    }

    @Test
    fun aSilentStreamStopsBeingShownAsLive() {
        show()
        watch()
        rule.onNodeWithText("connecting").assertExists()
        send(LiveSignal.Hello(1_796_937_555.0, "h", mapOf("workflows" to "ok"), 300))
        rule.onNodeWithText("live").assertExists()
        nowMs = clock + ObservatoryController.StaleAfterMs + 1_000
        rule.onNodeWithText("silent").assertExists()
        rule.onNodeWithText("live").assertDoesNotExist()
    }

    @Test
    fun workersRunsAndMissingSourcesAreStatedPlainly() {
        show()
        watch()
        send(LiveSignal.Snapshot(snapshot))
        scrollTo("Sources not shown")
        rule.onNodeWithText("not configured").assertExists()
        scrollTo("Workers · 1 alive of 2")
        rule.onNodeWithText("stale").assertExists()
        scrollTo("infinity.cycle · running")
        rule.onNodeWithText("infinity.cycle · running").performClick()
        assertEquals(listOf<Target>(Target.Run("wfx_9")), opened)
        scrollTo("The knowledge store is not configured.")
    }

    @Test
    fun laneChipsFilterAndPauseCountsNewItems() {
        show()
        watch()
        send(LiveSignal.Item(item(1, Lane.Work, exec = "wfx_1", title = "demo · run: queued → running")))
        send(LiveSignal.Item(item(2, Lane.Agents, record = "kr_2", title = "Debate round 1")))
        scrollTo("Work 1")
        rule.onNodeWithTag("lane-work").performClick()
        rule.onNodeWithText("demo · run: queued → running").assertDoesNotExist()
        scrollTo("Debate round 1")
        rule.onNodeWithText("Debate round 1").performClick()
        assertEquals(listOf<Target>(Target.Graph("kr_2")), opened)
        rule.onNode(hasScrollToIndexAction()).performScrollToNode(hasTestTag("live-pause"))
        rule.onNodeWithTag("live-pause").performClick()
        send(LiveSignal.Item(item(3, Lane.Agents, record = "kr_3", title = "Debate round 2")))
        rule.onNodeWithText("Resume (1 new)").assertExists()
        rule.onNodeWithText("Debate round 2").assertDoesNotExist()
        rule.onNodeWithTag("live-pause").performClick()
        scrollTo("Debate round 2")
    }

    @Test
    fun aFailedStreamSaysWhyAndWhenItRetries() {
        show()
        repo.failWith = Problem(ProblemKind.Offline, "Backend unreachable", "no answer")
        // The watcher waits out its backoff while the screen is checked; @After cancels it.
        watch()
        rule.waitForIdle()
        rule.onNodeWithText("offline").assertExists()
        rule.onNodeWithText("Backend unreachable: no answer. Retry 1 in 1 s.", substring = true).assertExists()
        rule.onNodeWithText("live").assertDoesNotExist()
    }
}

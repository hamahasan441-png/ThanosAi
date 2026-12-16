package ai.thanos.feature.command

import ai.thanos.core.design.infinity.AiCoreState
import ai.thanos.core.design.infinity.Infinity
import ai.thanos.core.design.infinity.InfinityTheme
import ai.thanos.core.design.infinity.ScreenHeader
import ai.thanos.core.design.infinity.ThanosCore
import android.graphics.Bitmap
import android.graphics.Canvas
import android.view.View
import androidx.activity.ComponentActivity
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.compose.ui.unit.dp
import java.io.File
import java.io.FileOutputStream
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config
import org.robolectric.annotation.GraphicsMode

/**
 * CP-057 visual QA renders. Each image uses a representative fixture state (no live data),
 * rendered by Robolectric native graphics at 411 x 915 dp, xhdpi.
 */
@RunWith(RobolectricTestRunner::class)
@GraphicsMode(GraphicsMode.Mode.NATIVE)
@Config(sdk = [35], qualifiers = "w411dp-h915dp-xhdpi")
class VisualUniverseScreenshotTest {
    @get:Rule val rule = createAndroidComposeRule<ComponentActivity>()

    private fun outputDir(): File {
        var root = File("").absoluteFile
        while (root.parentFile != null && !File(root, "docs").isDirectory) root = root.parentFile
        return File(root, "docs/visual").apply { mkdirs() }
    }

    private fun capture(name: String) {
        rule.waitForIdle()
        val view = rule.activity.window.decorView
        // Robolectric's default theme draws the activity class name in a title bar; label it THANOS.
        view.findViewById<android.widget.TextView>(android.R.id.title)?.text = "THANOS"
        if (view.width == 0 || view.height == 0) {
            view.measure(
                View.MeasureSpec.makeMeasureSpec(822, View.MeasureSpec.EXACTLY),
                View.MeasureSpec.makeMeasureSpec(1830, View.MeasureSpec.EXACTLY),
            )
            view.layout(0, 0, 822, 1830)
        }
        rule.waitForIdle()
        val bitmap = Bitmap.createBitmap(view.width, view.height, Bitmap.Config.ARGB_8888)
        view.draw(Canvas(bitmap))
        FileOutputStream(File(outputDir(), name)).use { bitmap.compress(Bitmap.CompressFormat.PNG, 100, it) }
    }

    private fun show(content: @Composable () -> Unit) = rule.setContent { InfinityTheme { content() } }

    @Test
    fun commandCenter() {
        show {
            CommandHomeScreen(
                CommandHomeState(
                    backend = "running",
                    loaded = true,
                    targets = listOf("EURUSD H1", "BTCUSDT H1"),
                    robust = 2,
                    rejected = 1,
                    latest = CommandLatestReport(
                        testId = "fixture-001",
                        symbol = "EURUSD",
                        timeframe = "H1",
                        window = "60d",
                        verdict = "Robust under stress",
                        maxDrawdown = "6.4%",
                        winRate = "54.2%",
                        trades = "128",
                    ),
                ),
                CommandHomeActions(),
            )
        }
        capture("command-center.png")
    }

    @Test
    fun aiCoreStates() {
        show {
            Column(
                modifier = Modifier
                    .fillMaxSize()
                    .background(Infinity.colors.background)
                    .padding(16.dp),
            ) {
                ScreenHeader(
                    title = "AI Core States",
                    eyebrow = "THANOS · VISUAL SYSTEM",
                    detail = "Fourteen states. Each maps to real backend or job state.",
                )
                AiCoreState.entries.chunked(2).forEach { rowStates ->
                    Row(
                        modifier = Modifier.weight(1f).fillMaxWidth(),
                        horizontalArrangement = Arrangement.spacedBy(8.dp),
                    ) {
                        rowStates.forEach { state ->
                            Column(
                                modifier = Modifier.weight(1f).fillMaxHeight(),
                                horizontalAlignment = Alignment.CenterHorizontally,
                                verticalArrangement = Arrangement.Center,
                            ) {
                                ThanosCore(state, size = 40.dp, active = false)
                            }
                        }
                        if (rowStates.size == 1) Spacer(Modifier.weight(1f))
                    }
                }
            }
        }
        capture("ai-core-states.png")
    }

    @Test
    fun commandAccess() {
        show {
            Box(
                modifier = Modifier
                    .fillMaxSize()
                    .background(Infinity.colors.background)
                    .padding(16.dp),
            ) {
                CommandAccessContent(
                    state = CommandAccessState(
                        query = "Explain the current research focus",
                        answer = "The research focus is EURUSD H1 and BTCUSDT H1. Live trading is disabled; this is analysis only.",
                        provider = "openai_compatible",
                        model = "fixture-model",
                        recent = listOf("Explain the current research focus"),
                    ),
                    actions = CommandAccessActions(),
                    onOpenRoute = {},
                    onClose = {},
                    modifier = Modifier.fillMaxWidth(),
                )
            }
        }
        capture("command-access.png")
    }

    @Test
    fun workflows() {
        show {
            WorkflowsScreen(
                state = WorkflowsUiState(
                    loading = false,
                    system = listOf("Workflow API reachable."),
                    workflows = listOf(WorkflowItem("infinity.cycle", "infinity.cycle", true)),
                    runs = emptyList(),
                    approvals = listOf(WorkflowApprovalItem("a1", "Apply proposed research change")),
                    schedules = listOf("infinity.cycle - every 6 hours"),
                    operator = "owner",
                ),
                actions = WorkflowsActions({}, {}, {}, {}, { _, _ -> }, { _, _ -> }),
            )
        }
        capture("workflows.png")
    }

    @Test
    fun engineeringCenter() {
        show {
            EngineeringCenterScreen(
                state = EngineeringCenterUiState(
                    loading = false,
                    section = "Projects",
                    health = "Engineering API reachable. Sandbox not requested.",
                    projects = listOf("thanosai - private clone"),
                ),
                onSection = {},
                onRequest = {},
                onSubmit = {},
                onDebugInput = {},
                onAnalyze = {},
                onDecide = { _, _ -> },
                onRefresh = {},
            )
        }
        capture("engineering-center.png")
    }
}

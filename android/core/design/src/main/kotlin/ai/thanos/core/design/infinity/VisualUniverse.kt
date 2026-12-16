package ai.thanos.core.design.infinity

import androidx.compose.animation.core.Animatable
import androidx.compose.animation.core.FastOutSlowInEasing
import androidx.compose.animation.core.LinearEasing
import androidx.compose.animation.core.RepeatMode
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.animation.core.tween
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.material3.LocalContentColor
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.StrokeJoin
import androidx.compose.ui.graphics.drawscope.DrawScope
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.drawscope.rotate
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleEventObserver
import androidx.lifecycle.compose.LocalLifecycleOwner

// CP-057 Visual Universe primitives: the information-bearing AI core, one
// consistent line-icon language, screen headers and tappable action tiles.
// They sit on the existing InfinityTokens; there is no second theme.

/** Every state the AI core can show. Only real task state may select an active state. */
enum class AiCoreState(val label: String, val description: String, val active: Boolean) {
    Idle("Idle", "No task is running. The AI core is at rest.", false),
    Observing("Observing", "Watching scheduled work and tracked instruments.", true),
    ReceivingData("Receiving data", "Receiving market or research data.", true),
    Processing("Processing", "A task is running.", true),
    Reasoning("Reasoning", "Building an evidence-based reasoning summary.", true),
    Researching("Researching", "A research task is running.", true),
    Backtesting("Running a backtest", "A historical backtest is running.", true),
    WalkForward("Running walk-forward validation", "Walk-forward validation is running.", true),
    Learning("Learning from completed experiments", "An experiment analysis task is running.", true),
    Validating("Validating", "A validation or verification task is running.", true),
    Completed("Completed", "The last task completed.", false),
    Warning("Warning", "The system needs attention.", false),
    Error("Error", "The last task failed.", false),
    Offline("Offline", "The backend is not answering. No task is running.", false),
}

/**
 * Maps the real Command summary to an AI core state. Starting or unknown
 * backend states never claim that the AI is working.
 */
fun deriveAiCoreState(
    backend: String,
    runningJobs: Int,
    offline: Boolean,
    rateLimited: Boolean,
): AiCoreState = when {
    offline || backend == "failed" || backend == "offline" -> AiCoreState.Offline
    rateLimited -> AiCoreState.Warning
    backend != "running" -> AiCoreState.Idle
    runningJobs > 0 -> AiCoreState.Processing
    else -> AiCoreState.Idle
}

/**
 * Maps recorded Infinity workflow runs (workflow id to health state name) to
 * the core state. Finished or failed history never keeps the core "working";
 * with no running workflow the core is Idle.
 */
fun deriveAiCoreStateForRuns(runs: List<Pair<String, String>>, offline: Boolean = false): AiCoreState {
    if (offline) return AiCoreState.Offline
    val active = runs.filter { it.second.equals("Running", ignoreCase = true) }
    if (active.isEmpty()) return AiCoreState.Idle
    val ids = active.joinToString(" ") { it.first.lowercase() }
    return when {
        "verify" in ids || "validat" in ids || "calibrat" in ids -> AiCoreState.Validating
        "backtest" in ids || "quant.test" in ids -> AiCoreState.Backtesting
        "walk" in ids -> AiCoreState.WalkForward
        "learn" in ids || "improv" in ids -> AiCoreState.Learning
        "research" in ids || "cycle" in ids || "program" in ids || "discover" in ids -> AiCoreState.Researching
        else -> AiCoreState.Processing
    }
}

/** Semantic colour of a core state; the label and description always carry the meaning too. */
@Composable
fun aiCoreColor(state: AiCoreState): Color {
    val c = Infinity.colors
    return when (state) {
        AiCoreState.Idle -> c.cyan
        AiCoreState.Observing, AiCoreState.ReceivingData, AiCoreState.Processing -> c.cyan
        AiCoreState.Reasoning, AiCoreState.Researching, AiCoreState.Backtesting, AiCoreState.WalkForward, AiCoreState.Learning -> c.violet
        AiCoreState.Validating -> c.teal
        AiCoreState.Completed -> c.emerald
        AiCoreState.Warning -> c.amber
        AiCoreState.Error -> c.red
        AiCoreState.Offline -> c.neutral
    }
}

@Composable
private fun rememberLifecycleActive(): Boolean {
    val owner = LocalLifecycleOwner.current
    var active by remember(owner) {
        mutableStateOf(owner.lifecycle.currentState.isAtLeast(Lifecycle.State.STARTED))
    }
    DisposableEffect(owner) {
        val observer = LifecycleEventObserver { _, _ ->
            active = owner.lifecycle.currentState.isAtLeast(Lifecycle.State.STARTED)
        }
        owner.lifecycle.addObserver(observer)
        onDispose { owner.lifecycle.removeObserver(observer) }
    }
    return active
}

/**
 * The signature AI core. Its geometry and motion follow [state]; active
 * motion runs only while the state is active, the screen is started, and
 * reduced motion is off. With reduced motion it is a static labelled mark.
 * A determinate progress ring is drawn only when [progress] is a real value.
 */
@Composable
fun ThanosCore(
    state: AiCoreState,
    modifier: Modifier = Modifier,
    size: Dp = 96.dp,
    progress: Float? = null,
    active: Boolean = true,
    showLabel: Boolean = true,
) {
    val c = Infinity.colors
    val reduced = Infinity.tokens.motion.reduced
    val lifecycleActive = rememberLifecycleActive()
    val animate = active && lifecycleActive && !reduced && state.active
    val color = aiCoreColor(state)

    val idlePulse = if (animate && state == AiCoreState.Idle) {
        val t = rememberInfiniteTransition(label = "core-idle")
        val v by t.animateFloat(
            initialValue = 0.55f,
            targetValue = 1f,
            animationSpec = infiniteRepeatable(tween(4000, easing = FastOutSlowInEasing), RepeatMode.Reverse),
            label = "idle-alpha",
        )
        v
    } else 1f

    val spin = if (animate && state != AiCoreState.Idle) {
        val t = rememberInfiniteTransition(label = "core-spin")
        val v by t.animateFloat(
            initialValue = 0f,
            targetValue = 360f,
            animationSpec = infiniteRepeatable(
                tween(if (state == AiCoreState.Processing) 1800 else 3200, easing = LinearEasing),
                RepeatMode.Restart,
            ),
            label = "spin-angle",
        )
        v
    } else 0f

    val completion = remember(state) { Animatable(if (state == AiCoreState.Completed && !reduced) 0f else 1f) }
    LaunchedEffect(state, reduced) {
        if (state == AiCoreState.Completed && !reduced) {
            completion.snapTo(0f)
            completion.animateTo(1f, tween(600, easing = FastOutSlowInEasing))
        } else {
            completion.snapTo(1f)
        }
    }

    Column(
        modifier.semantics(mergeDescendants = true) {
            contentDescription = "AI core: ${state.label}. ${state.description}"
        },
        horizontalAlignment = Alignment.CenterHorizontally,
        verticalArrangement = Arrangement.spacedBy(Infinity.spacing.xs),
    ) {
        Canvas(Modifier.size(size)) {
            val w = this.size.width
            val h = this.size.height
            val center = Offset(w / 2f, h / 2f)
            val r = this.size.minDimension / 2f
            val glow = Brush.radialGradient(
                colors = listOf(color.copy(alpha = 0.28f * idlePulse), Color.Transparent),
                center = center,
                radius = r,
            )
            drawCircle(brush = glow, radius = r, center = center)
            drawCircle(color.copy(alpha = 0.34f), radius = r * 0.86f, center = center, style = Stroke(width = 1.dp.toPx()))
            drawCircle(color.copy(alpha = 0.5f), radius = r * 0.58f, center = center, style = Stroke(width = 1.5.dp.toPx()))

            if (state.active) {
                val sweep = if (state == AiCoreState.Backtesting || state == AiCoreState.WalkForward) 90f else 120f
                rotate(spin, pivot = center) {
                    drawArc(
                        color = color,
                        startAngle = 0f,
                        sweepAngle = sweep,
                        useCenter = false,
                        topLeft = Offset(center.x - r * 0.86f, center.y - r * 0.86f),
                        size = Size(r * 1.72f, r * 1.72f),
                        style = Stroke(width = 2.5.dp.toPx(), cap = StrokeCap.Round),
                    )
                    drawArc(
                        color = color.copy(alpha = 0.7f),
                        startAngle = 180f,
                        sweepAngle = sweep * 0.6f,
                        useCenter = false,
                        topLeft = Offset(center.x - r * 0.58f, center.y - r * 0.58f),
                        size = Size(r * 1.16f, r * 1.16f),
                        style = Stroke(width = 2.dp.toPx(), cap = StrokeCap.Round),
                    )
                }
            }

            if (state == AiCoreState.Backtesting && progress != null) {
                val f = progress.coerceIn(0f, 1f)
                drawArc(
                    color = color,
                    startAngle = -90f,
                    sweepAngle = 360f * f,
                    useCenter = false,
                    topLeft = Offset(center.x - r * 0.86f, center.y - r * 0.86f),
                    size = Size(r * 1.72f, r * 1.72f),
                    style = Stroke(width = 3.dp.toPx(), cap = StrokeCap.Round),
                )
            }

            if (state == AiCoreState.WalkForward) {
                val segments = 6
                val frac = progress?.coerceIn(0f, 1f)
                for (i in 0 until segments) {
                    val start = -90f + i * (360f / segments) + 6f
                    val lit = frac == null || (i + 1) / segments.toFloat() <= frac + 0.001f
                    drawArc(
                        color = if (lit) color else color.copy(alpha = 0.25f),
                        startAngle = start,
                        sweepAngle = 360f / segments - 12f,
                        useCenter = false,
                        topLeft = Offset(center.x - r * 0.68f, center.y - r * 0.68f),
                        size = Size(r * 1.36f, r * 1.36f),
                        style = Stroke(width = 2.dp.toPx(), cap = StrokeCap.Round),
                    )
                }
            }

            val orbR = r * 0.26f * (0.92f + 0.08f * completion.value)
            drawCircle(color.copy(alpha = 0.22f * idlePulse), radius = orbR * 1.9f, center = center)
            drawCircle(color.copy(alpha = 0.85f), radius = orbR, center = center)
            drawCircle(c.void.copy(alpha = 0.55f), radius = orbR * 0.45f, center = center)

            val mark = 2.dp.toPx()
            when (state) {
                AiCoreState.Warning -> drawLine(
                    c.void, Offset(center.x, center.y - orbR * 0.55f), Offset(center.x, center.y + orbR * 0.2f), mark, StrokeCap.Round,
                )
                AiCoreState.Error -> {
                    drawLine(c.void, Offset(center.x - orbR * 0.45f, center.y - orbR * 0.45f), Offset(center.x + orbR * 0.45f, center.y + orbR * 0.45f), mark, StrokeCap.Round)
                    drawLine(c.void, Offset(center.x + orbR * 0.45f, center.y - orbR * 0.45f), Offset(center.x - orbR * 0.45f, center.y + orbR * 0.45f), mark, StrokeCap.Round)
                }
                AiCoreState.Offline -> drawLine(
                    c.void, Offset(center.x - orbR * 0.55f, center.y - orbR * 0.55f), Offset(center.x + orbR * 0.55f, center.y + orbR * 0.55f), mark, StrokeCap.Round,
                )
                else -> Unit
            }
        }
        if (showLabel) {
            Text(state.label, style = MaterialTheme.typography.titleSmall, color = color, fontWeight = FontWeight.SemiBold)
            if (size >= 72.dp) {
                Text(state.description, style = MaterialTheme.typography.bodySmall, color = c.textMuted)
            }
        }
    }
}

/** Compact, persistent AI status for the shell and headers. */
@Composable
fun AiCoreBadge(
    state: AiCoreState,
    modifier: Modifier = Modifier,
    onClick: (() -> Unit)? = null,
) {
    val c = Infinity.colors
    val color = aiCoreColor(state)
    val shape = Infinity.tokens.shapes.chip
    val base = modifier
        .heightIn(min = if (onClick != null) Infinity.spacing.touch else 28.dp)
        .background(c.panelRaised, shape)
        .border(1.dp, color.copy(alpha = 0.45f), shape)
        .then(if (onClick != null) Modifier.clickable(role = Role.Button, onClick = onClick) else Modifier)
        .padding(horizontal = 10.dp, vertical = 4.dp)
        .semantics(mergeDescendants = true) {
            contentDescription = "AI status: ${state.label}. ${state.description}"
        }
    Row(base, verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(6.dp)) {
        ThanosCore(state, size = 18.dp, showLabel = false)
        Text(state.label, style = MaterialTheme.typography.labelMedium, color = color)
    }
}

/** One consistent line-icon family (24-unit grid, 1.8-unit round stroke). */
enum class ThanosGlyphKind {
    Command, Data, Lab, Graph, Improve, More, Settings, Bell, Search, Close, Send, Back, Refresh,
    Warning, Check, Error, Offline, Shield, Memory, Workflow, Agents, Trading, Engineering, Research,
    ChevronRight,
}

@Composable
fun ThanosGlyph(
    kind: ThanosGlyphKind,
    modifier: Modifier = Modifier,
    tint: Color = Color.Unspecified,
    contentDescription: String? = null,
) {
    val color = if (tint == Color.Unspecified) LocalContentColor.current else tint
    val m = if (contentDescription != null) {
        modifier.semantics { this.contentDescription = contentDescription }
    } else {
        modifier
    }
    Canvas(m.size(24.dp)) { drawThanosGlyph(kind, color) }
}

private fun DrawScope.drawThanosGlyph(kind: ThanosGlyphKind, color: Color) {
    val u = this.size.minDimension / 24f
    val stroke = Stroke(width = 1.8f * u, cap = StrokeCap.Round, join = StrokeJoin.Round)
    fun line(x1: Float, y1: Float, x2: Float, y2: Float) =
        drawLine(color, Offset(x1 * u, y1 * u), Offset(x2 * u, y2 * u), stroke.width, StrokeCap.Round)
    fun circle(cx: Float, cy: Float, r: Float, fill: Boolean = false) {
        val center = Offset(cx * u, cy * u)
        if (fill) drawCircle(color, r * u, center) else drawCircle(color, r * u, center, style = stroke)
    }
    fun path(block: Path.() -> Unit) {
        val p = Path()
        p.block()
        drawPath(p, color, style = stroke)
    }
    when (kind) {
        ThanosGlyphKind.Command -> {
            circle(12f, 12f, 7f)
            circle(12f, 12f, 2.2f, fill = true)
            line(12f, 2.5f, 12f, 5f)
            line(12f, 19f, 12f, 21.5f)
        }
        ThanosGlyphKind.Data -> {
            line(6f, 19f, 6f, 12f)
            line(12f, 19f, 12f, 6f)
            line(18f, 19f, 18f, 10f)
            line(4f, 19f, 20f, 19f)
        }
        ThanosGlyphKind.Lab -> {
            path {
                moveTo(9f * u, 4f * u)
                lineTo(9f * u, 10f * u)
                lineTo(4.5f * u, 19f * u)
                lineTo(19.5f * u, 19f * u)
                lineTo(15f * u, 10f * u)
                lineTo(15f * u, 4f * u)
            }
            line(8f, 4f, 16f, 4f)
            line(7.5f, 15f, 16.5f, 15f)
        }
        ThanosGlyphKind.Graph -> {
            circle(6f, 17f, 2.2f)
            circle(12f, 6f, 2.2f)
            circle(18f, 17f, 2.2f)
            line(7.6f, 15.4f, 10.6f, 8f)
            line(13.4f, 8f, 16.4f, 15.4f)
            line(8.2f, 17f, 15.8f, 17f)
        }
        ThanosGlyphKind.Improve -> {
            line(4f, 17f, 9f, 12f)
            line(9f, 12f, 13f, 15f)
            line(13f, 15f, 20f, 7f)
            line(20f, 7f, 15.5f, 7f)
            line(20f, 7f, 20f, 11.5f)
        }
        ThanosGlyphKind.More -> {
            circle(5f, 12f, 1.6f, fill = true)
            circle(12f, 12f, 1.6f, fill = true)
            circle(19f, 12f, 1.6f, fill = true)
        }
        ThanosGlyphKind.Settings -> {
            circle(12f, 12f, 6.5f)
            circle(12f, 12f, 2.4f)
            line(12f, 2.5f, 12f, 5.5f)
            line(12f, 18.5f, 12f, 21.5f)
            line(2.5f, 12f, 5.5f, 12f)
            line(18.5f, 12f, 21.5f, 12f)
        }
        ThanosGlyphKind.Bell -> {
            path {
                moveTo(6f * u, 17f * u)
                lineTo(18f * u, 17f * u)
                lineTo(16f * u, 15f * u)
                lineTo(16f * u, 10f * u)
                quadraticBezierTo(16f * u, 5f * u, 12f * u, 5f * u)
                quadraticBezierTo(8f * u, 5f * u, 8f * u, 10f * u)
                lineTo(8f * u, 15f * u)
                close()
            }
            line(10f, 20f, 14f, 20f)
        }
        ThanosGlyphKind.Search -> {
            circle(11f, 11f, 6f)
            line(15.5f, 15.5f, 20f, 20f)
        }
        ThanosGlyphKind.Close -> {
            line(6f, 6f, 18f, 18f)
            line(18f, 6f, 6f, 18f)
        }
        ThanosGlyphKind.Send -> {
            line(4f, 12f, 20f, 12f)
            line(14f, 6f, 20f, 12f)
            line(14f, 18f, 20f, 12f)
        }
        ThanosGlyphKind.Back -> {
            line(20f, 12f, 5f, 12f)
            line(11f, 6f, 5f, 12f)
            line(11f, 18f, 5f, 12f)
        }
        ThanosGlyphKind.Refresh -> {
            drawArc(
                color = color,
                startAngle = -60f,
                sweepAngle = 300f,
                useCenter = false,
                topLeft = Offset(4f * u, 4f * u),
                size = Size(16f * u, 16f * u),
                style = stroke,
            )
            line(16.5f, 3.5f, 19f, 6.5f)
            line(19f, 6.5f, 15.5f, 7f)
        }
        ThanosGlyphKind.Warning -> {
            path {
                moveTo(12f * u, 4f * u)
                lineTo(21f * u, 19f * u)
                lineTo(3f * u, 19f * u)
                close()
            }
            line(12f, 10f, 12f, 14f)
            circle(12f, 16.5f, 0.9f, fill = true)
        }
        ThanosGlyphKind.Check -> {
            line(5f, 13f, 10f, 18f)
            line(10f, 18f, 19f, 7f)
        }
        ThanosGlyphKind.Error -> {
            circle(12f, 12f, 8f)
            line(9f, 9f, 15f, 15f)
            line(15f, 9f, 9f, 15f)
        }
        ThanosGlyphKind.Offline -> {
            circle(12f, 12f, 8f)
            line(6.5f, 6.5f, 17.5f, 17.5f)
        }
        ThanosGlyphKind.Shield -> {
            path {
                moveTo(12f * u, 3f * u)
                lineTo(19f * u, 6f * u)
                lineTo(19f * u, 12f * u)
                quadraticBezierTo(19f * u, 18f * u, 12f * u, 21f * u)
                quadraticBezierTo(5f * u, 18f * u, 5f * u, 12f * u)
                lineTo(5f * u, 6f * u)
                close()
            }
            line(9f, 12f, 11f, 14f)
            line(11f, 14f, 15f, 9f)
        }
        ThanosGlyphKind.Memory -> {
            path {
                moveTo(12f * u, 3f * u)
                lineTo(20f * u, 12f * u)
                lineTo(12f * u, 21f * u)
                lineTo(4f * u, 12f * u)
                close()
            }
            line(12f, 8f, 12f, 16f)
        }
        ThanosGlyphKind.Workflow -> {
            circle(6f, 6f, 2.5f)
            circle(18f, 6f, 2.5f)
            circle(12f, 18f, 2.5f)
            line(8.5f, 6f, 15.5f, 6f)
            line(7.2f, 8.2f, 11f, 15.8f)
            line(16.8f, 8.2f, 13f, 15.8f)
        }
        ThanosGlyphKind.Agents -> {
            circle(12f, 7f, 2.5f)
            circle(6f, 17f, 2.5f)
            circle(18f, 17f, 2.5f)
            line(10f, 8.5f, 7.2f, 14.8f)
            line(14f, 8.5f, 16.8f, 14.8f)
            line(8.5f, 17f, 15.5f, 17f)
        }
        ThanosGlyphKind.Trading -> {
            line(5f, 17f, 9f, 13f)
            line(9f, 13f, 13f, 15f)
            line(13f, 15f, 19f, 7f)
            line(19f, 7f, 15f, 7f)
            line(19f, 7f, 19f, 11f)
        }
        ThanosGlyphKind.Engineering -> {
            line(9f, 6f, 4f, 12f)
            line(4f, 12f, 9f, 18f)
            line(15f, 6f, 20f, 12f)
            line(20f, 12f, 15f, 18f)
        }
        ThanosGlyphKind.Research -> {
            path {
                moveTo(5f * u, 5f * u)
                lineTo(12f * u, 7f * u)
                lineTo(19f * u, 5f * u)
                lineTo(19f * u, 18f * u)
                lineTo(12f * u, 20f * u)
                lineTo(5f * u, 18f * u)
                close()
            }
            line(12f, 7f, 12f, 20f)
        }
        ThanosGlyphKind.ChevronRight -> {
            line(9f, 6f, 15f, 12f)
            line(15f, 12f, 9f, 18f)
        }
    }
}

/** Consistent title block for screens: small cyan eyebrow, heading, optional detail. */
@Composable
fun ScreenHeader(
    title: String,
    modifier: Modifier = Modifier,
    eyebrow: String = "THANOS",
    detail: String? = null,
    trailing: @Composable (() -> Unit)? = null,
) {
    val c = Infinity.colors
    Row(
        modifier.fillMaxWidth(),
        verticalAlignment = Alignment.Top,
        horizontalArrangement = Arrangement.spacedBy(Infinity.spacing.m),
    ) {
        Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(2.dp)) {
            Text(eyebrow.uppercase(), style = MaterialTheme.typography.labelSmall, color = c.cyan)
            Text(
                title,
                style = MaterialTheme.typography.headlineSmall,
                color = c.text,
                maxLines = 2,
                overflow = TextOverflow.Ellipsis,
                modifier = Modifier.semantics { heading() },
            )
            if (!detail.isNullOrBlank()) {
                Text(detail, style = MaterialTheme.typography.bodySmall, color = c.textMuted)
            }
        }
        trailing?.invoke()
    }
}

/** Tappable destination/action row: line icon, title, detail and chevron, at least 56 dp tall. */
@Composable
fun ActionTile(
    title: String,
    detail: String,
    icon: ThanosGlyphKind,
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
    accent: Color? = null,
) {
    val c = Infinity.colors
    val shape = Infinity.tokens.shapes.control
    Row(
        modifier
            .fillMaxWidth()
            .heightIn(min = 56.dp)
            .background(c.panelRaised, shape)
            .border(1.dp, accent?.copy(alpha = 0.5f) ?: c.line, shape)
            .clickable(role = Role.Button, onClick = onClick)
            .padding(horizontal = 14.dp, vertical = 10.dp),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        ThanosGlyph(icon, tint = accent ?: c.cyan, modifier = Modifier.size(22.dp))
        Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(1.dp)) {
            Text(title, style = MaterialTheme.typography.titleMedium, color = c.text)
            if (detail.isNotBlank()) Text(detail, style = MaterialTheme.typography.bodySmall, color = c.textMuted)
        }
        ThanosGlyph(ThanosGlyphKind.ChevronRight, tint = c.textMuted, modifier = Modifier.size(18.dp))
    }
}

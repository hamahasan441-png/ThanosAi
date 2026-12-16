package ai.thanos.core.design.infinity

import androidx.compose.animation.core.Animatable
import androidx.compose.animation.core.FastOutSlowInEasing
import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.tween
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.remember
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.unit.dp

/**
 * WP10 Command motion. Short, one-shot transitions that respect reduced motion;
 * there is no endless glow. An animation that is off under reduced motion is
 * not started at all (the final state is shown at once).
 */
object CommandMotionValues {
    const val TabMs = 200
    const val CardRiseMs = 220
    const val EquityDrawMs = 500
    const val CardRiseDp = 12f
    const val TabSlideDp = 10f
    const val BadgeFromScale = 0.92f
    const val ShakeDp = 4f
}

/** Tab change: fade plus a small horizontal slide (8-12 dp, 200 ms FastOutSlowIn). */
@Composable
fun Modifier.commandTabEnter(key: Any?): Modifier {
    val reduced = Infinity.tokens.motion.reduced
    val alpha = animateFloatAsState(
        targetValue = 1f,
        animationSpec = if (reduced) tween(0) else tween(CommandMotionValues.TabMs, easing = FastOutSlowInEasing),
        label = "tab-alpha",
    )
    val slide = animateFloatAsState(
        targetValue = 0f,
        animationSpec = if (reduced) tween(0) else tween(CommandMotionValues.TabMs, easing = FastOutSlowInEasing),
        label = "tab-slide",
    )
    val density = LocalDensity.current
    val start = remember(key) { Animatable(if (reduced) alpha.value else 0f) }
    LaunchedEffect(key) {
        if (!reduced) {
            start.snapTo(0f)
            start.animateTo(1f, tween(CommandMotionValues.TabMs, easing = FastOutSlowInEasing))
        } else {
            start.snapTo(1f)
        }
    }
    val progress = if (reduced) 1f else start.value
    val baseAlpha = if (reduced) 1f else progress
    val offsetPx = with(density) { (CommandMotionValues.TabSlideDp * (1f - progress)).dp.toPx() }
    return this.graphicsLayer {
        this.alpha = baseAlpha
        translationX = offsetPx
    }
}

/** Card appears with a small rise (12 dp) and fade; one-shot. */
@Composable
fun Modifier.commandCardRise(index: Int = 0): Modifier {
    val reduced = Infinity.tokens.motion.reduced
    val density = LocalDensity.current
    val rise = remember(index) { Animatable(if (reduced) 0f else 1f) }
    LaunchedEffect(index) {
        if (!reduced) rise.animateTo(0f, tween(CommandMotionValues.CardRiseMs, easing = FastOutSlowInEasing))
        else rise.snapTo(0f)
    }
    val offsetPx = with(density) { (CommandMotionValues.CardRiseDp * rise.value).dp.toPx() }
    return this.graphicsLayer {
        translationY = offsetPx
        alpha = if (reduced) 1f else (1f - rise.value).coerceIn(0f, 1f)
    }
}

/** Badge settles from 0.92 to 1.0 once when its selected/form state changes. */
@Composable
fun Modifier.commandBadgeScale(key: Any?): Modifier {
    val reduced = Infinity.tokens.motion.reduced
    val scale = animateFloatAsState(
        targetValue = 1f,
        animationSpec = if (reduced) tween(0) else tween(CommandMotionValues.TabMs, easing = FastOutSlowInEasing),
        label = "badge-scale",
    )
    val settle = remember(key) { Animatable(if (reduced) 1f else CommandMotionValues.BadgeFromScale) }
    LaunchedEffect(key) {
        if (!reduced) {
            settle.snapTo(CommandMotionValues.BadgeFromScale)
            settle.animateTo(1f, tween(CommandMotionValues.TabMs, easing = FastOutSlowInEasing))
        }
    }
    val s = if (reduced) 1f else settle.value
    return this.graphicsLayer {
        scaleX = s
        scaleY = s
    }
}

/** One shake per rate-limit badge; it does not repeat until the trigger changes. */
@Composable
fun Modifier.commandRateLimitShake(trigger: Any?): Modifier {
    val reduced = Infinity.tokens.motion.reduced
    val density = LocalDensity.current
    val shake = remember(trigger) { Animatable(0f) }
    LaunchedEffect(trigger) {
        if (!reduced && trigger != null) {
            val px = with(density) { CommandMotionValues.ShakeDp.dp.toPx() }
            shake.snapTo(0f)
            shake.animateTo(px, tween(60))
            shake.animateTo(-px, tween(60))
            shake.animateTo(0f, tween(60))
        }
    }
    val x = if (reduced) 0f else shake.value
    return this.graphicsLayer { translationX = x }
}

/** Equity chart draws once from left to right over 500 ms (0..1 progress). */
@Composable
fun rememberEquityDrawProgress(key: Any?): Float {
    val reduced = Infinity.tokens.motion.reduced
    val p = remember(key) { Animatable(if (reduced) 1f else 0f) }
    LaunchedEffect(key) {
        if (!reduced) p.animateTo(1f, tween(CommandMotionValues.EquityDrawMs, easing = FastOutSlowInEasing))
        else p.snapTo(1f)
    }
    return if (reduced) 1f else p.value
}

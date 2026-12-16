package ai.thanos.core.design.infinity

import android.provider.Settings
import androidx.compose.animation.core.RepeatMode
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.animation.core.tween
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.LocalContentColor
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Shapes
import androidx.compose.material3.Text
import androidx.compose.material3.Typography
import androidx.compose.material3.darkColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.Immutable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.remember
import androidx.compose.runtime.staticCompositionLocalOf
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp

// THANOS Infinity design language (M11): a dark research terminal. Black and
// graphite surfaces, cyan and electric-blue accents, violet for advanced
// modules, emerald only for verified evidence, amber for uncertainty, red for
// failure. All colours below meet WCAG AA (4.5:1) against Panel for text.

@Immutable
data class InfinityColors(
    val void: Color = Color(0xFF05070A),
    val background: Color = Color(0xFF090C11),
    val panel: Color = Color(0xFF0F141B),
    val panelRaised: Color = Color(0xFF151C26),
    val line: Color = Color(0xFF223041),
    val lineStrong: Color = Color(0xFF2E4057),
    val text: Color = Color(0xFFE6EDF3),
    val textMuted: Color = Color(0xFF93A1B3),
    val cyan: Color = Color(0xFF22D3EE),
    val blue: Color = Color(0xFF60A5FA),
    val violet: Color = Color(0xFFB79CFF),
    val teal: Color = Color(0xFF2DD4BF),
    val emerald: Color = Color(0xFF34D399),
    val amber: Color = Color(0xFFFBBF24),
    val red: Color = Color(0xFFF87171),
    val neutral: Color = Color(0xFFA7B4C4),
) {
    companion object {
        /**
         * Master plan v1.0 Command Desk palette (WP4). Background, surface, card,
         * border, cyan (AI / running), gold (CTA / focus), success, fail, text, muted.
         * Every text/accent pair clears WCAG AA (see CommandContrastTest).
         */
        fun command(): InfinityColors = InfinityColors(
            void = Color(0xFF070A10),
            background = Color(0xFF0B0E14),
            panel = Color(0xFF12161F),
            panelRaised = Color(0xFF1A2030),
            line = Color(0xFF2A3344),
            lineStrong = Color(0xFF3A465C),
            text = Color(0xFFE8EEF7),
            textMuted = Color(0xFF8B97AB),
            cyan = Color(0xFF3DE0FF),
            blue = Color(0xFF5AA9FF),
            violet = Color(0xFFB79CFF),
            teal = Color(0xFF2DD4BF),
            emerald = Color(0xFF3DDC97),
            amber = Color(0xFFD4AF37),
            red = Color(0xFFFF6B6B),
            neutral = Color(0xFF8B97AB),
        )
    }
}

/** WP4: Command Desk spacing (dp): screen edge, card gap, section, card padding, radius, CTA height. */
object CommandDimens {
    val screen: Dp = 16.dp
    val cardGap: Dp = 12.dp
    val section: Dp = 24.dp
    val cardPadding: Dp = 16.dp
    val radius: Dp = 18.dp
    val cta: Dp = 52.dp
}

@Immutable
data class InfinitySpacing(
    val xs: Dp = 4.dp,
    val s: Dp = 8.dp,
    val m: Dp = 12.dp,
    val l: Dp = 16.dp,
    val xl: Dp = 24.dp,
    val touch: Dp = 48.dp,
)

@Immutable
data class InfinityShapes(
    val chip: RoundedCornerShape = RoundedCornerShape(8.dp),
    val control: RoundedCornerShape = RoundedCornerShape(12.dp),
    val panel: RoundedCornerShape = RoundedCornerShape(18.dp),
)

@Immutable
data class InfinityChartStyle(
    val stroke: Dp = 2.dp,
    val grid: Dp = 1.dp,
    val gridAlpha: Float = 0.35f,
    val barGap: Dp = 4.dp,
    val height: Dp = 140.dp,
    /** More bars than this are aggregated so every bar stays readable. */
    val maxBars: Int = 48,
)

@Immutable
data class InfinityMotion(
    val reduced: Boolean,
    val shortMs: Int = 150,
    val mediumMs: Int = 220,
    val longMs: Int = 480,
    val pulseMs: Int = 1200,
)

@Immutable
data class InfinityTokens(
    val colors: InfinityColors = InfinityColors(),
    val spacing: InfinitySpacing = InfinitySpacing(),
    val shapes: InfinityShapes = InfinityShapes(),
    val chart: InfinityChartStyle = InfinityChartStyle(),
    val motion: InfinityMotion = InfinityMotion(reduced = false),
)

val LocalInfinity = staticCompositionLocalOf { InfinityTokens() }

object Infinity {
    val tokens: InfinityTokens @Composable get() = LocalInfinity.current
    val colors: InfinityColors @Composable get() = LocalInfinity.current.colors
    val spacing: InfinitySpacing @Composable get() = LocalInfinity.current.spacing
}

private val Mono = FontFamily.Monospace

private fun infinityTypography(): Typography {
    val base = Typography()
    return base.copy(
        displaySmall = base.displaySmall.copy(fontWeight = FontWeight.SemiBold, letterSpacing = (-0.4).sp),
        headlineSmall = base.headlineSmall.copy(fontWeight = FontWeight.SemiBold, letterSpacing = 0.2.sp),
        titleMedium = base.titleMedium.copy(fontWeight = FontWeight.SemiBold, letterSpacing = 0.2.sp),
        titleSmall = base.titleSmall.copy(fontFamily = Mono, fontWeight = FontWeight.Medium, letterSpacing = 0.8.sp),
        labelSmall = base.labelSmall.copy(fontFamily = Mono, letterSpacing = 0.5.sp),
        labelMedium = base.labelMedium.copy(fontFamily = Mono),
        bodySmall = base.bodySmall.copy(lineHeight = 18.sp),
        bodyMedium = base.bodyMedium.copy(lineHeight = 22.sp),
    )
}

/** Shared Material shapes: larger radii for panels, smaller for controls. */
private val ThanosShapes = Shapes(
    extraSmall = RoundedCornerShape(8.dp),
    small = RoundedCornerShape(12.dp),
    medium = RoundedCornerShape(18.dp),
    large = RoundedCornerShape(24.dp),
    extraLarge = RoundedCornerShape(28.dp),
)

/** Data values (ids, hashes, numbers) use monospace so columns line up. */
val DataStyle: TextStyle @Composable get() = MaterialTheme.typography.bodySmall.copy(fontFamily = Mono, fontFeatureSettings = "tnum")

/** Large metric values use tabular numerals so digits do not jump. */
val MetricStyle: TextStyle @Composable get() = MaterialTheme.typography.headlineSmall.copy(
    fontFamily = Mono,
    fontWeight = FontWeight.SemiBold,
    fontFeatureSettings = "tnum",
)

/** True when the system animator scale is off: pulses and transitions are skipped. */
@Composable
fun rememberReducedMotion(): Boolean {
    val context = LocalContext.current
    return remember(context) {
        runCatching {
            Settings.Global.getFloat(context.contentResolver, Settings.Global.ANIMATOR_DURATION_SCALE, 1f) == 0f
        }.getOrDefault(false)
    }
}

@Composable
fun InfinityTheme(content: @Composable () -> Unit) {
    val reduced = rememberReducedMotion()
    // WP4: the Command palette applies through LocalInfinity, so every Infinity screen adopts it.
    val tokens = remember(reduced) { InfinityTokens(colors = InfinityColors.command(), motion = InfinityMotion(reduced = reduced)) }
    val c = tokens.colors
    val scheme = darkColorScheme(
        primary = c.cyan,
        onPrimary = c.void,
        primaryContainer = c.panelRaised,
        onPrimaryContainer = c.text,
        secondary = c.blue,
        onSecondary = c.void,
        secondaryContainer = c.panelRaised,
        onSecondaryContainer = c.text,
        tertiary = c.violet,
        onTertiary = c.void,
        tertiaryContainer = c.panelRaised,
        onTertiaryContainer = c.text,
        background = c.background,
        onBackground = c.text,
        surface = c.panel,
        onSurface = c.text,
        surfaceVariant = c.panelRaised,
        onSurfaceVariant = c.textMuted,
        surfaceTint = c.cyan,
        surfaceContainerLowest = c.void,
        surfaceContainerLow = c.panel,
        surfaceContainer = c.panel,
        surfaceContainerHigh = c.panelRaised,
        surfaceContainerHighest = c.panelRaised,
        outline = c.lineStrong,
        outlineVariant = c.line,
        error = c.red,
        onError = c.void,
        errorContainer = c.panelRaised,
        onErrorContainer = c.red,
    )
    // CP-057: light content is the default outside a Surface (icon buttons, sheets, previews).
    CompositionLocalProvider(LocalInfinity provides tokens, LocalContentColor provides c.text) {
        MaterialTheme(
            colorScheme = scheme,
            typography = infinityTypography(),
            shapes = ThanosShapes,
            content = content,
        )
    }
}

// ------------------------------------------------------------------ components
@Composable
fun SectionTitle(text: String, modifier: Modifier = Modifier, trailing: @Composable (() -> Unit)? = null) {
    Row(modifier.fillMaxWidth().padding(top = Infinity.spacing.s), verticalAlignment = Alignment.CenterVertically) {
        Box(Modifier.width(3.dp).heightIn(min = 14.dp).background(Infinity.colors.cyan, RoundedCornerShape(2.dp)))
        Spacer(Modifier.width(8.dp))
        Text(
            text.uppercase(),
            style = MaterialTheme.typography.titleSmall,
            color = Infinity.colors.cyan,
            modifier = Modifier.weight(1f).semantics { heading() },
        )
        trailing?.invoke()
    }
}

/** A bordered terminal panel: the basic container of every Infinity screen. */
@Composable
fun TerminalPanel(
    modifier: Modifier = Modifier,
    title: String? = null,
    accent: Color? = null,
    content: @Composable () -> Unit,
) {
    val c = Infinity.colors
    val shape = Infinity.tokens.shapes.panel
    Column(
        modifier
            .fillMaxWidth()
            .background(c.panel, shape)
            .border(1.dp, accent?.copy(alpha = 0.55f) ?: c.line, shape)
            .padding(Infinity.spacing.l),
        verticalArrangement = Arrangement.spacedBy(Infinity.spacing.s),
    ) {
        if (title != null) {
            Text(title, style = MaterialTheme.typography.titleMedium, color = c.text, modifier = Modifier.semantics { heading() })
        }
        content()
    }
}

@Composable
fun StatusChip(text: String, color: Color, modifier: Modifier = Modifier, pulsing: Boolean = false) {
    val shape = Infinity.tokens.shapes.chip
    Row(
        modifier
            .background(color.copy(alpha = 0.14f), shape)
            .border(1.dp, color.copy(alpha = 0.5f), shape)
            .padding(horizontal = 10.dp, vertical = 4.dp)
            .semantics(mergeDescendants = true) { contentDescription = text },
        verticalAlignment = Alignment.CenterVertically,
    ) {
        StatusDot(color, pulsing)
        Spacer(Modifier.width(6.dp))
        Text(text, style = MaterialTheme.typography.labelSmall, color = color)
    }
}

@Composable
fun StatusDot(color: Color, pulsing: Boolean = false) {
    val motion = Infinity.tokens.motion
    val a = if (pulsing && !motion.reduced) {
        val t = rememberInfiniteTransition(label = "pulse")
        val v by t.animateFloat(0.35f, 1f, infiniteRepeatable(tween(motion.pulseMs), RepeatMode.Reverse), label = "alpha")
        v
    } else 1f
    Box(Modifier.size(7.dp).alpha(a).background(color, CircleShape))
}

@Composable
fun FactRow(label: String, value: String, valueColor: Color? = null) {
    val c = Infinity.colors
    Row(Modifier.fillMaxWidth().semantics(mergeDescendants = true) {}, horizontalArrangement = Arrangement.spacedBy(Infinity.spacing.m)) {
        Text(label, style = MaterialTheme.typography.bodySmall, color = c.textMuted, modifier = Modifier.weight(0.42f))
        Text(value, style = DataStyle, color = valueColor ?: c.text, modifier = Modifier.weight(0.58f))
    }
}

@Composable
fun MetricTile(label: String, value: String, color: Color, modifier: Modifier = Modifier) {
    val c = Infinity.colors
    Column(
        modifier
            .background(c.panelRaised, Infinity.tokens.shapes.panel)
            .border(1.dp, c.line, Infinity.tokens.shapes.panel)
            .padding(Infinity.spacing.m)
            .semantics(mergeDescendants = true) {},
    ) {
        Text(value, style = MetricStyle, color = color)
        Text(label, style = MaterialTheme.typography.labelSmall, color = c.textMuted)
    }
}

@Composable
fun LoadingLine(text: String) {
    Row(
        Modifier.fillMaxWidth().heightIn(min = 40.dp).semantics(mergeDescendants = true) { contentDescription = text },
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(Infinity.spacing.s),
    ) {
        CircularProgressIndicator(Modifier.size(16.dp), strokeWidth = 2.dp, color = Infinity.colors.cyan)
        Text(text, style = MaterialTheme.typography.bodySmall, color = Infinity.colors.textMuted)
    }
}

@Composable
fun EmptyState(title: String, detail: String) {
    TerminalPanel {
        Text(title, style = MaterialTheme.typography.titleMedium, color = Infinity.colors.text)
        Text(detail, style = MaterialTheme.typography.bodySmall, color = Infinity.colors.textMuted)
    }
}

@Composable
fun ProblemBanner(title: String, detail: String, color: Color, onRetry: (() -> Unit)?, stale: Boolean) {
    TerminalPanel(accent = color) {
        Text(title, style = MaterialTheme.typography.titleSmall, color = color)
        Text(detail, style = MaterialTheme.typography.bodySmall, color = Infinity.colors.text)
        if (stale) {
            Text("The data below is from the last successful response.", style = MaterialTheme.typography.bodySmall, color = Infinity.colors.textMuted)
        }
        if (onRetry != null) OutlinedButton(onClick = onRetry) { Text("Retry") }
    }
}

package ai.thanos.core.design

import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.darkColorScheme
import androidx.compose.material3.lightColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.ui.graphics.Color

// Master plan v1.0 Command Desk palette (WP4). same values as InfinityColors.command().
private val Graphite = Color(0xFF0B0E14)
private val Surface = Color(0xFF12161F)
private val OnSurface = Color(0xFFE8EEF7)
private val Muted = Color(0xFF8B97AB)
private val Brass = Color(0xFFD4AF37)
private val OnBrass = Color(0xFF0B0E14)
private val Card = Color(0xFF1A2030)
private val Border = Color(0xFF2A3344)
private val Cyan = Color(0xFF3DE0FF)

private val DarkColors = darkColorScheme(
    primary = Cyan,
    onPrimary = Graphite,
    secondary = Brass,
    onSecondary = Graphite,
    background = Graphite,
    onBackground = OnSurface,
    surface = Surface,
    onSurface = OnSurface,
    surfaceVariant = Card,
    onSurfaceVariant = Muted,
    outline = Border,
    error = Color(0xFFFF6B6B),
    onError = Graphite,
)

private val LightColors = lightColorScheme(
    primary = Color(0xFF8A6A2F),
    onPrimary = Color(0xFFFFF8EC),
    background = Color(0xFFF7F1E6),
    onBackground = Color(0xFF1A160F),
    surface = Color(0xFFFFFBF4),
    onSurface = Color(0xFF1A160F),
    surfaceVariant = Color(0xFFEDE4D4),
    onSurfaceVariant = Color(0xFF5C5346),
    outline = Color(0xFFD4C8B4),
)

@Composable
fun ThanosTheme(
    darkTheme: Boolean = isSystemInDarkTheme(),
    content: @Composable () -> Unit,
) {
    MaterialTheme(
        colorScheme = if (darkTheme) DarkColors else LightColors,
        content = content,
    )
}

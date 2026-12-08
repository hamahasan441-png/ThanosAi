package ai.thanos.core.design

import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.darkColorScheme
import androidx.compose.material3.lightColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.ui.graphics.Color

private val Graphite = Color(0xFF12110E)
private val Surface = Color(0xFF1C1A16)
private val OnSurface = Color(0xFFF3EADC)
private val Muted = Color(0xFFA39888)
private val Brass = Color(0xFFC6A15A)
private val OnBrass = Color(0xFF1A1408)

private val DarkColors = darkColorScheme(
    primary = Brass,
    onPrimary = OnBrass,
    background = Graphite,
    onBackground = OnSurface,
    surface = Surface,
    onSurface = OnSurface,
    surfaceVariant = Color(0xFF2A251E),
    onSurfaceVariant = Muted,
    outline = Color(0xFF3D362C),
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

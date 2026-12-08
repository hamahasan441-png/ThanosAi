package ai.thanos.core.design

import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Typography
import androidx.compose.material3.darkColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.ui.graphics.Color

private val DarkColors = darkColorScheme(
    primary = Color(0xFFD6A15A),
    onPrimary = Color(0xFF1A1208),
    background = Color(0xFF101114),
    surface = Color(0xFF1A1C20),
    onBackground = Color(0xFFE8E4DC),
    onSurface = Color(0xFFE8E4DC),
)

@Composable
fun ThanosTheme(content: @Composable () -> Unit) {
    MaterialTheme(
        colorScheme = DarkColors,
        typography = Typography(),
        content = content,
    )
}

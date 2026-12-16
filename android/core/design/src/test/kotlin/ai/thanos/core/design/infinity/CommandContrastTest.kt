package ai.thanos.core.design.infinity

import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.luminance
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

/** WP4: the Command Desk palette clears WCAG AA (4.5:1) for text and state colours. */
class CommandContrastTest {
    private fun ratio(a: Color, b: Color): Double {
        val la = a.luminance() + 0.05
        val lb = b.luminance() + 0.05
        return (maxOf(la, lb) / minOf(la, lb)).toDouble()
    }

    @Test
    fun paletteMatchesTheMasterPlanHexValues() {
        val c = InfinityColors.command()
        assertEquals(Color(0xFF0B0E14), c.background)
        assertEquals(Color(0xFF12161F), c.panel)
        assertEquals(Color(0xFF1A2030), c.panelRaised)
        assertEquals(Color(0xFF2A3344), c.line)
        assertEquals(Color(0xFF3DE0FF), c.cyan)
        assertEquals(Color(0xFFD4AF37), c.amber)
        assertEquals(Color(0xFF3DDC97), c.emerald)
        assertEquals(Color(0xFFFF6B6B), c.red)
        assertEquals(Color(0xFFE8EEF7), c.text)
        assertEquals(Color(0xFF8B97AB), c.textMuted)
        assertEquals(Color(0xFF2DD4BF), c.teal)
    }

    @Test
    fun textAndStateColoursMeetWcagAaOnCardAndBackground() {
        val c = InfinityColors.command()
        for (bg in listOf(c.background, c.panel, c.panelRaised)) {
            for (fg in listOf(c.text, c.textMuted, c.cyan, c.amber, c.emerald, c.red, c.teal, c.violet, c.blue)) {
                val r = ratio(fg, bg)
                assertTrue("contrast ${"%.2f".format(r)} is below 4.5 for $fg on $bg", r >= 4.5)
            }
        }
    }

    @Test
    fun commandDimensMatchTheMasterPlan() {
        assertEquals(16f, CommandDimens.screen.value)
        assertEquals(12f, CommandDimens.cardGap.value)
        assertEquals(24f, CommandDimens.section.value)
        assertEquals(16f, CommandDimens.cardPadding.value)
        assertEquals(18f, CommandDimens.radius.value)
        assertEquals(52f, CommandDimens.cta.value)
    }
}

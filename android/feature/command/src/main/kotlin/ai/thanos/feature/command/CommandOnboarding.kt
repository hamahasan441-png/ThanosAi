package ai.thanos.feature.command

import ai.thanos.core.design.infinity.CommandDimens
import ai.thanos.core.design.infinity.Infinity
import ai.thanos.core.design.infinity.TerminalPanel
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.Button
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.testTag

/** WP10: optional, skippable three-step onboarding: Focus -> Data -> one test. */
data class OnboardingStep(val title: String, val detail: String)

val CommandOnboardingSteps: List<OnboardingStep> = listOf(
    OnboardingStep("1. Set a focus", "Choose up to three pair and timeframe targets in Data. Autonomous work is refused without a focus."),
    OnboardingStep("2. Get the data", "Data shows the best source for each target and acquires history. A partial download is never marked complete."),
    OnboardingStep("3. Run one test", "Lab tests one instrument, timeframe and window. The report is immutable and hashed. NOT LIVE."),
)

@Composable
fun CommandOnboardingOverlay(step: Int, onNext: () -> Unit, onSkip: () -> Unit, onFinish: () -> Unit) {
    val c = Infinity.colors
    val s = CommandOnboardingSteps[step.coerceIn(0, CommandOnboardingSteps.lastIndex)]
    val last = step >= CommandOnboardingSteps.lastIndex
    Column(
        Modifier.fillMaxSize().background(c.background).padding(CommandDimens.screen).testTag("onboarding"),
        verticalArrangement = Arrangement.spacedBy(CommandDimens.cardGap),
    ) {
        Row(Modifier.fillMaxWidth()) {
            Text("Welcome to THANOS Command", style = MaterialTheme.typography.headlineSmall, color = c.text,
                modifier = Modifier.weight(1f))
            TextButton(onClick = onSkip, modifier = Modifier.heightIn(min = Infinity.spacing.touch).testTag("onboarding-skip")) {
                Text("Skip")
            }
        }
        TerminalPanel(accent = c.cyan) {
            Text("${step + 1} of ${CommandOnboardingSteps.size}", style = MaterialTheme.typography.labelSmall, color = c.cyan)
            Text(s.title, style = MaterialTheme.typography.titleMedium, color = c.text, modifier = Modifier.testTag("onboarding-title"))
            Text(s.detail, style = MaterialTheme.typography.bodySmall, color = c.textMuted)
        }
        Text("NOT LIVE · historical research only.", style = MaterialTheme.typography.labelSmall, color = c.amber)
        Button(
            onClick = { if (last) onFinish() else onNext() },
            modifier = Modifier.fillMaxWidth().heightIn(min = CommandDimens.cta).testTag("onboarding-next"),
        ) { Text(if (last) "Start" else "Next") }
    }
}

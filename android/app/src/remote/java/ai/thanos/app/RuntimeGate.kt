package ai.thanos.app

import androidx.compose.runtime.Composable

/** The remote flavor uses a backend elsewhere: nothing to start here. */
@Composable
fun RuntimeGate(content: @Composable () -> Unit) = content()

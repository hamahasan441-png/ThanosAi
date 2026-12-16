package ai.thanos.core.design

import ai.thanos.core.design.infinity.InfinityTheme
import androidx.compose.runtime.Composable

/**
 * CP-057: THANOS has one theme. The old Phase 01 brass/paper theme and the
 * separate Infinity theme are unified under [InfinityTheme] (dark-first
 * Command palette, shared typography, shapes and motion tokens). Screens use
 * `Infinity.colors` / `MaterialTheme.colorScheme` from the same token set.
 */
@Composable
fun ThanosTheme(content: @Composable () -> Unit) = InfinityTheme(content)

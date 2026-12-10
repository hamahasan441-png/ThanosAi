# UI design system

Tokens live in `android/core/design/.../Theme.kt`.

- Dark: graphite background `#12110E`, brass primary `#C6A15A`.
- Light: warm paper background.
- Material 3 color roles. No extra accent hues in Phase 02.
- Spacing uses 12/16/24 dp steps in the pending screens.

The prompt asked for violet accents. Phase 02 kept the Phase 01 brass identity so the existing dashboard does not gain a second palette. A violet token can be added in a later visual pass if the owner prefers it.

## Infinity tokens (M11)

The Infinity screens use their own dark research-terminal token set in `core/design/.../infinity/InfinityDesign.kt`, inside `InfinityTheme`. The rest of the app keeps the brass theme.

- **Colours:**
  - void `#05070A`, background `#090C11`, panel `#0F141B`, line `#223041`;
  - cyan `#22D3EE` and blue `#60A5FA` for information;
  - violet `#B79CFF` for advanced modules;
  - emerald `#34D399` only for verified evidence;
  - amber `#FBBF24` for uncertainty;
  - red `#F87171` for failure.
- **Type and spacing:** monospace data style, spacing steps of 4/8/12/16/24 dp, and 48 dp touch targets.
- **Charts:** chart tokens with at most 48 bars.
- **Motion:** pulses are dropped when the system animator scale is 0.


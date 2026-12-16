# UI design system

The app has **one theme**: `InfinityTheme` in `android/core/design/.../infinity/InfinityDesign.kt`. `ThanosTheme` in `Theme.kt` delegates to it. The dark Command Desk palette replaces the earlier brass/light theme; there is no light theme and no second palette.

## Tokens

- **Colours (`InfinityColors.command()`):** void `#070A10`, background `#0B0E14`, panel `#12161F`, panelRaised `#1A2030`, line `#2A3344`, lineStrong `#3A465C`, text `#E8EEF7`, textMuted `#8B97AB`, cyan `#3DE0FF`, blue `#5AA9FF`, violet `#B79CFF`, teal `#2DD4BF`, emerald `#3DDC97`, amber `#D4AF37`, red `#FF6B6B`, neutral `#8B97AB`.
- **Role of colours:** cyan for information/running, amber for focus/uncertainty/CTA, emerald for verified/completed, red for failure, violet for research/advanced work, teal for validation, neutral for offline. Every state also has a text label, so colour is never the only signal.
- **Contrast:** `CommandContrastTest` checks the hex values and WCAG AA (4.5:1) for text, muted text and all state colours on background, panel and panelRaised.
- **Material 3 roles:** `darkColorScheme` maps the tokens to primary/secondary/tertiary, surfaces, outlines and error. `LocalContentColor` defaults to the light text colour so icon buttons outside a `Surface` stay legible.
- **Spacing:** 4 / 8 / 12 / 16 / 24 dp; `touch = 48.dp`. Command Desk dimens: screen 16, card gap 12, section 24, card padding 16, radius 18, CTA 52 dp.
- **Shapes (`InfinityShapes`):** chip 8 dp, control 12 dp, panel 18 dp; exposed to Material 3 as `ThanosShapes`.
- **Typography:** display/headline/title/body/label styles; `MetricStyle` for large metric numbers; `DataStyle` and `SmallStat` use `fontFeatureSettings = "tnum"`.
- **Charts (`InfinityChartStyle`):** 2 dp stroke, 1 dp grid at 0.35 alpha, 4 dp bar gap, 140 dp height, at most 48 bars.

## Motion

- `InfinityMotion` holds `shortMs = 150`, `mediumMs = 220`, `longMs = 480`, `pulseMs = 1200` and `reduced`.
- `reduced` is true when `Settings.Global.ANIMATOR_DURATION_SCALE` is 0.
- `ThanosCore` animates only when the state is active, the lifecycle is at least `STARTED` and reduced motion is off. `Completed` is one-shot. Determinate rings need a real `progress` value.

## Shared components

- `ThanosCore` / `AiCoreBadge` — AI core orb with 14 states (`AiCoreState`), Canvas rings, accessible description `AI core: <label>` and visible label. State comes from `deriveAiCoreState` / `deriveAiCoreStateForRuns`; finished history returns Idle.
- `ThanosGlyph` — 25 line icons drawn on Canvas; no icon library dependency.
- `ScreenHeader` — eyebrow, title (heading semantics), detail and optional trailing slot.
- `ActionTile` — tappable row, minimum 56 dp, `Role.Button`, icon + title + detail + chevron.
- `TerminalPanel`, `SectionTitle`, `StatusChip`, `EmptyState`, `LoadingLine`, `MetricTile`, `MetricCard`, `SmallStat`, `JobCard`, charts.

## Rules for new screens

1. Use `Infinity.colors`, `Infinity.spacing`, `Infinity.tokens.shapes` and `Infinity.tokens.motion`; do not add hex colours in feature modules.
2. Start with `ScreenHeader`; place content in `TerminalPanel`; use `ActionTile` for navigation rows and `ThanosGlyph` for icons.
3. Show loading, empty, error and offline states from real data; never invent values or progress.
4. Keep 48 dp touch targets and text labels for every state.
5. Live trading stays hard-disabled; no visual work adds trading controls.

## Current gaps

Large screens (Market Intelligence, Quant Lab, Trading Center, Security Center) still contain raw styling and hardcoded chart colours. See `docs/VISUAL_UNIVERSE_AUDIT.md` for the full 30-screen audit, gaps and screenshots.

# THANOSAI Visual Universe audit and delivery (CP-057)

Date: 2026-12-16. Branch: `visual-universe-cp057`, based on `main` at `4ff67ac` (CP-056).
Source request: `THANOSAI_Complete_Visual_Universe_Master_Prompt.txt` (attached by the owner, not committed).
Scope: Compose UI, design tokens, shared components, motion, accessibility and visual QA. No backend, route, testTag or feature change; no new dependency; live trading stays hard-disabled.

The prompt asks for a 30-screen audit, one theme, an AI core, shared components, a global shell and command bar, motion and reduced-motion behaviour, accessibility, responsive layouts, tests, screenshots and an evidence-based report. This document records what exists, what CP-057 changed, what is **not** complete, and what was actually run.

## 1. What CP-057 changed

| Area | Change | File(s) |
| --- | --- | --- |
| One theme | `ThanosTheme` now delegates to `InfinityTheme`. The dark Command Desk palette, typography, shapes and motion tokens apply to every Compose screen. The old brass/light theme is gone. | `android/core/design/.../Theme.kt`, `infinity/InfinityDesign.kt` |
| Tokens | `teal` added to `InfinityColors` and `InfinityColors.command()`; shapes set to chip 8 dp / control 12 dp / panel 18 dp; motion adds `mediumMs = 220`, `longMs = 480`; typography adds labels, `MetricStyle` and `DataStyle` (tabular numerals `tnum`); `ThanosShapes` Material 3 shapes; `InfinityTheme` sets `LocalContentColor` to the light text colour so icon buttons outside a `Surface` stay legible. | `infinity/InfinityDesign.kt` |
| Shared primitives | `ThanosCore` (AI core), `AiCoreState` (14 states), `deriveAiCoreState`, `deriveAiCoreStateForRuns`, `aiCoreColor`, `AiCoreBadge`, `ThanosGlyph` (25 Canvas line icons, no icon dependency), `ScreenHeader`, `ActionTile` (minimum 56 dp, `Role.Button`). | `infinity/VisualUniverse.kt` |
| Existing components | `TerminalPanel` 16 dp padding; `SectionTitle` cyan accent bar; `EmptyState`, `StatusChip`, `MetricTile`, `MetricCard` on `MetricStyle`, `SmallStat` tabular numerals; `PriceEntriesChart` grid lines; `EquityChart` zoom/tap kept. | `infinity/InfinityDesign.kt`, `infinity/CommandComponents.kt` |
| AI chat API | `ChatMessageDto`, `ChatRequestDto`, `ChatReplyDto`, `AiChatApi.chat`, `RetrofitAiChatApiFactory` call the existing `POST /api/v1/ai/chat`. | `android/core/network/.../AiChatApi.kt` |
| Global shell | Adaptive shell: `TopAppBar` with THANOS mark, screen title, command access, alerts and More; status row with AI core badge, connection chip and freshness; `NavigationRail` at 600 dp and wider, `NavigationBar` below; line icons on every tab; alerts dialog; onboarding overlay at root. Existing NavHost routes and testTags kept. | `android/app/.../ThanosApp.kt`, `ShellStatus.kt`, `CommandViewModels.kt` |
| Command bar | `CommandAccessSheet` / `CommandAccessContent`: opens any of 17 real screens by name; free text goes to the real `/ai/chat` endpoint; shows busy, cancel, backend error (input kept) and read-only answer with provider/model. It cannot trade, change settings or run shell commands. | `android/feature/command/.../CommandAccess.kt`, `android/app/.../CommandAccessViewModel.kt` |
| Command Center | Hero panel with `ThanosCore` tied to real backend/job state, core label and description; Shortcuts panel (Quant Lab, Lab, Research, Strategy experiments, Knowledge Galaxy); screen headers on Lab and Improve; all old testTags and texts kept. | `android/feature/command/.../CommandHome.kt` |
| Infinity shell | Section rail uses line icons; header has two rows with `THANOS · INFINITY`, title, `AiCoreBadge` from real run states and identity/research chips. | `android/feature/infinity/.../InfinityShell.kt` |
| Restyled screens | Command Center, More, Lab, Improve, Pending destinations, Dashboard/Home, Agent Center, Memory Center, Research Center, Workflows, Engineering Center, plus the Infinity shell. | `feature/command`, `feature/dashboard`, `feature/infinity` |

## 2. Design tokens (single source)

`InfinityTheme` is now the only theme. `ThanosTheme` is a thin wrapper around it.

| Token | Value |
| --- | --- |
| Colours (`InfinityColors.command()`) | void `#070A10`, background `#0B0E14`, panel `#12161F`, panelRaised `#1A2030`, line `#2A3344`, lineStrong `#3A465C`, text `#E8EEF7`, textMuted `#8B97AB`, cyan `#3DE0FF`, blue `#5AA9FF`, violet `#B79CFF`, teal `#2DD4BF`, emerald `#3DDC97`, amber `#D4AF37`, red `#FF6B6B`, neutral `#8B97AB` |
| Spacing | 4 / 8 / 12 / 16 / 24 dp; touch target 48 dp |
| Shapes | chip 8 dp, control 12 dp, panel 18 dp |
| Motion | `shortMs` 150, `mediumMs` 220, `longMs` 480, `pulseMs` 1200; `reduced` from the system animator scale |
| Typography | Display/headline/title/body/label styles; `MetricStyle` for large numbers; `DataStyle` and `SmallStat` use `fontFeatureSettings = "tnum"` so numbers align |
| Charts | stroke 2 dp, grid 1 dp at 0.35 alpha, bar gap 4 dp, height 140 dp, at most 48 bars |

Contrast: `CommandContrastTest` checks the exact hex values and WCAG AA (4.5:1) for text, muted text and all state colours (now including teal, violet and blue) on background, panel and panelRaised.

## 3. AI core states and mapping

`ThanosCore` draws a Canvas core: concentric rings, a centre point and a rotating progress arc. Every state has a visible label and an accessible description (`"AI core: <label>"` plus the description); colour is never the only signal.

| State | Colour | Selected only when |
| --- | --- | --- |
| Idle | cyan | backend not running, or no running job; finished/failed history |
| Observing | cyan | defined; no automatic trigger in CP-057 |
| Receiving data | cyan | defined; no automatic trigger in CP-057 |
| Processing | cyan | backend `running` with at least one running job |
| Reasoning | violet | defined; no automatic trigger in CP-057 |
| Researching | violet | a running Infinity/research/cycle/program/discovery workflow |
| Running a backtest | violet | a running `quant.test`/backtest workflow |
| Running walk-forward validation | violet | a running workflow id containing `walk` |
| Learning from completed experiments | violet | a running workflow id containing `learn`/`improv` |
| Validating | teal | a running verify/validate/calibrate workflow |
| Completed | emerald | one-shot after an active state ends (not from history) |
| Warning | amber | backend reports rate limiting |
| Error | red | defined; no automatic trigger in CP-057 |
| Offline | neutral | backend `failed`/`offline` or the shell is offline |

Rules held in code and tests:

- `deriveAiCoreState` claims "Processing" only for `backend == "running"` and `runningJobs > 0`. `starting` and unknown states return Idle, never a fake working state.
- `deriveAiCoreStateForRuns` returns Idle when no workflow is `Running`; completed or failed history never keeps the core active.
- Animation runs only when the state is active, the lifecycle is at least `STARTED`, and reduced motion is off. `Completed` is a one-shot, non-looping state.
- Determinate rings appear only with a real `progress` value (backtest / walk-forward). There is no synthetic progress.

## 4. Screen-by-screen audit (30 requested areas)

Legend for "CP-057 result": **Done** = restyled or newly built to the shared system; **Partial** = inherits the unified theme and typography through `MaterialTheme` but keeps custom raw styling; **Gap** = no Android screen exists.

| # | Requested screen | Existing route / screen | Before CP-057 | CP-057 result | Remaining gap |
| --- | --- | --- | --- | --- | --- |
| 1 | Splash / startup | no splash; embedded gate | Embedded setup gate only | Gap | No dedicated startup animation. Remote starts at Command Center; embedded gate unchanged |
| 2 | Onboarding | `CommandOnboardingOverlay` | Existing 3-step overlay; brass tokens previously | Partial (inherits theme) | Not rebuilt with `ThanosCore` or new header; manual visual check not done |
| 3 | Main dashboard / Command Center | `home` (`CommandHomeScreen`); legacy `dashboard` (`DashboardScreen`) | Command hero without core visual; raw Dashboard | Done | None for these two screens |
| 4 | Global command input | new `CommandAccessSheet` | Missing | Done | Free text depends on a configured backend provider; no streaming; no voice |
| 5 | Market watchlist | Command focus chip; Trading Center market watch section (MT5 telemetry) | No standalone watchlist | Gap | No standalone watchlist screen |
| 6 | Instrument detail | no dedicated route | Missing | Gap | No instrument-detail screen |
| 7 | Full market chart | Infinity/Quant Lab charts; Market Intelligence Chart tab | Charts use raw hardcoded colours | Partial | No full-screen OHLCV chart with crosshair/pan/pinch zoom; charts inherit theme only partly |
| 8 | Market Intelligence | `intelligence` (`MarketIntelligenceScreen`) | Raw styling, hardcoded colours | Partial (theme inherited) | Screen not restyled with `ScreenHeader`/`TerminalPanel`; raw chart colours remain |
| 9 | AI Reasoning Center | backend `POST /reasoning/analyze` (CP-056) | No Android screen | Gap | No Android screen for the reasoning engine |
| 10 | Quant Lab | `quant`, `quant/{section}` | Raw styling, hardcoded colours | Partial (theme inherited) | 979-line screen not restyled section by section |
| 11 | Backtest configuration | Quant Lab Backtest section | Exists | Partial | Raw controls; not on shared header/panel |
| 12 | Backtest progress | Lab `JobCard`; Quant Lab | Exists | Done for Lab (already shared); Partial for Quant Lab | No determinate ring wired to a live job progress value in the screens |
| 13 | Backtest results | `ResultDetailScreen` (Command), Quant Lab | Exists | Done (inherits unified theme/components) | Some raw text styling remains |
| 14 | Walk-forward configuration | backend research only | Missing | Gap | No Android form |
| 15 | Walk-forward results | Infinity verification/finding screens | Exists | Partial | AI core has the state; no dedicated walk-forward chart |
| 16 | Strategy library | Infinity Research "Strategy DNA" tab | Exists | Partial (Infinity shell restyled) | Tab content keeps its own styling |
| 17 | Strategy detail | Finding / Strategy DNA detail | Exists | Partial | Not audited section by section |
| 18 | Strategy evolution / history | `improve` (`CommandImproveScreen`), Infinity Improvements, Idea Lab | Existing; raw headers | Done for Command Improve | Idea Lab/Infinity Improvements only inherit shell |
| 19 | Knowledge Galaxy | `infinity/graph` (`GraphScreen`) | Exists | Done for shell; Partial for screen body | Graph canvas colours not re-tuned |
| 20 | Risk Center | Trading Center Risk/Exposure sections | Embedded only | Partial | No standalone Risk Center |
| 21 | Experiment Archive | Quant Lab Experiments; Infinity Evidence | Exists | Partial | No standalone archive with filters |
| 22 | Experiment comparison | Quant Lab compare | Exists | Partial | Not restyled |
| 23 | Research workspace | `infinity/research`, `infinity/programs`; `research` (web health) | Exists; Research Center raw | Done for Research Center; shell for Infinity | Infinity research tabs keep custom styling |
| 24 | Agent Center | `agents` (`AgentCenterScreen`) | Raw screen | Done | None |
| 25 | Memory / knowledge management | `memory` (`MemoryCenterScreen`); Infinity Evidence | Raw screen | Done for Memory Center | No screen for CP-056 `/knowledge` documents, contradictions or outdated entries |
| 26 | Engineering workspace | `coding` (`EngineeringCenterScreen`) | Raw screen | Done | None |
| 27 | Security Center | `security` (`SecurityCenterScreen`) | Raw styling | Partial (theme inherited) | 19-section screen not restyled |
| 28 | Workflow management | `workflows` (`WorkflowsScreen`) | Raw screen | Done | None |
| 29 | Trading Center (paper only) | `trading` (`TradingCenterScreen`) | Raw styling; live hard-disabled | Partial (theme inherited) | Screen not restyled; live trading remains hard-disabled |
| 30 | Settings and System Diagnostics | `settings` (embedded: `EmbeddedSettingsScreen`; remote: `PendingScreen`); `system` pending | Raw/pending | Partial for embedded; pending card restyled | No System Diagnostics screen; remote settings remain pending |

Routes that are registered but pending (`chat`, `models`, `cognition`, `files`, `amqi`, `system`, `settings` in Remote) keep their routes and now render the restyled `PendingScreen` with an explicit "not implemented" status. Nothing is labelled complete when it is not.

Other implemented screens present in the code but outside the 30-item list: `infinity/overview`, `infinity/discovery`, `infinity/evidence`, `infinity/activity`, `infinity/ideas`, `infinity/providers`, finding, verification, idea, review and proposal pages, Embedded setup/settings/data panels, `more`. They inherit the unified theme and Infinity shell; their inner content was not individually restyled in CP-057.

### Completed in this pass

- Global shell (top bar, status row, adaptive rail/bottom bar, alerts, onboarding overlay) and More screen.
- Command Center hero, shortcuts, Lab and Improve headers.
- Command Access sheet and its ViewModel.
- Restyled screens: Pending destination cards, Dashboard, Agent Center, Memory Center, Research Center, Workflows, Engineering Center.
- Infinity shell header and rail icons.
- Shared primitives: AI core, badge, 25 line icons, `ScreenHeader`, `ActionTile`, token/typography updates.

### Not completed in this pass (do not report as done)

- Market Intelligence, Quant Lab, Trading Center and Security Center screen bodies still carry raw colours and layout from earlier phases.
- No Android screens for: AI Reasoning Center, Knowledge document management, standalone Risk Center, standalone Experiment Archive/comparison, Walk-forward Lab, System Diagnostics, Market watchlist, Instrument detail, full OHLCV chart, Splash.
- No light theme: the app is dark-first and the old light theme was removed with `ThanosTheme` delegation. Theme switching in Settings is not implemented.
- Sound and haptic settings are not implemented.

## 5. Motion and reduced motion

- `InfinityMotion` holds 150/220/480 ms durations and a 1200 ms pulse; `reduced` is read from `Settings.Global.ANIMATOR_DURATION_SCALE == 0`.
- `ThanosCore` checks `Infinity.tokens.motion.reduced`, the lifecycle owner (`STARTED` or better) and `state.active`; when any condition is false it draws a static frame, no infinite transition.
- Existing pulse components keep their reduced-motion checks (CP-055). The JVM tests confirm the motion tokens; device-level animation smoothness was not observed.

## 6. Accessibility

Implemented:

- `ThanosCore` exposes a merged semantics description `"AI core: <label>"` plus the state description; the visible label is part of the node tree.
- `ScreenHeader` uses heading semantics; section titles use heading semantics.
- `ActionTile` is a button with at least 56 dp height; IconButtons keep 48 dp touch targets; text fields keep labels and error text as text (not colour alone).
- State colours clear WCAG AA on all three surfaces (`CommandContrastTest`).
- Metrics use tabular numerals so columns align; text colours are token-based.
- The command sheet keeps input text after an error and announces busy state with text (`Waiting for the backend…`) and a cancel button.

Not verified: TalkBack pass, large font-scale screenshot pass, keyboard/D-pad focus order, tablet screenshot review (the rail branch is compiled and covered by unit code only), colour-blind simulation.

## 7. Responsive layout

- `ThanosApp` uses `BoxWithConstraints`: at 600 dp and wider it shows a `NavigationRail` plus top bar; below 600 dp it shows the bottom `NavigationBar` in a `Scaffold` with the top bar.
- Only the 411 × 915 dp compact size was rendered in screenshots. The expanded layout was compiled and typechecked but not viewed.

## 8. Verification executed

Local toolchain: JDK 17, Gradle 8.11.1, Android SDK 35 (installed under `/tmp` in the work container). Commands run in `android/` inside `.work/visual`.

| Command | Result |
| --- | --- |
| `$GRADLE :core:design:testDebugUnitTest :core:network:test :feature:command:testDebugUnitTest :feature:infinity:testDebugUnitTest :feature:embedded:testDebugUnitTest :app:testRemoteDebugUnitTest :app:assembleRemoteDebug --no-daemon` (first run, before the last icon-tint / default content-colour edit) | BUILD SUCCESSFUL; 320 tests, 0 failures |
| `$GRADLE :feature:command:testDebugUnitTest --tests "ai.thanos.feature.command.VisualUniverseScreenshotTest" --no-daemon` | BUILD SUCCESSFUL, 5 tests; wrote the 5 PNG files under `docs/visual/` |
| `$GRADLE :domain:test :data:test :app:assembleRemoteDebug --no-daemon` | BUILD SUCCESSFUL; 50 domain tests, 31 data tests, 0 failures; APK built |
| Final combined run after all edits: `$GRADLE :core:design:testDebugUnitTest :core:network:test :feature:command:testDebugUnitTest :feature:infinity:testDebugUnitTest :feature:embedded:testDebugUnitTest :app:testRemoteDebugUnitTest :domain:test :data:test :app:assembleRemoteDebug --no-daemon` | BUILD SUCCESSFUL in 1m 14s; **325 tests, 0 failures** (core:design 7, core:network 127, feature:command 24 incl. 5 screenshot renders, feature:infinity 43, feature:embedded 32, app 11, domain 50, data 31); some tasks were up-to-date from the runs above; APK at `android/app/build/outputs/apk/remote/debug/app-remote-debug.apk` (13,939,775 bytes) |
| Repository checks: `python3 scripts/check_docs_consistency.py`, `check_secrets.py`, `check_module_registry.py`, `check_android_structure.py` | All exit 0: docs consistent (head `0013_test_reports`, newest CP-057); secret scan clean; module registry ok (15 modules); Android structure present (12 paths) |

New tests added by CP-057:

- `VisualUniverseTokensTest` (4): all 14 states exist with labels/descriptions; backend/job mapping; Infinity run mapping; active-state flags.
- `VisualUniverseUiTest` (8): core label and accessible description; hero maps real state (Processing, Offline); offline chip; shortcuts call real callbacks; command filtering; sheet open route; busy/cancel; error keeps input, answer shows provider/model/read-only line.
- `VisualUniverseScreenshotTest` (5): renders the five images below.
- `ShellStatusTest` (4): screen titles, tab/route icons, alerts from reported state, `ShellStatus.sync` for running and offline state.
- `AiChatApiTest` (3): chat request/response DTOs, defaults encoded, error path.
- `CommandContrastTest` updated: teal hex and AA contrast across all surfaces.

Repository checks passed (see the table above); the Android structure script checks paths only and does not compile.

NOT RUN: Android instrumented tests on an emulator or real device; `assembleEmbeddedDebug` (Chaquopy/embedded flavour was not rebuilt here); backend pytest suite (no backend change); Docker sandbox, PostgreSQL, Redis, MT5, live providers; CI.

## 9. Screenshots (Robolectric native graphics, not device captures)

Each image is rendered at 411 × 915 dp, xhdpi, with a representative fixture state (no live data) by `VisualUniverseScreenshotTest`. The top strip showing the test activity title bar belongs to the Robolectric test harness, not to the app UI.

### Command Center

![Command Center](visual/command-center.png)

### AI core states (14)

![AI core states](visual/ai-core-states.png)

### Command access sheet content

![Command access](visual/command-access.png)

### Workflows

![Workflows](visual/workflows.png)

### Engineering Center

![Engineering Center](visual/engineering-center.png)

These images were viewed during the pass. They show the Command Center hero, Shortcuts, the core state colour/label language, the command sheet (answer, provider line, read-only notice), and the restyled Workflows and Engineering screens. They do not prove behaviour on a device, TalkBack output, large-font scaling, the expanded (rail) layout, or any screen listed as Gap/Partial.

## 10. Next actions

1. Restyle the large raw screens in one focused pass each: Market Intelligence, Quant Lab sections, Trading Center, Security Center.
2. Add the missing screens in priority order: AI Reasoning Center (API exists), System Diagnostics, Knowledge documents (API exists), Risk Center, Walk-forward Lab, Experiment Archive/comparison, Market watchlist and instrument detail/full chart.
3. Wire the AI core to real progress values where the backend reports them (backtest, walk-forward) for determinate rings; add triggers for Observing/Receiving data/Reasoning/Error only from real signals.
4. Run the Android Gradle line and CI, build Remote and Embedded APKs, and check both layouts on a real phone, including TalkBack and large font scale.
5. Decide whether a light theme is needed; none exists now.
6. Keep live trading hard-disabled; no visual work may add trading controls.

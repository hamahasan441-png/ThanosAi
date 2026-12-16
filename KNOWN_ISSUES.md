# Known issues

## Visual Universe (CP-057)

1. **Large screens keep raw styling.** Market Intelligence, Quant Lab, Trading Center and Security Center inherit the unified dark Command Desk theme and typography through `MaterialTheme`, but their bodies still carry raw layouts, hardcoded chart and banner colours from earlier phases. Their look is not reviewed as final.
2. **Missing screens.** No Android screen exists for the AI Reasoning Center (`POST /reasoning/analyze`), Knowledge document management (`/knowledge/*`), standalone Risk Center, Walk-forward Lab, Experiment Archive/comparison, System Diagnostics, Market watchlist, Instrument detail, full-screen OHLCV chart with crosshair/pan/pinch zoom, or Splash. Remote Settings remain a pending card.
3. **Dark theme only.** The old light theme was removed when `ThanosTheme` began delegating to `InfinityTheme`. There is no theme switch in Settings.
4. **AI core triggers are conservative.** Only Idle, Processing, Researching, Backtesting, Walk-forward, Learning, Validating, Warning, Completed and Offline are selected automatically today. Observing, Receiving data, Reasoning and Error are defined but have no automatic trigger yet. Determinate rings require a real `progress` value; no screen passes one yet.
5. **Command access is read-only and needs a provider.** Free text calls `POST /api/v1/ai/chat`; without a configured provider the backend refusal is shown and the input is kept. There is no streaming or voice input.
6. **Layout and accessibility verification is partial.** Only the 411 × 915 dp compact layout was rendered (Robolectric native graphics, fixture states, not a device). The 600 dp+ rail layout was compiled but not viewed. TalkBack, large font scale, keyboard focus order and colour-blind checks were NOT RUN. The screenshots show the Robolectric test activity title bar at the top; it is not app UI.
7. **NOT RUN:** real phone or emulator UI, Android instrumented tests, `assembleEmbeddedDebug`, backend suite (no backend change), Docker sandbox, PostgreSQL, Redis, MT5, live providers, CI. Screenshot rendering needed a workaround (`decorView.draw` into a Bitmap) because `captureToImage()` timed out under Robolectric.
8. **Live trading stays hard-disabled.** No visual change added a broker or order path.

## Market science knowledge and reasoning (CP-056)

1. **No fundamental, macro or behavioural data feed.** `research/knowledge/fundamentals.py` validates and time-gates observations that are supplied to it; no calendar, CPI, rate, yield, earnings, news or positioning provider is integrated. Behavioural explanations are catalogue hypotheses only.
2. **The knowledge base is a local JSON-lines file with one writer.** `THANOS_KNOWLEDGE_PATH` enables it. The hash chain detects tampering after the fact, but there is no locking for concurrent writers, no database index and no encryption at rest. It is not connected to the AMQI X store, Infinity learning memory, workflows or Android.
3. **Reasoning is stateless.** `POST /reasoning/analyze` stores nothing and does not verify that a `validation_ref` exists. Probability stays `not_calibrated` unless sourced likelihood ratios are supplied by the caller; the engine does not fit a calibration model.
4. **No Android screen for the new API.** Dedicated AI Reasoning, Walk-Forward Lab, Learning Center, Risk Center, Experiment History, Data Sources and Health, and Detailed Results screens do not exist. Android was not compiled or run here (no SDK/Gradle/JDK).
5. **Annualised return can be very large on short samples.** `annualized_return` uses the market's periods per year with a capped exponent and is only meaningful over long samples; `calmar` inherits that limit. Target exits and the end-of-data close do not pay slippage, so `slippage_cost` covers entry, stop, gap-stop and time exits only.
6. **NOT RUN:** Android Gradle/JVM/Robolectric tests and UI viewing, a real phone, Docker sandbox, PostgreSQL, Redis, MT5, live providers, CI.

1. Android SDK and Gradle were not installed where Phase 01 was authored locally, so the first local report could not compile the app. GitHub Actions later passed `:domain:test`, `:core:network:test`, and `:app:assembleDebug` on commit `e3da94b`. The Android client is still a shell plus pending screens. Phase 03 adds catalog DTOs only.
2. Docker was not installed locally. `docker compose config` was not run on the authoring machine. The `compose-config` job passed on `e3da94b`.
3. Pytest emits two dependency warnings (FastAPI OpenTelemetry import path, Starlette `httpx` versus `httpx2`). The suite still passed. They are not product defects, and they were not suppressed.
4. Development Redis in Compose has no password. It is not published on a host port. Do not reuse that service definition in production.
5. HTTP from the Android client is limited to localhost, 127.0.0.1, and the emulator alias 10.0.2.2. A physical device on a LAN address cannot use cleartext with the current factory. That is intentional until a debug policy says otherwise.
6. Dependency pins are conservative and known to exist: Android Gradle Plugin 8.7.3 until the green AGP 8.10.1 pull request is merged, Kotlin 2.0.21, Compose BOM 2024.12.01, Gradle 8.11.1 on CI. They are not a claim about the newest 2026 releases.
7. No `LICENSE` file. The repository is public. External use is not granted by default.
8. The GitHub repository description was `Trading` at audit time. This phase did not change the description through the API. The README now states the full scope.
9. Alembic revision `0001_baseline` has never been applied to PostgreSQL here.
10. `THANOS_LIVE_TRADING_ENABLED=true` still fails process startup. There is no MT5 order path.
11. CI check names confirmed on `3779ed8` are `backend-tests`, `secret-scan`, `compose-config`, `android-jvm`, and `android-assemble`. Action majors were updated after that commit. Run https://github.com/hamahasan441-png/ThanosAi/actions/runs/48101282376 on `228710e` succeeded for the same five checks.

## Master plan v1 WP0: embedded without login + five-tab skeleton (CP-045)

1. **Android NOT RUN here.** No Android SDK in the authoring container, so the embedded gate, the five-tab `ThanosApp` navigation, the auto sign-in and the 401 re-mint were not compiled or run on the JVM/Robolectric locally; CI builds and tests both flavours. NOT RUN on a phone: opening straight to THANOS Command with no login, and the two-factor fallback to the in-app sign-in.
2. **The five tabs are a skeleton.** `Cmd | Data | Lab | Graph | Improve` point at existing screens for now (Cmd→Dashboard, Data/Lab→Quant Lab sections, Graph→Infinity Graph, Improve→Infinity Research); later work packages (WP2–WP8) fill the test bench, graph and improve loop. Every pre-WP0 route stays reachable from **More**.
3. **Two-factor / multi-account owners keep a password sign-in.** When the embedded owner has MFA, or an imported install has more than one account, the in-process session is refused (`mfa_enabled` / `not_single_owner`) and the app falls back to the Security Center sign-in; this fallback was not exercised on a phone.
4. **The local session depends on a single SQLite owner row.** A second connection opens briefly while the server runs; SQLite's 30 s busy timeout covers it. Not stress-tested under heavy concurrent writes on a device.

## Pillar 1: surviving Android, export and import (CP-044)

1. **Not run on a real phone:** the sticky service restart after a kill, the notification's Stop action, export and import through the system file pickers, and the resource numbers. The 24-hour screen-off run is the owner's (`docs/NEXT_LEVEL_PLAN.md`). The service code has no automated test; it compiles.
2. **Some vendors never restart sticky services** (aggressive battery savers). Then work resumes when the app is next opened, through the same lease release.
3. **Provider keys are not in an export** by design (Android Keystore); they must be entered again after an import on another phone.
4. **The replaced data is kept** in `files/thanos.before-import` and uses storage until a later import replaces it; the app has no button to delete it yet.
5. **An export needs free space** for one copy of the data in the app's cache before the system picker copies it out, and an import needs space for the staged copy plus the kept one.
6. **No resource limit is enforced** on the phone; resources are measured and shown only. The compute limits of M13 still apply to compute jobs.
7. **The embedded APK was not built locally** (no NDK or pydantic-core wheel here): `:app:compileEmbeddedDebugKotlin` was compiled with the Python packaging step skipped; CI builds the full embedded APK.

## Master audit and release hardening (CP-043)

1. **Not a release candidate.** Verdict PARTIALLY VERIFIED; the open acceptance criteria and their blockers are in `docs/RELEASE_READINESS.md`.
2. **Phone schema changes must be additive.** `create_and_upgrade` adds nullable columns only. A required column, a type change, a rename or a drop is refused on a phone database; such a change needs a reviewed migration path, and owners should export first (export exists from CP-044).
3. **SQLite stores carry no schema version stamp.** Compatibility is inferred from the columns present.
4. **APK checks on real APKs run only in CI.** This session had no Android SDK. The first real run (CI 49016112179) accepted both debug APKs; the `--release` path (debuggable, cleartext) has not run on a real release APK because `android-release` has not been dispatched.
5. **Android dependencies are not audited by a tool.** `pip-audit` covers Python only.
6. **No Monte Carlo, scenario or stress analysis in the risk engine,** and no automatic strategy degradation or retirement event (`docs/MASTER_AUDIT_2026.md` §9, §11).
7. **Not run in this session:** Android builds (no SDK), the Docker sandbox test and Compose (no daemon), a real phone, an MT5 terminal, any live AI provider call.

## THANOS M28 signed release APK (CP-042)

1. **R8 is off.** The release APK is not minified or obfuscated (55.6 MB): Hilt, kotlinx.serialization and the Python bridge have no tested keep rules yet.
2. **Moving from a debug install deletes the data.** The debug and release keys differ, so Android requires an uninstall; the app has no export to the phone's files yet (`allowBackup=false`). The owner, provider keys and research must be recreated once.
3. **The keystore is the owner's to keep.** Losing it means every later version needs an uninstall, as in item 2.
4. **The CI release job does not publish the APK** (public repository); it only verifies the signature.
5. **Not run:** the release APK on a real phone; data acquisition, a cycle and the Live screen on any Android device (the emulator here has no internet).

## THANOS Infinity M27 research focus, Kraken and the cross-source check (CP-041)

1. **The universe is not complete.** The user asked for the seven majors, gold, silver and indices.
   - Acquirable now: EURUSD, GBPUSD, USDJPY, XAUUSD, XAGUSD (Dukascopy) and USDCHF, AUDUSD, USDCAD (Kraken).
   - **Not added:** NZDUSD (not on Kraken; Dukascopy probe incomplete), Dukascopy history for USDCHF, AUDUSD and USDCAD, and the six index CFDs with their `index_cfd` session. Dukascopy answered 503 during the probe, and no symbol is added without a verified probe and scale check.
2. **Kraken is a window, not a history.** It serves only the last 720 bars of each interval (H1: about 30 days). Older ranges are refused with the first bar Kraken still serves. Its prices are trades, with no spread.
3. **USDJPY has no second source.** Kraken's USDJPY market was too thin (286 of 701 H1 bars without a trade; median 96 bp from the ECB fixing), so it is not mapped.
4. **ECB fixings are a check only.** One fixing a day at 14:15 Frankfurt time; USD pairs are derived from two EUR fixings. The check is not a price source.
5. **The focus governs autonomous work and explicit requests only while it is set.** With no focus, an explicit cycle, programme or comparison on any instrument behaves as before M27; only the autonomous scan and its schedules are refused.
6. **Dukascopy throttling.** During the real run Dukascopy answered 503 and slow chunks. The 30-day target acquisitions ended `partial` at first and needed three `resume` passes to complete. Nothing resumes a partial acquisition by itself: the owner presses resume. Failed chunks are not filled; partial data is not registered.
7. **Not run:** the target picker on a device or emulator.

## THANOS Infinity M26 market views and navigation (CP-040)

1. **The Live market view is not a stream.** It draws the feed's newest snapshot when the feed is opened. A new snapshot appears only when the feed is opened again.
2. **The physics profile is slow on large datasets.** It runs surrogates on the server, so the Quant Lab client waits up to 300 s; the default is 19 surrogates.
3. **The regime band and physics gauges are computed on request**, never by themselves, so as not to spend compute on every view.
4. **Not run:** any of these screens on a device or emulator.

## THANOS Infinity M25 autonomous research programmes (CP-039)

1. **The Live charts planned for M25 are not built.** The Live screen has the Data and Programmes lanes but no price stream, regime band or physics gauge. **Later:** M26 (CP-040) draws them in Quant Lab's Live feed view, for the newest snapshot.
2. **A programme stops after each round until a person retires the holdout.** This is by design (holdout retirement is a human decision), so a programme does not run many rounds on its own.
3. **The real run's later bars were historical.** The feed's clock started at 2026-09-15 and was then set to real time; the bars were fetched only after pre-registration. On a live feed a programme waits for new bars.
4. **The Android form takes a typed feed id.** There is no feed picker yet.
5. **Not run:** a programme on a phone; a second round.

## Keyless web search, changeable provider models and HTTP 429 handling (CP-038)

1. **Keyless search can be refused.** DuckDuckGo may answer with a human check, and Wikipedia rate limits shared addresses. Both happened from this cloud container. THANOS reports the refusal and falls back; it never tries to pass a check. If every provider refuses, the search fails with the wait, and nothing is invented.
2. **DuckDuckGo Lite is an HTML page, not an API.** A change to its markup can make the parser find no results. The tests use a hand-made page in its current structure, not a captured one.
3. **Chosen model ids are not checked against the provider.** A typo is stored and fails at the first call. Discovery lists what the provider offers, and a probe tests one model.
4. **Cooldowns live in memory.** A restart forgets a provider's or a search provider's wait, so the first call after a restart may earn another 429.
5. **Android retries at most twice and waits at most 10 s.** A longer `Retry-After` is shown on the screen, and the user tries again.
6. **Not run:** any of this on a phone; a live provider 429; a live chat with a chosen model.

## THANOS Infinity M24 tick replay, measured costs and strategy conditions (CP-037)

1. **The replay has no order book.** Fills are at Dukascopy's top-of-book bid or ask after a latency. There is no queue position, partial fill, market impact or broker rejection, and a target fills at its price whenever a quote crosses it.
2. **Dukascopy's spread is one venue's.** Another broker's spread differs; commission and swap are not in the data. Latency drift is mid movement during the latency, not broker slippage.
3. **Only Dukascopy tick datasets can be replayed or carry measured costs.** Binance and Dukascopy candle datasets are refused (`not_tick_data`, `no_measured_spread`). A window with a missing hour is refused rather than filled.
4. **The real replay used an illustrative rule.** It was not pre-declared and is not a finding. A replay computes no statistic.
5. **Strategy DNA with measured costs or a context filter was not run on real data.** No real record passes the M15 gate, and the robust M9 findings are on Binance datasets without a spread column.
6. **One cached quote set.** The API keeps the quotes of the last replayed window in memory (one entry), so frames for another replay re-read and re-decode the raw files (0.4 s for five days of EURUSD here; slower on a phone).
7. **Not run:** the Replay player on a phone; the emulator.

## THANOS Infinity M23 liquidity, order flow and regimes (CP-036)

1. **Kyle's λ is contemporaneous.** Taker flow and the return are measured over the same bar, so the `out_of_sample_supported` verdicts confirm price impact, not a forecast. They cannot be traded.
2. **Flow exists only where the exchange publishes it.** Binance bars carry taker-buy volume. Dukascopy volume counts quotes, so Amihud and VPIN are refused there. Bulk-volume classification is used only without flow and is labelled as an estimate.
3. **The spread estimators are unvalidated on Binance.** Binance bars carry no measured spread, so Roll and Corwin–Schultz are shown with that warning. On H1 bars they also measure noise. The check against a measured spread needs a Dukascopy tick dataset; the EURUSD acquisition had not finished at the M23 commit. It ran with M24 (CP-037): Corwin–Schultz median ratio 0.98, Roll 1.35, both negatively correlated with the measured spread over four windows.
4. **Dukascopy is slow and returns HTTP 503 often.** One hourly tick file per request took 13 to 90 seconds and sometimes much longer, so a multi-day tick range takes hours.
5. **The forward holdouts were read again.** BTC and ETH H1 in the `m23real` folder each have one more configuration used (Kyle). That folder is separate from the CP-033 folder.
6. **PELT lanes are retrospective, and BOCPD's changes come late** (median 99 to 199 bars on real H1). Both are labelled.
7. **Not run:** the Liquidity and Regimes sections on a phone; Glosten–Milgrom on a real tick dataset with a forward holdout.

## THANOS Infinity M22 symbolic regression and law validation (CP-035)

1. **Template records cannot reach `robust_under_stress`.** The template verifier has no stress suite and no cost model, so its best verdict is `out_of_sample_supported`, and the M15 strategy gate stays closed to template records. This is by design until both exist.
2. **Only the physics family has met real data in the verifier.** The scaling, events, tail, levels and spread holdout tests are tested on synthetic series only.
3. **GP is bounded by wall-clock time.** The Pareto front, and with it the selected equation, can differ on slower hardware such as a phone.
4. **The forward holdouts have been read again.** BTC and ETH H1 each have 10 of 20 configurations used (8 in CP-033, 2 in CP-035).
5. **Not run:** a template verification or a GP-2 cycle on a phone.

## THANOS Infinity M21 market physics (CP-034)

1. **Dukascopy candle datasets carry flat filler bars.** EURUSD M1 has 5,760 zero-volume flat bars over weekends, and 31.1% of its returns are exactly zero. The physics templates refuse it. The CP-026 EURUSD M1 template results were computed with those bars in the series and should be re-run on a cleaned version.
2. **Physics records were verified on the forward holdout in M22 (CP-035).** All four statistically interesting records are `out_of_sample_supported`.
3. **Multifractality power is 0.8** at 20,000 bars (ten seeds); the template refuses fewer than 10,000 bars.
4. **Not run:** the profile or a physics cycle on a phone. CI passed 7/7 on the M21 commit `f53e0aa`.

## THANOS Infinity M20 extension feeds and forward validation (CP-033)

1. **No flow on old rows.** Taker-buy volume is kept from M20 on. Extended versions carry NaN on the rows stored before it, so `order_flow_research` eligibility fails for them as a whole (observed share below 0.95).
2. **The forward holdouts have been read once.** Each has 8 of 20 configurations used, by the 16 pre-declared candidates. Later configurations must be pre-declared too.
3. **The first verification pass** rejected every candidate because of a verifier bug (CP-033), fixed in the same milestone. Its 16 reports stay in the knowledge store as records of that run; pass 2's reports are the ones to read.
4. **Not run:** an extension feed on a phone; `0011_feed_extends` on a deployment (it ran on a local PostgreSQL 16 in tests). CI passed on the M20 commit `166c714` (seven checks).

## THANOS Infinity M19 live market data (CP-032)

1. **Late Dukascopy hours stay gaps.** A tick file is read one hour after its hour closes. If Dukascopy has not published it by then, the hour is recorded as a `no_data` gap and is not fetched again.
2. **Followable providers.** Only `binance` and `dukascopy_ticks` can be followed. Dukascopy candles and MT5 exports cannot.
3. **No crypto quotes.** Binance feeds record klines only, so their datasets have no spread. `bookTicker` is not used.
4. **Shared slots.** Feeds share the acquisition concurrency limit. When it is full, a poll records `deferred` and waits for its next run.
5. **The ledger ignores sessions.** The gap ledger does not apply the session calendar, so FX weekends and minutes without quotes appear as gaps; snapshot quality assessments do apply it.
6. **Assessments of the real-data run.** The run's snapshots were assessed before the tick volume meaning was declared, and read `volume_semantics: unknown`. Assessments are immutable.
7. **Not run:**
   - a feed on a phone, or for longer than two polls;
   - `0010_quant_feeds` on a deployment (it ran on a local PostgreSQL 16 in tests);
   - CI on this branch, until GitHub runs it.

## THANOS Infinity M12 Idea Lab and providers (CP-024)

- **No provider was live-tested.** The build environment has no provider credential. Every provider test (Anthropic, Gemini, OpenAI-compatible) uses an httpx MockTransport and is labelled MOCKED. Status there is `not_configured`; with a key and no probe, it is `configured_not_live_tested`.
- **Android:** NOT RUN on a device or emulator, or against a live backend. Android lint: run in CP-031 with no errors.
- **Three candidate categories are not testable yet:** `liquidity`, `session` and `structural_break`. They are stored with the reason.
- **Per-process provider health.** Telemetry, cooldown and circuit state reset when the API restarts, and are not shared across replicas.
- **An approved proposal starts one ordinary `infinity.cycle`** on its datasets. The cycle chooses its own questions, so the proposal's exact relation may or may not be among them. The proposal links to the cycle report.
- **CI** had not finished on the M12 commit at the time of writing.

## THANOS Infinity M11 Android command center (CP-023)

- **Not run on a device or emulator.** The screens passed 15 Compose UI tests under Robolectric. No instrumented test or manual walkthrough against a live backend was executed.
- **Android lint:** run in CP-031 with no errors.
- **Pre-existing path defect (now fixed).** Six existing Retrofit interfaces (AMQI, discovery, intelligence, quant, trading, workflow) resolved to `/api/v1/api/v1/...`, so their screens could never have reached the backend. CP-023 fixed the paths. Those screens were not re-tested on a device either.
- **Data the backend does not expose.**
  - Regime timelines, anomaly event lists and per-alignment missing-bar counts have no endpoint. The Android screens say so and draw nothing.
  - Hypothesis records stored before CP-023 can link a regime-conditional finding to the other level's hypothesis. The UI warns, but the records are not rewritten.
- **Local dependency resolution.** In the authoring sandbox, Maven Central rate-limited Robolectric artifacts (HTTP 429), so the local run used Google's Maven Central mirror through an uncommitted Gradle init script. CI resolves from Maven Central as before.

## Dependabot pull requests

The red checks on the open Dependabot PRs were not compile failures in the Phase 03 tree. They ran against an older workflow that still called `android-actions/setup-android` and asked sdkmanager for the removed `tools` package.

| PR | Change | Decision |
| --- | --- | --- |
| 1 | setup-python 7 | Applied on main with the current SDK install step. |
| 2 | checkout 7 | Applied on main. |
| 3 | Retrofit 3.0.0 | Applied. 3.x keeps binary compatibility with 2.x. OkHttp is 4.12.1 on main. Not compiled in the authoring environment. |
| 4 | gradle/actions 6 | Applied. This PR was already green before the bump. |
| 5 | setup-java 6 | Applied on main. |
| 7 | AGP 9.5.3 | Not applied. That plugin requires Gradle >= 9.6. CI uses 8.11.1. Dependabot will ignore AGP >= 9. |
| 8 | Hilt 2.61 | Not applied. 2.59+ requires AGP 9. 2.58 compiled against AGP 8.10.1, then `:app:kspDebugKotlin` failed because it pulled kotlin-stdlib 2.2.20. The compiler is 2.0.21. Dependabot ignores Hilt >= 2.53. The pin that assembles is 2.52. 2.53–2.57 were not assembled. |
| 9 | Navigation 2.10.2 | Not applied. Navigation 2.10 moved Compose `compileSdk` to API 37, which needs AGP >= 9.2. The old CI log never reached compilation. Dependabot will ignore navigation-compose >= 2.10. |
| 10 | Kotlin 2.5.0 | Not applied. The Kotlin Gradle plugin requires Gradle >= 8.14, and KSP is pinned to the 2.0.21 compiler. Dependabot will ignore Kotlin >= 2.1. |
| 13 | AGP 8.13.2 | Not applied. Requires Gradle >= 8.13. Dependabot ignores AGP >= 8.11. AGP 8.10 still accepts Gradle 8.11.1. |
| 12 | Compose BOM 2026.12.00 | Not applied. `checkDebugAarMetadata` requires compileSdk 37. AGP 8.7.3 max is 35. |
| 11 | OkHttp 5.5.1 | Not applied. Pulls Kotlin stdlib 2.2.21. The project compiler is 2.0.21. |
| 14 | coroutines 1.11.0 | Not applied. 1.10.0 already moved the library to Kotlin 2.1.0. Dependabot ignores coroutines >= 1.10.0. |

| 15 | AGP 8.10.1 | Merged. All five CI checks passed on Gradle 8.11.1. This is the newest AGP that still accepts that Gradle. |
| 16 | hilt-navigation-compose 1.4.0 | Not applied. `checkDebugAarMetadata` requires AGP >= 9.1.0. 1.3.0 also moves `hiltViewModel()` out of the package `ThanosApp.kt` imports. Dependabot ignores >= 1.3.0. |
| 17 | Hilt 2.60.1 | Not applied. The plugin refused AGP 8.7.3 and asked for AGP >= 9.0.0. Same ignore as PR 8. |
| 18 | serialization-json 1.13.0 | Not applied. Kotlin metadata 2.4.0, compiler is 2.0.21. 1.8.0 is already Kotlin 2.1. Dependabot ignores serialization >= 1.8.0. |
| 19 | KSP 2.3.15 | Closed. KSP must match Kotlin 2.0.21. Dependabot ignores KSP >= 2.0.22. |
| 20 | Hilt 2.58 | Closed. Same failure as row 8: kotlin-stdlib 2.2.20, compiler 2.0.21. |
| 21 | OkHttp 4.12.1 | Merged. Patch on the 4.12 line. android-jvm and android-assemble passed. OkHttp 5 stays ignored. |
| 22 | LangGraph | Not installed. Phase 04 did not add the dependency. The orchestrator is in-process. |
| 23 | Agent approvals | Not authenticated. `approver_authenticated` is false. Do not treat the name as an identity. |
| 24 | Agent and Memory assemble | Failed on `5bf797c`, run 48116350607, because `:app` could not see `OkHttpClient`. Fixed by building the client inside `create()`. `android-assemble` then passed on `f9e5ad0`, run 48117730565. That is a debug APK, not a device test. |
| 25 | Memory authentication | `owner_id` is a partition, not a verified user. Any caller who can reach the API can choose an id. |
| 26 | Qdrant and embeddings | Not installed and not generated. Cosine runs only on vectors the caller stores. |
| 27 | Alembic 0002 | Authored. Not applied to a Postgres server in this phase. |
| 28 | Web search | No Brave key is configured and no live search call is recorded. |
| 29 | Browser automation | Playwright is not installed. Click, type, submit, and `browser.navigate` do not run. |

## Phase 10 workflow engine

1. No authentication. Approval decisions, step resolution and signals are accepted only from loopback or `THANOS_WORKFLOW_TRUSTED_NETWORKS`. The name is recorded as `unauthenticated:<name>@<ip>`. Run controls (pause, resume, cancel) and execute are not restricted. Do not expose `/api/v1/workflow-*` beyond a trusted network until Module 13 exists.
2. Python threads cannot be killed. A task that overruns its timeout is failed and its slot is accounted as orphaned until the thread returns. A hung adapter keeps one thread alive.
3. The worker builds its own in-memory agent and web stores. An `agents.run` started by a worker is not visible in the API process's `/api/v1/agents/runs`.
4. Cancelling a workflow run does not cancel a Phase 08 discovery cycle or a Phase 09 research job that a step has already submitted. That job continues in its own engine.
5. `intelligence.*` tasks use a dispatcher inside the worker process. Two processes that point at the same research store both dispatch.
6. After execute, resume, cancel, decide, resolve or a signal, the API relays the outbox to Redis on a best-effort basis. If that fails, a worker relays it on its next tick (about 2 s). If no worker runs, nothing happens. Runs stay `queued`, which the system endpoint shows.
7. A paused run is not settled. If a step that was already running fails while the run is paused, the run fails only after it is resumed. The deadline still applies, and reconcile times out a paused run whose deadline has passed.
8. Compose with the new `worker` service was NOT RUN: no Docker daemon in the authoring environment. Real Redis 7 and PostgreSQL 16 were run as local processes instead.
9. Without Redis AOF, a Redis restart loses stream entries. Compose enables AOF; reconcile republishes stale queued work after 60 s in any case.

## Phase 07 engineering engine

- No live model provider was called. Patch, repair, and review steps were exercised with a scripted `ModelCaller`. A real model may return operations that do not apply; the run then fails with the engine's error code.
- Only Python is indexed. Kotlin, TypeScript, Go, and other files are counted under `not_indexed_files`. tree-sitter is not installed.
- Engineering approvals and routes are not authenticated. `approver` is a free-text label. Keep the API on localhost.
- The sandbox image was built locally with `docker commit` (pinned pytest and ruff) because `docker build` could not reach PyPI through the session proxy. `infrastructure/docker/sandbox-python.Dockerfile` itself was not built here.
- The backend container in Compose has no Docker CLI or socket, so the sandbox there reports `docker_not_found` and tests are `not_run`. This is intended.
- No seccomp or AppArmor profile beyond Docker defaults, no gVisor, no disk quota on the workspace.
- Builds that need network inside the sandbox (Gradle, npm install, Go modules) fail unless dependencies are vendored.
- In-flight runs do not survive a restart: they are marked `failed` with `interrupted by a restart`, and pending approvals for them expire. The workspace files remain.
- Repository-local `.git/config` of a registered source is trusted as the operator's own. Hooks, fsmonitor, ssh, external diff, and textconv are disabled; clean/smudge filters defined there would still run on `git status` and `git apply` in the source.
- Coverage is never measured (`coverage: not_measured`).
- Local Gradle needed retries for Maven Central rate limits (HTTP 429 from the session proxy) and one jar served from `~/.m2` through an init script outside the repository. CI on this commit has not run.

## Phase 09 chart intelligence

- **Data and results**
  - XAUUSD and FX were not researched. Dukascopy returned HTTP 429 and dropped the tunnel (`ws_closed_mid_exchange`) from this environment.
  - The one real-data run uses crypto spot trade prices from a single public source: Binance `data-api.binance.vision`, 1h, BTCUSDT and ETHUSDT, 2024-12-01 to 2025-12-01. Neither the data nor the store is committed.
  - Session, daily-open and gap measures follow FX conventions (17:00 New York roll). For a 24/7 crypto market they are descriptive dimensions only.
- **Statistics**
  - The adversarial challenge covers event families from the chart detectors. Discovered patterns are not challenged automatically, so none reached `robust_under_adversarial_testing` on real data.
  - The validated real-data patterns are precursors of absolute moves (volatility clustering). They are not directional.
  - Volatility CUSUM keeps a non-zero false-alarm rate on stationary series. Its alarms are change candidates.
  - The breakout environment label still marks roughly 3–13% of random-walk bars as non-neutral: its windows overlap, so a 5% test fires on runs of bars.
- **Runtime**
  - Pause, resume and cancel act at stage boundaries. A running stage cannot be interrupted.
  - The RSS limit reads the process peak, which also counts other jobs in the same process.
  - Routes are not authenticated. Pattern review takes a free-text approver. Keep the API on localhost.
- **Verification gaps**
  - `0004_intelligence` has run upgrade, downgrade and model parity on SQLite only. Postgres: NOT RUN.
  - Android: `:core:network:test`, `:domain:test` and `:app:assembleDebug` passed locally. No device test. CI had not run on the Phase 09 commits when this was written.

## Phase 14 security and governance

1. **Per-process limits.** Rate limits and provider circuit breakers live in process memory. With several API replicas, each replica limits on its own. Put a shared limiter at the reverse proxy before scaling out.
2. **No request timeout for synchronous handlers.** A slow handler holds a worker thread until it finishes. Long work belongs in workflows.
3. **Audit tail.** The hash chain detects edits, gaps, duplicates and reordering inside the chain. It does not detect:
   - a truncated tail;
   - a database owner who drops the append-only triggers and rewrites every record and hash consistently.

   An external anchor for the chain head is not built. Off-host backups are the mitigation.
4. **Notifier.** Incidents are written to the log only (`LogNotifier`). There is no pager, email or chat delivery.
5. **Disaster recovery.**
   - Restore tests load backups into a temporary SQLite database.
   - A real restore into PostgreSQL is a manual procedure (`docs/PHASE14_BACKUP_RECOVERY.md`); no tool automates it, and it was never drilled.
   - Backups exclude sessions, so every user signs in again after a restore.
6. **Keys.** Removing a key from `THANOS_SECRET_KEYS` makes every backup encrypted under it unreadable. Keep retired keys offline for as long as their backups are retained.
7. **Android:**
   - `:app:assembleRelease` was NOT RUN to completion offline, because `androidx.core:core:1.13.1` is missing from the cache. The merged release manifest was inspected instead. Since CP-031 `:app:assembleRemoteRelease` completes (unsigned; no keystore in the repository).
   - The Security Center was never exercised on a device or emulator.
   - The Keystore was not tested on hardware.
8. **Compose and images.** `docker compose ... config` rendered here (exit 0), but no image was built and no stack was started, because there is no Docker daemon. CI builds the image.
9. **bandit baseline.** Five pre-existing findings in the Phase 07 sandbox are recorded in `.bandit-baseline.json`:
   - B103 chmod 0o777/0o666 on the sandbox share, at `ai/engineering/sandbox.py:68,74,77`;
   - B108 at `sandbox.py:113` and `gitops.py:42`.

   They were reviewed as intended, not fixed. Changing the sandbox share permissions needs a Docker run to verify, which was not possible here.
10. **MT5.** Signature v2 is implemented in the EA but was never compiled or run in MetaTrader. No real terminal has connected.
11. **Skipped test.** `tests/test_phase07.py:483` (the Docker sandbox) skips without a Docker daemon.
12. **Approver names.**
    - With authentication on, approvals and resolutions are recorded under the signed-in identity.
    - With `THANOS_AUTH_MODE=disabled`, they are recorded as `unauthenticated:<name>`. The workflow API also appends `@<address>`.
    - Records written before Phase 14 keep their old free-text names.
13. **Earlier "Authentication: none" items.** They are superseded when `THANOS_AUTH_MODE=enforced`, which is the default. They still describe `disabled` mode.
14. **CI.** Not yet run on the Phase 14 commits at the time of writing.

## Phase 13 trading and MT5

1. **Truncated prompt:** the Prompt 13 text ends in §13 at "Keep external network access disabled unless a future se". Nothing after that point was built. Ask for the rest before extending the module.
2. **MQL5 not compiled:** `ThanosBridge.mq5` was written against the documented MQL5 API but never compiled (NOT RUN: no MetaEditor or terminal here). No real MT5 terminal has connected; the bridge was tested only with a Python test terminal that speaks the protocol.
3. **WebRequest:** the terminal must allow the backend URL under Tools → Options → Expert Advisors. MT5 WebRequest accepts only ports 80 and 443, so the backend needs a reverse proxy on one of them (`docs/MT5_BRIDGE_PROTOCOL.md`).
4. **Time basis:** the EA converts server time with the current server UTC offset. Bars from before a DST change can be off by one hour. Such data is marked `utc_from_current_server_offset`, not exact UTC.
5. **Candle limits:**
   - The simulator does not know the intra-bar path: the stop is assumed first when both levels are touched, which is conservative but not exact.
   - Without depth, fills are whole.
   - OHLC volume is tick volume.
6. **Authentication:** none. Writes, pairing, the kill switch and risk profiles accept only loopback or trusted networks (Module 13). The bridge also needs its HMAC secret.
7. **Synchronous evaluation:** `POST /strategies/{version}/evaluate` runs the ladder inside the request: about 0.1–1 s on 13k H1 bars, longer with a tuning grid. Paper accounts run in the worker.
8. **Paper review:** `paper_validated` needs forward bars received after the package was registered, which only an MT5 feed provides. No real forward paper run exists yet.
9. **Real data:** only BTCUSDT and ETHUSDT H1 with four pre-declared rules, all rejected at purged CV. The symbol specs and costs for them were operator-declared estimates, not broker data.
10. **Not run:**
    - Compose (no Docker daemon);
    - a device test;
    - `0008_trading` on a deployment (local PostgreSQL 16 only);
    - CI had not run on this commit at the time of writing.

## Phase 12 AMQI X

1. **Truncated prompt:** the Prompt 12 text ends at "15.1 Negative Knowledge Engine". Nothing after that heading was built. Negative knowledge reuses the Phase 08 table (`record_negative`, `known_failure`). Ask for the rest before extending it.
2. **Authentication:** none. Program controls and synthetic saves accept only loopback or trusted networks (Module 13).
3. **Narration:** tested only for refusal, route mismatch and the verifier. No live provider or local model was called here.
4. **Adversarial coverage:** the challenge measures a signed edge. Direction-free (magnitude) findings are not challenged, so they cannot reach `robust_under_adversarial_testing`. They can still reach `walk_forward_validated` on statistics alone. Read such a grade as statistical, not adversarial.
5. **Holdout:** `walk_forward_validated` now needs the untouched holdout to confirm, and after 25 configurations a new one is refused without reading it. With a 15% holdout the confirmation has low power, so real edges can stay at `out_of_sample_validated`. Once the budget is spent, a dataset needs a newer version before anything else on it can reach `walk_forward_validated`.
6. **Methods:**
   - "Causal" stops at a causal hypothesis that survives the ladder; observational bars cannot prove a cause.
   - k-means regimes, not an HMM.
   - Survivorship is `not_applicable` because no delisted instruments are held.
   - The source-change test needs the same instrument from two providers, which no dataset here has.
7. **Inputs:** OHLCV bars only. There is no sentiment, news, calendar, order flow, bid/ask or tick data. A market-event anomaly has an unknown cause.
8. **Real-data fixes after looking at data:** the inactive-bar rule, ATR floor and hour-of-day baseline were added after the first real run showed artefacts. The null calibration still passes with them, but they are post-hoc choices. The EURUSD window is 9 trading days, too short to support any intraday claim.
9. **Scale:**
   - Matrix profiles cover the most recent 8000 training windows of a long series.
   - Each worker call runs at least one whole study, so a single study must fit in the 120 s step timeout. The largest measured was 28 s (calibration).
10. **Validation gates and reproducibility:**
    - Purged CV refits only hypothesis-lab threshold rules. Motif, grammar, genome and symbolic rules are fixed, and only their direction is re-chosen per fold.
    - The CV and walk-forward thresholds (60% positive folds; 0.75 same-sign windows with Fisher p < 0.05) are choices, checked only against the calibration scenarios and the positive control.
    - `reproduce` checks the git commit, not the working tree. A run from uncommitted code can match a later different edit of the same commit.
    - A reproduction runs one study inside the HTTP request, up to about 30 s. The snapshot is limited to 500,000 rows.
    - Experiments from before this change (the first `b2b76c9` runs) were not registered.
11. **Not run:**
    - Compose (no Docker daemon);
    - a device test;
    - `0007_amqi` on a deployment (local PostgreSQL 16 only);
    - CI had not run on this commit at the time of writing.

## Phase 11 quantitative research lab

1. **Authentication:** none. Acquisition and run controls accept only loopback or `THANOS_WORKFLOW_TRUSTED_NETWORKS`, which is not authentication (Module 13).
2. **Data types:**
   - No dataset is eligible for `tick_execution_research`: datasets hold bars, not quotes.
   - Dukascopy candles are BID only and Binance has no spread. Since M19, `dukascopy_ticks` datasets carry a measured spread per bar and are spread-eligible; otherwise an MT5 export with spreads is needed.
3. **MT5 import:** tested only with fixture CSV files. No real MT5 export was imported.
4. **Workflow interaction:**
   - Phase 10 re-polls a pending step only in reconcile (15 s by default), so long acquisitions and runs advance about one batch per batch time plus up to 15 s.
   - Cancelling the workflow execution does not cancel the acquisition or run record. Use `/api/v1/quant/.../cancel`.
5. **Metadata:** instrument tick sizes come from the registry and may not match a broker's contract (XAUUSD differs between venues). Contract size is unknown for crypto and reported as `Q.contract_size_unknown`.
6. **Statistics:** the trade p-value is two-sided, so a reliable loss has a small p-value. The deflated Sharpe requirement keeps such a result `exploratory`, but read the sign.
7. **Overlap:** the Phase 09 `POST /api/v1/intelligence/acquire` path still exists and overlaps the quant acquisition for Dukascopy. It is kept to avoid breaking Phase 09. New work should use `/api/v1/quant/acquisitions`.
8. **Not run:**
   - `0006_quant` ran upgrade and downgrade on a local PostgreSQL 16 in tests, not on a deployment;
   - Compose was not run (no Docker daemon);
   - no device test;
   - CI had not run on this commit at the time of writing.

## Phase 08 discovery engine

- **Data and results**
  - No real-market discovery run exists. Dukascopy returned HTTP 429 to both probes in this session. All recorded results use synthetic series labelled `synthetic`.
- **Statistics and models**
  - Effective trials for the deflated Sharpe use the mean pairwise correlation of train returns. This is a heuristic, not an exact count.
  - Regime states are k-means with a transition matrix, not a fitted HMM. The RL generator is a tabular research policy.
  - Static portfolio allocations are fitted in-sample and say so. Survivorship is checked only through dataset metadata.
- **Runtime**
  - A step timeout stops waiting, but the worker thread cannot be killed. Cancellation takes effect at the next step or loop boundary.
  - Routes are not authenticated. The approver on promotion is free text. Keep the API on localhost.
- **Verification gaps**
  - `0003_research` has run upgrade and downgrade on SQLite only.
  - Locally, `gradle testDebugUnitTest` could not resolve some AARs offline. `:domain:test :data:test :core:network:test` and `:app:assembleDebug` passed. CI on the Phase 08 commit `60c137b` passed all checks (run 48172773344); it was squash-merged as `5812ef5`.

## Review after Phase 06

- `web.fetch` ignores `HTTPS_PROXY` so the address check cannot be bypassed by a proxy's DNS. A deployment that can only reach the web through a proxy cannot fetch pages until a proxy-aware design exists.
- Research and agent JSON files are written atomically, but two API workers sharing one file still overwrite each other. Use one worker per state file.
- Keyword search returns a chunked memory's parent and its chunks as separate hits.
- Docker build and Android Gradle were not run locally for the review fixes. CI decides.

## AI providers

No live credential test is recorded. `GET /api/v1/ai/providers` sets `live_tested` to false. An empty model list returns HTTP 409 on chat instead of a fabricated answer.

## Dukascopy

The archive rate-limits. A 429 is returned to the client as `market_data_unavailable`. The reader does not fill the gap with generated OHLC. One successful read of XAUUSD 2024-01-03 is recorded in `research/market_data/DUKASCOPY_CONTRACT.md`.

## THANOS Infinity

- The directive's §12 was received only up to "LEVEL 2 — INITIAL EXPERIMENT". Evidence levels above 2 are not defined, and no record claims one.
- Infinity cycles were run on SQLite knowledge stores. Since M9, a test writes verification records and the holdout register into real PostgreSQL 16; a full Infinity cycle on PostgreSQL is still NOT RUN.
- M9 verdicts on real BTCUSDT and ETHUSDT H1 data: every `robust_under_stress` finding is a magnitude effect (volatility clustering, range mean reversion) with no direction. The negative `logret` direction is flagged as possible bid–ask bounce and stays `supported_not_robust`.
- M9 calibration met its targets at 6,000 and 10,000 rows per series, but failed at 3,000 (power 0.7 on positively autocorrelated noise; 4 of 80 directional false alarms). With 10 seeds per scenario, the error rates have wide intervals.
- M10 on real BTCUSDT and ETHUSDT H1: no cross-asset relation passed the beyond-own gate in either direction. Volatility clustering inside the high-volatility regime passed the holdout and the regime-specific gate on both, but stays `supported_not_robust` because about 1,000 effective rows in the regime are fewer than the 1,200–1,400 required.
- M10 calibration met its targets at 6,000 rows (`regime_planted` at the 0.8 floor), but at 3,000 rows `regime_planted` and `anomaly_planted` reached power 0.7. The HMM and isolation-forest features purge about 2,500 rows in purged CV, so short series rarely pass it.
- The candidate-specific controls use a Bonferroni level of α/3. In tests, one false alarm in 10 seeds is tolerated on a true planted finding.
- Holdout integrity holds only if every reader goes through the holdout registry. The registry cannot stop code that loads the dataset directly.
- Real-data findings are volatility clustering, a known effect. Next-return equations were all rejected. Nothing is tradable. No discovery cycle assigns `robust_under_stress`; only an M9 verification does. Nothing assigns `economically_relevant`.
- Novelty is relative to this knowledge store only, not to the literature.
- Meta-research allocation is a recommendation; it does not change running cycles. Protected parameters (alpha, nulls, splits) cannot be tuned.
- Agents (§11) were built in M12. The compute universe (§8, M13) is built only from its one-line definition, because the section text was not received. Its jobs are contained by rlimits and a stripped environment, not by a kernel sandbox (no network namespace, cgroup or seccomp). It has no GPU support. CPU is reported by the child, so a killed job's CPU is unknown, and charges are the upper bound. The ledger covers the last 500 cycle executions. Pools are per worker process. Verification still runs serially. See `docs/INFINITY_COMPUTE.md` and `docs/INFINITY_KNOWN_LIMITATIONS.md`.
- M13 Android changes ran on the JVM and Robolectric only; nothing ran on a device (NOT RUN: no emulator).
- M14 model templates (§9) are built from the one-line definition only, because the section text was not received.
  - Kyle lambda and Glosten–Milgrom cannot run on stored bars (no signed flow or spreads).
  - Only OU volatility and P feedback reach M9; PI feedback and the non-linear templates are `model_test` records that M9 refuses.
  - Real-data passes are known stylised facts.
  - EURUSD M1 P feedback is probably bid-ask bounce.
  - M9 was not run on the real-data template findings.
  - The M14 Android changes ran on the JVM and Robolectric only (NOT RUN on a device).
  See `docs/INFINITY_TEMPLATES.md`.
- M15 strategy invention (§10) is built from the one-line definition only, because the section text was not received.
  - No strategy has been invented from real data. Every real `next_ret` equation failed the M9 gate, so invention, the adversarial suite and a Phase 13 evaluation on real data are NOT RUN.
  - The Phase 08 splits are not independent of the data the finding came from.
  - Costs are an assumed 5 bp per side.
  - Signals cannot use M10 derived or cross-asset features.
  - The package is returned, not registered (by design).
  - The M15 Android changes ran on the JVM and Robolectric only (NOT RUN on a device).
  See `docs/INFINITY_STRATEGY_DNA.md`.
- M16 self-improvement (§6) is built from the one-line definition only, because the section text was not received. It produces proposals; nothing changes the source tree.
  - The real Docker regression gate is NOT RUN: the daemon is unreachable here, so every gate ended `blocked`. The gate logic is verified with a scripted runner that executes nothing.
  - The research sandbox image (`infrastructure/docker/sandbox-research.Dockerfile`) is not built.
  - No proposal has passed a real gate, been approved or been applied.
  - A passed gate is evidence from the Infinity tests and a fixed benchmark, not proof.
  - No agent drafts proposals; agent principals are refused.
  - The M16 Android changes ran on the JVM and Robolectric only (NOT RUN on a device).
  See `docs/INFINITY_SELF_IMPROVEMENT.md`.
- M18 THANOS on the phone alone (beyond the original master plan, at the user's request) is built, and has run only in tests here.
  - NOT RUN on a phone: there is no phone here and no KVM.
  - Run on an x86_64 emulator with software CPU emulation (CP-031): the backend started inside the app, `/health` answered, and the setup screen created the owner. Sign-in in the app, an Infinity cycle, the Live screen and the Keystore-sealed provider keys: NOT RUN on Android (the emulator was stopped from outside the session first).
  - The released APK is arm64-v8a only; an x86_64 build for emulators is optional (`-Pthanos.abis`).
  - Chaquopy's numpy 1.26.2 and cryptography 42.0.8 replace numpy 2 and cryptography 43+ on the phone. The backend suite passed with them except the M13 test that expects a 128 MB child process to fail, which does not apply: the phone has no child processes.
  - No process isolation, Docker sandbox or M16 gate on the phone; each says so.
  - The CI artifact is debug-signed.
  See `docs/INFINITY_PHONE.md`.
- M17 live observatory (beyond the original master plan, at the user's request) is read-only and has run in tests only.
  - The Android Live section ran on the JVM and Robolectric only (NOT RUN on a device or emulator).
  - The stream has not run against a real worker under load, with many clients or with several API replicas; its limits are per process.
  - Each stream polls the database once a second; items appear about two seconds late on purpose.
  - Record payloads, model token streams, market data and orders are not in the feed.
  See `docs/INFINITY_OBSERVATORY.md`.

## Master Plan v1 WP1–WP10 (CP-055)

1. **Android compile and Android tests NOT RUN here.** The container has no Android SDK, Gradle or JDK. The Command UI, motion, CommandApi/ViewModels, FileProvider share PNG and the new screen wiring were written but not compiled or run; PR #55 WP0 token refresh/SecureHttp retry and Settings screen are unchanged. CI must run the WP10 Gradle line (`:domain:test :core:network:test :data:test :feature:infinity:testDebugUnitTest :feature:command:testDebugUnitTest :feature:embedded:testDebugUnitTest :app:testRemoteDebugUnitTest :app:assembleRemoteDebug :app:compileEmbeddedDebugKotlin -x :embedded:installDebugPythonRequirements`).
2. **Real phone, Docker sandbox, PostgreSQL and Redis NOT RUN here.** Backend tests were executed on SQLite only with the mock transport; the Docker sandbox test stays skipped and PostgreSQL/Redis-specific tests were not run on this machine.
3. **Android API assumptions are unverified by a build:** the report endpoint returns the report body at top level (with `test_id`/`report_id`), the improve summary returns the summary object, and the bridge `local_session` returns `{ok, token, ...}`. If a field name differs when compiled, fix the Android DTO, not the gate.
4. **Programmes now require a research focus.** Deliberate change from M27 rule 5: `POST /infinity/programs` without any focus answers 409 `no_research_focus` with `details.cta = set_focus`; `POST /quant/tests` and `POST /infinity/focus-run` do the same.
5. **Idea Lab candidates still need a Phase 08 rule.** `strategy_ref.idea_candidate_id` is refused with 409 `formalize_first` until the candidate is formalized to a hypothesis that carries a Phase 08 rule spec; the test bench never invents a strategy.
6. **No live or paper promotion.** Every report verdict is read from the Phase 13 ladder only; without a ladder record it is `HISTORICAL ONLY` and the report is always `NOT LIVE`. No order path was added; `THANOS_LIVE_TRADING_ENABLED=true` still aborts startup.
7. **Android UI was not viewed.** Layout, contrast and motion tests exist in source but did not run; check them on a device or CI.
8. **WP5–WP8 reuse the existing engines.** The test bench calls the Phase 08 `run_backtest` and existing acquisition/dataset/quality/risk/Phase 13/Infinity modules; no second backtester, ranker or knowledge store was added.

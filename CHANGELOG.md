# Changelog

## Unreleased — Visual Universe: one theme, AI core, adaptive shell, command access (CP-057)

Date: 2026-12-16. App and backend `APP_VERSION` stay 0.33.0. No migration, no backend change, no new dependency. Android only; live trading stays hard-disabled.

- **One theme:** `ThanosTheme` delegates to `InfinityTheme`. Dark Command Desk palette, typography, shapes and motion tokens apply everywhere; `teal` added; `LocalContentColor` defaults to the light text colour. The old brass/light theme is removed.
- **Shared primitives:** `AiCoreState` (14 states), `deriveAiCoreState` / `deriveAiCoreStateForRuns` (real backend/job/workflow state only; history returns Idle), `ThanosCore` (animation only when active, lifecycle STARTED and reduced motion off; one-shot Completed; determinate rings need real progress), `AiCoreBadge`, 25 `ThanosGlyph` Canvas line icons, `ScreenHeader`, `ActionTile`.
- **Adaptive shell:** top bar (THANOS mark, title, command access, alerts, More), status row (AI core badge, connection, freshness), `NavigationRail` at 600 dp and wider or bottom bar below, alerts dialog and onboarding root. All existing routes and testTags kept.
- **Command access:** global sheet opens 17 real screens by name; free text calls the existing `POST /api/v1/ai/chat` and shows busy, cancel, backend error with input kept, and a read-only answer with provider/model. No trading, settings change or shell action.
- **Screens:** Command Center hero with real-state AI core and Shortcuts; restyled More, Lab, Improve, Pending destinations, Dashboard, Agent Center, Memory Center, Research Center, Workflows, Engineering Center; Infinity shell header and rail use line icons and the AI core badge.
- **Tests:** `VisualUniverseTokensTest` (4), `VisualUniverseUiTest` (8), `VisualUniverseScreenshotTest` (5), `ShellStatusTest` (4), `AiChatApiTest` (3), `CommandContrastTest` extended with teal. Local run (JDK 17, Gradle 8.11.1, SDK 35): 325 tests passed; `:app:assembleRemoteDebug` built (13,939,775 bytes). Screenshots in `docs/visual/`.
- **Docs:** `docs/VISUAL_UNIVERSE_AUDIT.md` (30-screen audit, gaps, evidence), CP-057.
- **Not done:** Market Intelligence, Quant Lab, Trading Center and Security Center screen bodies keep raw styling; no Android screens for AI Reasoning Center, Knowledge documents, Risk Center, Walk-forward Lab, Experiment Archive, System Diagnostics, watchlist, instrument detail or full OHLCV chart; no light theme; no splash. **NOT RUN:** real phone/emulator, instrumented tests, `assembleEmbeddedDebug`, TalkBack/font-scale, expanded layout view, backend suite, Docker, PostgreSQL, Redis, MT5, live providers, CI.

## Unreleased — Market science knowledge, point-in-time fundamentals, reasoning engine (CP-056)

Date: 2026-12-16. App and backend `APP_VERSION` stay 0.33.0. No migration, no new dependency.

- **Market science catalogue:** `research/knowledge/catalog.py` — versioned nine-domain catalogue (112 entries) with data requirements, OHLCV-inferability, epistemic status, limitations, failure conditions, implementation links and indicator correlation groups.
- **Versioned knowledge base:** `research/knowledge/documents.py` — append-only hash-chained JSONL documents (source, publication/availability, evidence quality and basis, kinds separating fact/assumption/hypothesis, supersedes, review-after, claims, relationships), point-in-time reads, search, contradictions and outdated detection. Enabled by `THANOS_KNOWLEDGE_PATH`; document routes answer 503 without it.
- **Point-in-time fundamentals:** `research/knowledge/fundamentals.py` — validation and `available_at <= decision_time` gate; no feed, no fill.
- **Reasoning engine:** `research/knowledge/reasoning.py` — 11 required sections, observation-derived questions, excluded look-ahead evidence, explicit causal limits, calibrated probability only from supplied sourced likelihood ratios, `validation_ref` requirement, research-state decisions only (`trading_instruction` false, live execution refused).
- **Indicators:** `research/discovery/features.py` — causal MACD, Bollinger Bands, ROC, OBV and UTC-day VWAP; new `FEATURES` keys `macd_hist`, `bb_width`, `bb_pctb`, `vwap_dev`, `obv_z20`, `roc10`.
- **Backtest metrics:** `research/discovery/backtest.py`, `research/quant/report.py` — `annualized_return`, `calmar`, `max_consecutive_wins`, per-trade and total `slippage_cost`; `gross_pnl` includes slippage; existing keys unchanged.
- **API:** `GET /api/v1/knowledge/catalog`, `/catalog/{entry_id}`, `/documents`, `/documents/{doc_id}`, `/documents/{doc_id}/history`, `/contradictions`, `/outdated`; `POST /knowledge/documents`, `/knowledge/fundamentals/available`, `/reasoning/analyze`; route-policy entries and regenerated security matrix (436 entries).
- **Tests:** `backend/tests/test_knowledge_system.py` (15 tests); route-count tests in `test_infinity_m20.py` and `test_infinity_m27.py` updated for the 10 new policy entries.
- **Docs:** `docs/MARKET_SCIENCE_KNOWLEDGE.md`, `docs/MASTER_INTELLIGENCE_GAP_REPORT.md`, CP-056.
- **NOT RUN:** Android Gradle/JVM/Robolectric tests and UI viewing, real phone, Docker, PostgreSQL, Redis, MT5, live providers, CI.

## Unreleased — Master Plan v1.0 WP1–WP10: test bench, graph, improve, phone polish (CP-046 … CP-055)

App 0.33.0 (versionCode 7); backend `APP_VERSION` 0.33.0. Migration `0013_test_reports` adds `quant_test` and `quant_test_report`. Plan: `docs/MASTER_PLAN_V1_EXECUTION.md`.

Builds on WP0 in PR #55 (CP-045): the embedded local-owner session, token refresh and five-tab skeleton are unchanged; no WP0 code is duplicated here.

- **WP1 source ranker:** `research/quant/ranker.py`; `POST /quant/acquire-best` and `GET /quant/acquire-best/status`; extended engine resolve with a plan and single-source label.
- **WP2 test bench:** `research/quant/testbench.py`, store rows, migration `0013_test_reports`, workflow `quant.test` (`quant.test.run` task); `POST /quant/tests`, `GET /quant/tests`, `GET /quant/tests/{id}`, `/report`, `/trades`, `POST /quant/tests/{id}/reproduce`, `GET /quant/command/summary`. Partial acquisitions resume at most three times, then stop `data_partial` with no report.
- **WP3 report and metrics:** `research/quant/report.py` builds the immutable canonical report with `report_hash` and `deterministic_hash`, new metrics (gross/net PnL, commission, spread cost, average trade/win/loss, drawdown duration, time in market), cost labels (`spread: unavailable` when no spread), Phase 13 risk replay `limit_hits`, report-only bootstrap stress, chart series. Trade spread cost added to the Phase 08 backtester.
- **WP5 references:** `research/quant/strategy_ref.py` resolves a rule spec, a Strategy DNA survivor (`research.strategy(version)`) or a formalized Idea Lab candidate; unformalized candidates answer 409 `formalize_first`.
- **WP6 focus:** programmes require a focus (409 `no_research_focus`, CTA `set_focus`); `POST /infinity/focus-run` is one idempotent composite (acquire-best, feed, programme).
- **WP7 graph:** `test_report` knowledge kind; `GET /infinity/graph?filter=robust|rejected|user|system&limit=...` returns deterministic nodes, typed edges and contradictions.
- **WP8 improve loop:** `research/infinity/improve_loop.py` writes append-only `test_report` records, mirrors rejected reports into Phase 08 negative knowledge, and `GET /infinity/improve/summary` reports failures, negative knowledge, eligible parents, open M16 proposals and whether mutation is allowed (only from robust parents).
- **WP9/WP10 phone polish and docs:** Settings/export/import and status wiring in Android source, version equality check in `scripts/check_docs_consistency.py`, docs and security matrix updated. Android compile/JVM tests, real phone, Docker, PostgreSQL and Redis NOT RUN here.

## Unreleased — Master plan v1 WP0: embedded without login + five-tab skeleton (CP-045)

App 0.30.0 (versionCode 4). Backend `APP_VERSION` stays 0.14.0. No migration, no new dependency, no new route. Plan: `docs/MASTER_PLAN_V1_EXECUTION.md` (§4 WP0). Embedded flavour only; the remote flavour is unchanged.

- **No login on the phone:** the in-process backend bootstraps the sole owner with a random, unusable password (generated, hashed, never stored or shown) and mints a normal session through the Chaquopy bridge — `identity.bootstrap_local_owner`, `issue_local_session` (shares the private `_new_session` with `login`, whose behaviour is unchanged), `embedded.local_session`, and `Bridge.local_session` which returns JSON on every failure and never logs the token. The settings validator is **not** weakened (`auth_mode` stays `enforced`); there is no HTTP route that mints a session without credentials, so an unauthenticated call to loopback is still 401. The live-trading flag still aborts startup.
- **Automatic sign-in and 401 recovery:** `KeystoreTokenStore` stores the minted token; `TokenSource.refresh()` + `AuthInterceptor` re-mint once through the bridge on a 401 and retry (remote flavour returns null, unchanged). The embedded gate opens straight to THANOS once the session is minted — no "Open THANOS" press. An owner with two-factor sign-in, or more than one account (an imported older install), falls back to the in-app Security Center sign-in.
- **Five-tab THANOS Command skeleton:** the bottom bar is `Cmd | Data | Lab | Graph | Improve`, start destination the Command tab. Every pre-WP0 NavHost route stays registered and is reachable from a **More** sheet (nothing deleted). Provider keys and encrypted export/import move from the first-run gate into the app's own Settings route.
- **Tests:** backend `test_wp0_local_owner.py` (7: single-owner bootstrap, token resolves to the owner, loopback still 401, MFA and multi-owner refused as JSON, token never logged, live flag still aborts); `EmbeddedControllerTest`, `EmbeddedSetupScreenTest`, `DataPanelScreenTest` and `Fakes` updated to the no-login model; new `CommandTabsTest`.

## Unreleased — Pillar 1: THANOS survives Android, and the phone's data can leave it (CP-044)

App 0.29.0 (versionCode 3). Backend `APP_VERSION` stays 0.14.0. No migration, no new dependency, no route change. Plan: `docs/NEXT_LEVEL_PLAN.md`.

- **Resume after Android kills the app:** the first backend start in a new process calls `WorkflowEngine.release_dead_process_leases`: every running step leased by another (dead) worker is handed back at once through the existing lease-lost path (idempotent steps retry from their checkpoint; the others become `outcome_uncertain` and the run waits for review). The bridge reports `recovered`, and the setup screen says what resumed and what waits.
- **Sticky foreground service:** `EmbeddedService` returns `START_STICKY`; after a system restart with no intent it starts the backend itself. The notification has a **Stop** action.
- **Encrypted export and import** of the phone's private data directory (`backend/app/phone_data.py`, format `thanos.phone-data.v1`: scrypt + AES-256-GCM in position-bound 1 MiB chunks, tar with a SHA-256 manifest, SQLite backup API for consistent databases). Import verifies everything before swapping and keeps the replaced data in `thanos.before-import`. Wrong passphrase, damage, truncation, reordering, path traversal and symlinks are refused. Provider keys stay in the Android Keystore and are never exported. Setup screen panel **Your data** with system file pickers.
- **Measured resources:** bridge status carries memory (VmRSS), CPU seconds, threads, data size and free space; the Backend panel shows them, polled every 5 s while the setup screen is open. Unknown values are omitted, not zero.
- **Tests:** backend `test_pillar1_recovery.py` (4, including a real `SIGKILL` of a backend process mid-step) and `test_pillar1_phone_data.py` (15); Android `PhoneDataControllerTest` (10) and `DataPanelScreenTest` (4).

## Unreleased — Master audit and release hardening (CP-043)

- **Phone database upgrades:** `ai/core/schema_upgrade.py` (`create_and_upgrade`) adds new nullable columns to an existing SQLite database for all seven stores (security, discovery and chart intelligence, AMQI X, trading, quant, workflows, memory); a required column, type change or drop is refused naming the table and column. PostgreSQL is untouched (Alembic). `research.quant.store.add_missing_columns` keeps its name and `QuantStoreError`.
- **Schema parity test:** the Alembic head must equal every ORM model on tables, columns and nullability (`backend/tests/test_schema_integrity.py`, 10 tests).
- **Release guards:** `scripts/verify_apk.py` (ZIP CRC, required entries, signing block, embedded Python runtime; package, debuggable and cleartext through `aapt2`) runs in CI after both debug assembles and in `android-release`; `scripts/check_docs_consistency.py` (migration head claims, newest checkpoint, app version, execution journal, release documents) runs in `secret-scan`. 9 tests.
- **Documents:** `docs/MASTER_AUDIT_2026.md`, `docs/VERIFICATION_MATRIX.md`, `docs/RELEASE_READINESS.md`, `docs/NEXT_ACTIONS.md`, `docs/EXECUTION_JOURNAL.json`; `docs/DEVELOPMENT_STATUS.md` is now the single authoritative status; stale claims corrected in README, PROJECT_MEMORY and the module registry.
- **README quickstart** binds `127.0.0.1` instead of `0.0.0.0`.
- No migration, no new dependency, no route change. Verdict: PARTIALLY VERIFIED.

## Unreleased — THANOS M28: signed release APK 0.28.0 (CP-042)

- **Release build:** versionCode 2, versionName 0.28.0; a release build type, signed only from `THANOS_KEYSTORE_*` environment variables or an ignored `android/keystore.properties` (otherwise unsigned); R8 off. `.gitignore` covers `keystore.properties`.
- **CI:** `android-release`, manual dispatch only, fails naming any missing signing secret; builds and verifies the signed embedded APK and does not upload it (public repository).
- **Fix found by the emulator smoke test:** Quant Lab kept an "unauthenticated" message from the load made before sign-in, although every later request succeeded. A clean load now clears an earlier load's error (`nextWorkspaceMessage`, 3 tests).
- **Emulator smoke test** of the release build: backend up, owner created, sign-in, target picker and Set target, update in place with the same key keeps the data. See CHECKPOINTS CP-042.
- The APK is delivered to the owner only: no GitHub release and no tag.

## Unreleased — THANOS Infinity M27: research focus, Kraken and the cross-source check (CP-041)

At the user's request (2026-12-12): data for the pairs they care about from more than one free source, and a **target pair and timeframe chosen in the app**, so that research does not start on every instrument at once. `APP_VERSION` stays 0.14.0. Migration `0012_quant_focus`. No new dependency.

- **Research focus** (`research/quant/focus.py`, table `quant_focus`): up to 3 targets, each a registered instrument and a timeframe that some source serves.
  - Routes: `GET /quant/focus/options`, `GET /quant/focus`, `PUT /quant/focus` (`research:write`, audited, append-only history).
  - The autonomous scan and its schedules no longer take every stored instrument: with no focus they are refused (`no_research_focus`), and with one they research one dataset per target.
  - With a focus set, Infinity cycles, programmes, AMQI X programmes and multi-market comparisons outside it are refused (`outside_research_focus`). With no focus, explicit single requests behave as before.
  - `POST /quant/focus/{symbol}/acquire` starts data acquisition for a target (history, and optionally a followed feed). It never starts research.
- **Kraken** (`KrakenProvider`): a second keyless intraday source, trade prices, M1–D1, only the most recent 720 bars of each interval. Mapped for EURUSD, GBPUSD, USDCHF, AUDUSD and USDCAD. USDJPY is not mapped: Kraken's market was too thin (286 of 701 H1 bars had no trade). NZDUSD is not listed on Kraken.
- **New instruments:** USDCHF, AUDUSD and USDCAD, from Kraken (and MT5 exports). Dukascopy mappings for them, NZDUSD and the six index CFDs were **not added**: Dukascopy throttled the probe (503) and no symbol was added without a verified probe.
- **ECB reference rates** (`research/quant/reference.py`): daily fixings, keyless, used only as a check and never stored as bars.
- **Cross-source check** (`research/quant/crosscheck.py`, `POST /quant/crosscheck`): compares 1–4 stored datasets of one instrument from different sources, and each against the ECB fixings, with stated thresholds. It never blends or fills one source from another.
- **Android:** a Research target picker (pair, then only the timeframes its sources serve) above every Quant Lab section; per-target sources, Acquire target and Cross-check in Data; the target pre-fills the acquisition, feed and resolve forms.
- **Security matrix:** `scripts/generate_security_matrix.py` now writes `docs/PHASE14_API_SECURITY_MATRIX.md` from the route policy, and CI checks that it is current (414 policy entries).
- **Real run:** Dukascopy and Kraken EURUSD H1 agree (705 common bars, median 3.89 bp, return correlation 0.948); both are consistent with the ECB; Kraken USDJPY was rejected as too thin. See CHECKPOINTS CP-041.

## Unreleased — THANOS Infinity M26: market views and navigation on Android (CP-040)

The seventh milestone of the approved plan. Android only: no backend change, no migration, no new runtime dependency. `APP_VERSION` stays 0.14.0. The signed release APK has moved to M28 (CP-042), so that it carries M27.

- **Quant Lab Physics section:** pick a stored dataset version and compute its physics profile (`POST /infinity/physics/profile`). Each measurement is a gauge with its z against surrogates. An undefined value has no marker, and a measurement the backend marks unreliable is grey and says so.
- **Live feed market view:** for a feed's newest snapshot, the app draws the last 500 closes (`/intelligence/chart`, bars only). On request it adds the regime band and the physics gauges for that same snapshot. A result computed for another dataset is not shown there.
- **Navigation:**
  - route `quant/{section}` opens a Quant Lab section directly;
  - a "Market research" card on the home screen links to Data, Physics, Liquidity, Regimes, Replay and Programmes;
  - `infinity/programs` opens Infinity Research on its Programmes tab.
- **Tests:** `MarketViewTest` (6) on unedited captures; Robolectric `QuantLabScreensTest` (3) in `:feature:command`, which had no tests before; `ResearchLinkRouteTest` (1) in `:app`. CI runs the last two modules' unit tests.

## Unreleased — THANOS Infinity M25: autonomous research programmes (CP-039)

The sixth milestone of the approved plan for the 13-item request. `APP_VERSION` stays 0.14.0. No migration, no new dependency.

- **Research programmes** (`research/infinity/program.py`): a programme follows one live feed. Each round:
  1. researches the newest feed snapshot with a cycle charged to the owner's M13 quota;
  2. pre-registers the first *n* results, with the research end and the holdout start, before any later bar exists in the store;
  3. waits until enough later bars are recorded;
  4. registers a forward holdout over them through `HoldoutRegistry` (one read per candidate);
  5. verifies each candidate once (M9, or the M22 template verifier for template records) and closes the round.
  - A round is not started while another active holdout covers the feed's data, or when the quota refuses; nothing is written then.
  - Pause, resume and stop (final), `max_rounds`, one step at a time. The next round starts only after a person retires the holdout. The programme never promotes a strategy and never places an order.
  - Every step is an idempotent append-only record (`research_program`, `program_event`).
- **Workflow:** `infinity.program` (task `infinity.program.step`, permission `research_compute`), started by a `quant.feed.snapshot` subscription that the programme creates and pauses, resumes or disables with it; `infinity.program.round` events.
- **API:** `POST /infinity/programs` (201), `GET /infinity/programs`, `GET /infinity/programs/{id}` (with recent steps), `POST .../pause`, `.../resume`, `.../stop`, `.../step` (202). Writes need `research:write`; 409 policy entries.
- **Observatory:** lanes `data` (`quant.feed.*`, `quant.dataset.*`) and `programs` (`infinity.program.*` and the programme records).
- **Android:** a Programmes tab in Infinity Research (rounds, pre-registered candidates, verdicts with reasons, step, pause, resume, stop behind a confirmation, a new-programme form); the Live screen's Data and Programmes lanes.
- **Real data:** a BTCUSDT H1 programme in a fresh store through the API and the worker. Three candidates were pre-registered on the snapshot ending 2026-09-14 23:00 UTC; 2,119 later bars were fetched afterwards and verified: a bar-range equation `robust_under_stress` (holdout R² 0.23, volatility mean reversion, not direction), one information relation `rejected_directional`, one rejected. See CHECKPOINTS CP-039.
- **Not built:** the Live price stream, regime band and physics gauges planned for M25 (moved to M26).

## Unreleased — Keyless web search, changeable provider models and HTTP 429 handling (CP-038)

A user request between M24 and M25: "change brave browser, because I don't have an API key … make provider that can change models … fix http error rate limits". `APP_VERSION` stays 0.14.0. No migration, no new dependency.

- **Web search without a key** (`ai/web/search.py`):
  - three new providers, all needing no key: DuckDuckGo Lite (HTML results, redirect links unwrapped), Wikipedia (search API) and OpenAlex (scholarly works);
  - Brave is kept and tried first when its key is set;
  - a fallback router skips a provider that fails, is rate limited, or asks for a human check. It stays skipped for the wait it asked for (60 s by default, at most 15 min);
  - every answer names its provider and lists the providers it skipped;
  - when all providers are limited, the answer is 429 with the wait;
  - a human check is reported as `search_blocked`, never read as "no results", and is never worked around.
- **Search settings:** `THANOS_WEB_SEARCH_PROVIDERS`, `THANOS_WEB_SEARCH_PER_HOUR` (default 10) and `THANOS_WEB_SEARCH_WIKIPEDIA_LANG`; unknown provider names are refused at start.
  - The phone turns on all three keyless providers, at 60 searches an hour.
  - `GET /web/health` lists each provider with its cooldown.
  - A research run records which provider answered.
- **Changeable provider models:**
  - `GET /ai/models/selection` and `PUT /ai/models/selection/{provider}`. The PUT needs `agents:configure`, is a write, and is audited. Policy: 402 entries (+2).
  - The owner's chosen list replaces `THANOS_<PROVIDER>_MODELS`.
  - A key alone is now enough to discover a provider's models, and none of them routes until it is chosen.
  - Model ids are validated (at most 20 per provider) and written atomically to `THANOS_MODEL_SELECTION_PATH`. They are only ids, never a key.
  - Provider status shows whether a key is set (never the key), where the models come from, and the next step.
  - On the phone, keys were the only thing that reached the backend, so no model was ever registered there and every AI call failed with `provider_not_configured`. The phone now has a selection store.
  - The phone also sets the OpenAI base URL: before this, an OpenAI key entered on the phone was never used.
- **HTTP 429:**
  - Provider wait hints are read:
    - `Retry-After` (seconds or an HTTP date), `retry-after-ms`;
    - OpenAI's `x-ratelimit-reset-*`, Anthropic's `anthropic-ratelimit-*-reset`;
    - Gemini's `RetryInfo.retryDelay`, from the body (only that one field; the body is never copied into an error).
  - OpenAI's 429 `insufficient_quota` is now a billing error, not a rate limit to retry.
  - A provider that rate limited THANOS is not called again before its wait. Chat answers 429 `provider_rate_limited` with the wait, instead of 502.
  - Every THANOS 429 or 503 that knows the wait now sends `Retry-After`: the API limiter, search and chat.
- **Android:**
  - every API client retries a GET, HEAD or OPTIONS, or a call THANOS's own limiter refused (`rate_limited`), after `Retry-After`. It waits at most 10 s and retries at most twice; a longer wait is returned to the screen, not slept through;
  - the Providers screen can Discover with only a key, Use a discovered model, Add a typed id, and Remove one;
  - the Research Center shows the active search providers and their cooldowns;
  - the Brave key is marked optional.
- **The security matrix's "By area" table** is now generated from the policy too. It had still shown M11 counts for `/ai`, `/quant` and `/infinity`.
- **Live checks** from this cloud container: DuckDuckGo returned 5 real hits once and a human check another time; Wikipedia answered 429 (shared address); OpenAlex answered 200. Nothing was run on a phone, and no live provider 429 was seen.

## Unreleased — THANOS Infinity M24: tick replay, measured costs and strategy conditions (CP-037)

The fifth milestone of the approved plan for the thirteen-item request. `APP_VERSION` stays 0.14.0. No migration, no new dependency. Nothing here places an order: replays are paper simulations on stored quotes.

- **`research/trading/replay.py`** (`replay-1`):
  - the quotes come from the raw Dukascopy `.bi5` files already stored, through the acquisition ledger and the content-addressed store with a SHA-256 check (`AcquisitionService.raw`); nothing is downloaded;
  - a rebuild check turns them back into minute bars with the dataset's own function, and every bar must match;
  - a Phase 08 rule is replayed quote by quote: entries through `simulator.fill_quote` after a latency, stops at the crossing quote (gaps fill worse), targets as limits, time exits; no intrabar ordering assumption;
  - the same rule through the Phase 08 bar backtester, matched per trade;
  - paged, thinned frames for a player; a deterministic result hash; a JSON replay store;
  - measured costs: the quoted spread (overall and by UTC hour) and the latency drift at 0–1000 ms; a bar dataset's spread column otherwise.
- **`research/discovery/series.py`** and a Phase 08 `series` condition: flow imbalance, rolling permutation entropy and a rolling DFA exponent, each causal (truncation tests).
- **Strategy DNA 15.1:**
  - `cost_source: "measured"` charges each bar's observed spread and no commission (needs 95% spread coverage, so Dukascopy tick datasets only);
  - `context` adds a per-bar filter from a template record whose latest M22 verdict is `out_of_sample_supported` (Kyle → flow sign, entropy deficit → low entropy, anomalous diffusion → the DFA side);
  - every refusal is stored; the M9 gate is unchanged.
- **API** (400 policy entries, +5): `POST /quant/replays`, `GET /quant/replays`, `GET /quant/replays/{id}`, `GET /quant/replays/{id}/frames`, `POST /quant/costs`. All authenticated. Replays are cut at the first active holdout, and stored replays are withheld when a holdout later overlaps them.
- **Android Quant Lab:** a Replay section with a player (bid and ask lines, entry and exit marks, play, pause, speed, previous and next hour, scrubbing) and the measured costs. Tested on unedited bodies from the real run.
- **Real data** (2026-12-11, EURUSD M1, 5 days, 358,169 quotes):
  - the rebuild matched all 7,053 bars;
  - Corwin–Schultz got the level of the measured spread right (median ratio 0.98), Roll overstated it (1.35), and both were negatively correlated with it over four windows;
  - an illustrative rule (not pre-declared, not a finding) replayed in 0.41 s; 57 of 65 tick trades matched bar trades, with a median entry difference of 0 points;
  - spread median 2 points (p99 14); latency drift median 0.5–1.0 points.

  Strategy DNA with measured costs was not run on real data: no real record passes the M15 gate. See CHECKPOINTS CP-037.

## Unreleased — THANOS Infinity M23: liquidity, order flow and regimes (CP-036)

The fourth milestone of the approved plan for the thirteen-item request. `APP_VERSION` stays 0.14.0. No migration, no new dependency: everything is numpy. ruptures, changepy and Adams & MacKay's BOCPD were algorithm references only. Nothing here places an order.

- **`research/quant/microstructure.py`** (`microstructure-1`):
  - signed flow from the M20 taker-buy volume;
  - Kyle's λ with Newey–West errors, Amihud illiquidity, and the Roll and Corwin–Schultz spreads;
  - VPIN with real taker flow;
  - bulk-volume classification only without flow, labelled as an estimate.

  The two spread estimators are read against the measured Dukascopy spread when bars carry one. Whatever a bar type cannot support is refused with the reason.
- **Regimes** (`research/intelligence/regimes.py` 9.3):
  - PELT with exact pruning, checked against exhaustive optimal partitioning;
  - BOCPD, which is causal and records the bar each change was detected at;
  - a timeline of six lanes, each marked causal or retrospective.
- **Templates** (`infinity-templates-3`):
  - `game_theory.kyle_lambda` is testable on bars with taker flow.
  - New `statistics.drift_regimes` (PELT on volatility-scaled, AR(1)-prewhitened returns against block sign-flips), asked by the new `structural_break` question kind.
  - The M22 verifier gained holdout tests for both.
  - Calibration over 20 seeds: power 20/20 for each; false positives 1/20 with independent flow and 0/20 on GARCH and AR(1).
- **API** (395 policy entries, +2): `POST /quant/microstructure` and `POST /intelligence/regimes/timeline`. Both are authenticated compute routes, and both read only the research rows before a dataset's first active holdout.
- **Android Quant Lab:** Liquidity (flow, impact, spread and a VPIN chart) and Regimes (one coloured band per lane with change marks). Tested on unedited bodies from the real run.
- **Real data** (2026-12-11, fresh Binance BTC and ETH H1 with taker flow, pre-declared per round):
  - Kyle's λ is `out_of_sample_supported` on both forward holdouts (holdout R² 0.326 and 0.074 with the research coefficients, p 1e-6). This is the contemporaneous price impact: a positive control, not a forecast.
  - Drift regimes were rejected on both research splits.

  See CHECKPOINTS CP-036.

## Unreleased — THANOS Infinity M22: symbolic regression and law validation (CP-035)

The third milestone of the approved plan for the thirteen-item request. `APP_VERSION` stays 0.14.0. No migration, no new route, no new dependency. Nothing here places an order.

- **GP-2** (`research/infinity/mathlab.py`, `infinity-gp-2`). PySR and SymbolicRegression.jl were algorithm references only.
  - The complexity/loss Pareto front is kept in the record.
  - Selection uses PySR's score −Δlog(loss)/Δcomplexity on the validation split, among members within 1.5 times the lowest validation loss.
  - Levenberg–Marquardt refines constants on the training split only.
  - New operators `exp` (dimensionless arguments only), `square` and `abs`.
  - **Minimum gain.** A loss that falls by less than 1e-6 of itself does not add a front member and does not accept a refinement. The first real run showed why: a constant the intercept absorbs was moved from −0.502 to −1988.9 for a floating-point gain.
- **Template verifier** (`research/infinity/template_verify.py`, `infinity-template-verify-1`) for M14/M21 `model_test` records.
  - Stages: integrity, reproduction, placebo, and a forward-holdout stage read through `HoldoutRegistry`. Thresholds, sides and coefficients are fixed from the research result.
  - Verdicts: `out_of_sample_supported` (grade `out_of_sample_validated`), `rejected`, `inconclusive`. Never `robust_under_stress`, so the M15 gate stays closed to template records.
  - Linear templates, placebo results and results that are not interesting are refused.
- **API:** the existing verification routes accept `model_test` records, list both kinds with `method`, and reproduce either kind. 393 policy entries, unchanged.
- **Android:** template stages and verdicts, a Template test section, the GP-2 Pareto front with a chart, and Verify for template records the backend would take. Tested on unedited bodies from the real run.
- **Real data** (2026-12-11, pre-declared):
  - The four M21 physics records (multifractality and nonlinear dependence, BTC and ETH H1) are `out_of_sample_supported` on 16,776 forward-holdout rows (2025-01 to 2026-11). These are positive controls, not discoveries.
  - GP-2 on the BTC research rows again found `next_range = a + b·(rv20 + absret)` (test R² 0.234). Its `next_ret` equation was rejected.

  See CHECKPOINTS CP-035.

## Unreleased — THANOS Infinity M21: market physics (CP-034)

The second milestone of the approved plan for the thirteen-item request. `APP_VERSION` stays 0.14.0. No migration. No new dependency: the estimators are numpy only. Nothing here places an order.

- **`research/infinity/physics.py`** (`infinity-physics-1`):
  - surrogates: shuffle, phase randomisation and IAAFT;
  - DFA and MF-DFA, Rosenstein's largest Lyapunov exponent, and the Grassberger–Procaccia correlation dimension with a Theiler window and a saturation check;
  - permutation and sample entropy, the BDS statistic and time-reversal asymmetry.

  Each is checked on systems with known answers: the logistic map gives λ₁ = 0.6933 (ln 2 = 0.6931) and the Hénon map D2 = 1.25. nolds (MIT) and statsmodels' `bds` (BSD-3) were algorithm references only.
- **Four templates** (`infinity-templates-2`): `physics.multifractality`, `physics.nonlinear_dependence`, `physics.entropy_deficit` and `physics.low_dim_chaos`. Each is tested on both splits against its own surrogates, with an IAAFT placebo, in the existing M14 cycle path.
  - **Calibration** over ten seeds: power 0.8 to 1.0, no false positive on a linear Gaussian AR(1) or a random walk.
  - **Flat bars.** A series with more than 1% exactly-zero returns is refused, with the share and the longest run as the reason.
- **`POST /infinity/physics/profile`** (`research:read`, compute, heavy, audited): descriptive measurements on the research rows only, each against 9–39 surrogates. 393 policy entries.
- **Android:** the profile DTOs and API method, tested on unedited bodies from the real run. The Physics screen comes in M26.
- **Real data** (2026-12-11, research rows before the 2025-01-01 forward holdout):
  - BTC and ETH H1 show multifractality and BDS nonlinear dependence on both splits, each reproduced on the other instrument. These are known properties of returns, not discoveries.
  - Low-dimensional chaos and an ordinal entropy deficit were rejected.
  - Dukascopy EURUSD M1 was refused: flat weekend bars give 31.1% exactly-zero returns.

  See CHECKPOINTS CP-034.

## Unreleased — THANOS Infinity M20: universal data engine I and forward validation (CP-033)

The first milestone of the approved plan for the thirteen-item request (M20–M26). `APP_VERSION` stays 0.14.0. One migration (`0011_feed_extends`: two nullable columns). No new dependency. Nothing here places an order.

- **Extension feeds** (`research/quant/feeds.py`): `extends` continues a stored version exactly; `until` records history once and stops, with no schedule.
  - The base must match on provider, instrument, timeframe, price side and provider symbol (`extension_mismatch`).
  - Every snapshot must reproduce its parent's rows unchanged (`snapshot_prefix_broken`).
  - Dukascopy candles can be used with `until`; their day files are read after the day ends.
- **SQLite upgrade path:** `QuantStore` adds missing nullable columns at start-up, so phone databases from M19 keep working.
- **Signed order flow:** Binance taker-buy volume is kept as `Bars.buy_volume` (NaN when unobserved).
  - Earlier versions keep their content hash.
  - New quality rules `Q.buy_volume_out_of_range` and `Q.buy_volume_unobserved`; eligibility `order_flow_research`.
- **Catalogue and resolver** (`research/quant/engine.py`): `GET /quant/catalogue` and `GET /quant/resolve` read every source, stored version and feed together, and say which source serves a need and why.
- **Holdouts:**
  - `POST /infinity/holdouts/{id}/retire` (`research:write`, audited) ends a holdout with a recorded reason.
  - The verifier refuses to evaluate a holdout when an earlier active one exists, and stops test rows before later ones.
  - A version that only adds observed columns still counts as a prefix of the candidate's own version.
  - An integrity rejection now names its cause.
- **API and policy:** three routes, 392 policy entries.
- **Android:** Quant Lab Live has Extends and Until fields and shows the base a feed continues; Data shows the catalogue and a resolve form. Tests use unedited bodies from a real capture run.
- **Real data** (2026-12-11):
  - BTC and ETH H1 extended from 2025-01-01 to 2026-11-30: 16,776 new bars each, base rows identical.
  - The CP-021 holdouts were retired with a reason, and forward holdouts were registered from 2025-01-01.
  - All 16 CP-021 candidates were pre-declared and verified once against the new holdout. The 7 robust findings stayed `robust_under_stress`. See CHECKPOINTS CP-033.

## Unreleased — THANOS Infinity M19: live market data (CP-032)

Beyond the original master plan; done under the user's standing directive to close the remaining gaps without asking for routine approval. `APP_VERSION` stays 0.14.0. One migration (`0010_quant_feeds`, new tables only). No new dependency. Nothing here places an order.

- **`dukascopy_ticks` provider** (`research/market_data/dukascopy.py`, `research/quant/providers.py`): Dukascopy's hourly tick files built into M1 bars. Bars are bid; each bar keeps the measured spread of its minute's first quote (ask − bid), and volume is the quote count. Impossible records are dropped and counted. XAUUSD, XAGUSD, EURUSD, GBPUSD and USDJPY. Tick-derived datasets are eligible for `spread_sensitive_research`; `tick_execution_research` stays ineligible, with the reason stated.
- **Live feeds** (`research/quant/feeds.py`): a feed follows one instrument and timeframe from a followable provider (`binance`, `dukascopy_ticks`) and records closed bars only.
  - It is polled by a Phase 10 interval schedule (workflow `quant.follow`, task `market_data.follow`). Each range is fetched as an ordinary acquisition stepped without registration.
  - Leases, a cursor that moves only on a recorded segment, and resume after a crash.
  - A gap ledger: `no_data`, `invalid_file`, `unfetched` and `missing_bars`. Gaps are never filled.
  - Snapshots: immutable dataset versions that extend the previous snapshot, with provenance and a quality assessment.
  - Pause, resume, stop and snapshot requests.
- **Acquisition:** `step(..., register=False)`, `finalize(..., register=False)` and `segment()`, so a feed can record a range without registering a dataset per poll.
- **API:** seven `/api/v1/quant/feeds` routes. POST needs `data:acquire`, is audited and is rate-classed `heavy`; GET needs `research:read`. The route policy has 389 entries. `GET /quant/status` lists `followable_providers` and `max_feeds`.
- **Quality:** the volume meaning of `dukascopy_ticks` bars is declared (quote count, not traded size).
- **Android:** Quant Lab section **Live** (C2). It holds a follow form, the feeds with the controls their state allows, and a detail with segments, gaps by kind, snapshots and "Places no orders". Tests decode response bodies served from the real-data run, unedited.
- **Real data** (2026-12-11): a Binance BTCUSDT M1 feed recorded 365 bars in two polls and two snapshots, with no gaps. A Dukascopy EURUSD tick feed hit a real ConnectTimeout, answered `retry_later`, then resumed the same acquisition and recorded 360 bars with a measured median spread of 0.3 pips. See `docs/QUANT_LAB.md` §12.

## Unreleased — phone APK run on an emulator; fixes (CP-031)

- **First run of the embedded APK on Android** (an x86_64 emulator, API 30, software CPU emulation). The backend started inside the app; the setup screen showed it running; the owner was created through the screen.
- **`backend/app/main.py`:** the module-level `app` is built on first access (module `__getattr__`) instead of at import. The phone imports `app.main` for `create_app` and was building a second, complete backend from empty settings, doubling its start time. `uvicorn app.main:app` and the tests are unchanged.
- **`backend/app/embedded.py`:** `has_owner` and `create_owner` close the one-off security store they open (an unclosed SQLite connection was reported on the emulator).
- **x86_64 for emulators:** `scripts/android/build_pydantic_core_wheel.sh OUT_DIR x86_64` and `-Pthanos.abis=arm64-v8a,x86_64`. Phones and CI keep arm64-v8a only.
- **Android lint** ran for the first time since M11: no errors. Fixed the KTX `SharedPreferences.edit` hints and an always-true `SDK_INT` check.
- **`:app:assembleRemoteRelease`** now completes (it was NOT RUN offline in Phase 14).

## Unreleased — THANOS Infinity M18

THANOS on the phone alone, beyond the original master plan: the user has no server and no computer. `APP_VERSION` stays 0.14.0. No migration. One new build dependency: the Chaquopy Gradle plugin (17.2.0), used only by the `embedded` flavor.

- **`backend/app/embedded.py`:**
  - the API on loopback, the workflow worker and self-healing as threads of one process;
  - production settings rooted in the app's private directory: SQLite stores, no Redis, enforced auth, AES keys generated once in a 0600 file;
  - provider keys only from an allowlist, never echoed;
  - a JSON bridge for the app.
- **`ai/compute/isolation.py`:** process isolation reports itself unavailable on Android.
- **Android:**
  - flavors `remote` (unchanged) and `embedded` (`ai.thanos.app.phone`, API on `127.0.0.1:8765`, cleartext to loopback only);
  - `:embedded` (Chaquopy, Python 3.13, the repository's `app`, `ai` and `research` packages copied at build time, a Keystore box and a foreground service);
  - `:feature:embedded` (controller, sealed provider-key vault and the setup screen).
- **`scripts/android/build_pydantic_core_wheel.sh`:** pydantic-core for Android arm64 from the pinned PyPI source release.
- **CI:**
  - `android-assemble` builds the `remote` flavor and also runs the phone-setup UI tests;
  - the new `android-embedded` job builds the wheel and the phone APK, kept as the artifact `thanos-phone-debug-apk`.
- **Not run on a phone.** See `docs/INFINITY_PHONE.md`.

## Unreleased — THANOS Infinity M17

The Live Cognition Observatory, which is beyond the original master plan; the user asked for it after M16. `APP_VERSION` stays 0.14.0. There is no migration and no new dependency. It is read-only: nothing here starts, changes or decides anything.

- **`backend/app/services/observatory.py`:**
  - workflow events, transitions and knowledge records as one feed in five lanes (work, agents, experiments, evidence, decisions);
  - per-source cursors, decoded strictly, with an exact cursor for each item;
  - a 2 s settle window, so no committed row is skipped;
  - details: event payloads redacted and withheld above 4 KB, transition reasons redacted and capped, record payloads never sent;
  - worker liveness from heartbeats;
  - in-memory stream limits.
- **Backend:**
  - routes `GET /api/v1/observatory/snapshot`, `/feed` and `/stream` (Server-Sent Events, bounded duration, `Last-Event-ID` resume);
  - permissions: `research:read`, with workflow items only for `workflow:read`;
  - settings `THANOS_OBSERVATORY_MAX_STREAMS`, `THANOS_OBSERVATORY_STREAMS_PER_PRINCIPAL` and `THANOS_OBSERVATORY_STREAM_SECONDS`.

  The route policy and the security matrix have 382 entries.
- **Android:** a Live section in Infinity.
  - The connection state is honest: `live` only while a stream is open and speaking.
  - It shows workers, active runs, knowledge activity, lane filters, pause, and reconnect with backoff and a poll.
  - The SSE client runs over the shared secure client.
- **Tests:**
  - `backend/tests/test_infinity_m17.py` (20, one on PostgreSQL) and 26 Android tests in four classes.
  - Fixtures were captured unedited from the local backend.
  - `test_infinity_m16.py` now checks that the policy has at least 379 entries; the exact count is checked in the M17 test.
- **NOT RUN:** the app on a device, and the stream under load.

## Unreleased — THANOS Infinity M16

Controlled self-improvement as proposals only (directive §6). The section text was not received, so the master plan's one-line definition was implemented within the plan the user approved. `APP_VERSION` stays 0.14.0. No migration and no new dependency. The system never writes to its own source tree; a person applies an approved patch.

- **`research/infinity/improve.py`:**
  - whole-file `create`/`replace` proposals for `research/infinity/*.py` modules outside a protected list and new `backend/tests/test_infinity_*.py` files;
  - hard refusals for security, permissions, settings, trading, MT5, migrations, CI, Docker, `AGENTS.md`, `SECURITY_POLICY`, the sandbox, the M9 gates, the holdout registry, agent governance and M16 itself and its tests. Existing tests cannot be modified or deleted;
  - static checks: Phase 07 review plus an `ast` ban on newly added process, network, dynamic-code, filesystem and cross-layer constructs;
  - a regression gate in the Phase 07 Docker sandbox: Infinity tests, ruff and a fixed-seed calibration benchmark on base and patched commits; `blocked` without Docker;
  - decisions by a principal other than the proposer, only after a passed gate on the same diff, with a version and forward and reverse patches;
  - three knowledge kinds (`improvement_proposal`, `improvement_evaluation`, `improvement_decision`).
- **Backend:**
  - settings `THANOS_IMPROVEMENT_SOURCE_PATH` and `THANOS_IMPROVEMENT_SANDBOX_IMAGE`;
  - workflow `infinity.improvement` with the event `infinity.improvement.finished`;
  - routes under `/api/v1/infinity/improvements`: list, propose, detail, evaluate (engineering:run), decision (engineering:approve, admin, Idempotency-Key) and patch.
  The route policy and the security matrix have 379 entries.
- **`infrastructure/docker/sandbox-research.Dockerfile`:** the gate's image (not built).
- **Android:** an Improvements research tab with the diff, the gates, and approve or reject behind a reason and a confirmation. There is no apply control.
- **Tests:** `backend/tests/test_infinity_m16.py` (50); 6 new Android tests. `test_infinity_m15.py` now checks that the policy has at least 373 entries; the exact count is checked in the M16 test.
- **NOT RUN:** the real Docker gate (no daemon), the image build, and the app on a device.

## Unreleased — CI fixes

- **`backend/tests/test_phase09.py`:** the raw-file tamper test picked the first `.bi5` that `rglob` returned, but re-acquires only 2024-01-05. When the filesystem listed 2024-01-08 first, the test failed with `{'cached': 1} == {'corrupt_raw': 1}` (CI runs #64 and #79). It now names the 2024-01-05 file. No assertion was weakened.
- **Android `:feature:infinity` tests:** Robolectric downloaded its Android runtime jars itself while the tests ran, outside Gradle, with no retry or cache. A network error failed every Compose test (CI run #76). Gradle now resolves the SDK 34 and 35 runtimes (`robolectricSdk34`, `robolectricSdk35`), and the tests run with `robolectric.offline=true` against them.

## Unreleased — THANOS Infinity M15

Strategy invention with Strategy DNA, routed through the existing ladders (directive §10). The section text was not received, so the master plan's one-line definition was implemented. `APP_VERSION` stays 0.14.0. No migration and no new dependency. Live trading stays hard-disabled; nothing is promoted, registered or traded automatically.

- **`research/infinity/signal.py`** and **`research/discovery/strategy.py`:** a `finding` condition in the Phase 08 spec, which is a verified `next_ret` equation as a causal signal with frozen coefficients. It is imported lazily. Existing fingerprints and complexities are unchanged; a regression test pins one.
- **`research/infinity/strategy_dna.py`:**
  - the M9 gate (`equation`, `next_ret`, latest verdict `robust_under_stress`), with every refusal recorded;
  - a pre-declared grid of at most 36 trials, in the trial ledger and checked against negative knowledge;
  - the Phase 08 backtest, validation (BH over the trials) and adversarial suite, stopping at `adversarial_survived`;
  - a `strategy_dna` knowledge record with lineage;
  - a Phase 13 package built for a survivor and returned, not submitted. The backend runtime passes in the Phase 13 contract module for validation; `research/infinity` still imports nothing from `research/trading`.
- **API:**
  - `POST /infinity/strategies` (research:write, compute, heavy; 400 `invention_refused` with reasons);
  - `GET /infinity/strategies`, `GET /infinity/strategies/{dna_id}` and `GET /infinity/strategies/{dna_id}/package` (research:read);
  - workflow `infinity.strategy` with the event `infinity.strategy.finished`.
  The policy table has 373 entries.
- **Calibration:** four `dna_*` scenarios, each 10/10.
- **Android:** an Invent panel on equation findings and a Strategy DNA research tab.
- **Tests:** `test_infinity_m15.py` (10); 7 new Android tests.
- **Real data:** 24 equations on BTCUSDT H1, ETHUSDT H1 and EURUSD M1. Every one was refused by the gate: 15 have no direction, 8 were rejected by M9 and 1 was `supported_not_robust`. Nothing was invented. See `docs/INFINITY_STRATEGY_DNA.md`.

## Unreleased — THANOS Infinity M14

Cross-disciplinary adapter: physics, control and game-theory models as hypothesis templates (directive §9). The section text was not received, so the master plan's one-line definition was implemented. `APP_VERSION` stays 0.14.0. No migration, no new dependency, and nothing new imports `research.trading`. Live trading stays hard-disabled.

- **`research/infinity/templates.py`:** nine model templates, each a pre-specified, falsifiable claim with its mapping, prediction, baseline, falsification, placebo, required data and limitations:
  - OU volatility, anomalous diffusion, Omori aftershocks, power-law tails (physics);
  - P and PI feedback (control);
  - Schelling focal points, Glosten–Milgrom, Kyle lambda (game theory).
  Kyle lambda needs signed order flow and Glosten–Milgrom needs quoted spreads, so neither runs on stored bars; both are refused with the reason.
- **Cycle:** a new `template` question kind, off by default. Each template is one test in the cycle-wide BH family with its placebo as a negative control, and is replicated on the other datasets. The meta-research method is `template_test`.
- **M9 bridge:** the templates whose claim is one linear equation (OU volatility, P feedback) are stored as `equation` records that M9 rebuilds and verifies. The rest are `model_test` records, which M9 refuses with a stated reason.
- **API:**
  - `GET /infinity/templates` (authenticated, `research:read`);
  - `templates` on `POST /infinity/cycles` (at most 9, validated; 422 for an unknown id).
  The policy table has 369 entries.
- **Calibration:** ten `tpl_*` scenarios in `ALL_SCENARIOS`.
- **Android:** the template kind and picker in Discovery, a Model templates research tab, and template facts on the finding page.
- **Tests:** `test_infinity_m14.py` (23); 7 new Android tests.
- **Real data:**
  - BTCUSDT H1 with ETHUSDT replication: OU volatility, Omori and power-law tails reproduced; the rest rejected.
  - EURUSD M1: the same three, plus P feedback (likely bid-ask bounce).
  These are known stylised facts, acting as positive controls. See `docs/INFINITY_TEMPLATES.md`.

## Unreleased — THANOS Infinity M13

Compute universe: parallel jobs, quotas and isolation (directive §8; the section text was not received, so the master plan's one-line definition was implemented). `APP_VERSION` stays 0.14.0. No migration and no new dependency. Live trading stays hard-disabled.

- **`ai/compute`:**
  - `isolation.py` and `child.py` run a registered `research.*` function in a `python -I` child process with:
    - limits: `RLIMIT_AS`, `RLIMIT_CPU`, no core files, a file-size cap and an open-file cap;
    - a stripped environment, with no `THANOS_*` variable, key or token;
    - its own session, killed as a group on timeout;
    - Python socket connections refused;
    - an output cap and an allowlisted unpickler, so a child cannot make the parent run code.
  - `pool.py`: a parallel pool with a slot and memory budget and deadlines.
  - `quota.py`: per-principal admission for active cycles and CPU seconds in 24 hours.
  - `resources.py`: resource requests (GPU refused) and measured host capacity.
- **Infinity cycles:** `isolation=process` runs experiments as isolated parallel jobs and gives the same findings as a serial cycle. Failed jobs are listed, the cycle is marked incomplete, and their questions stay open. Every cycle report carries `compute`.
- **API:**
  - `POST /infinity/cycles` takes `parallelism` (1–32, capped by settings) and `isolation` (`none` or `process`);
  - 429 `compute_quota_active` or `compute_quota_cpu`; 503 `isolation_unavailable`;
  - Idea Lab proposal approval is admitted by the same quotas;
  - new `GET /infinity/compute` (authenticated, `research:read`); the security matrix has 368 entries.
- **Settings:** `THANOS_INFINITY_COMPUTE_MAX_PARALLEL`, `_COMPUTE_MEMORY_BUDGET_MB`, `_JOB_MEMORY_MB`, `_JOB_CPU_SECONDS`, `_MAX_ACTIVE_CYCLES`, `_CPU_SECONDS_PER_DAY` (documented in `.env.example`).
- **Android:** Discovery adds an execution choice (in the worker, or isolated processes with parallel jobs) and a compute panel (measured host, no GPU claim, limits, quota, recent cycles and failed jobs).
- **Not built:** GPU jobs, kernel-level isolation (namespaces, cgroups, seccomp), a cross-worker scheduler, isolated verification.

## Unreleased — THANOS Infinity M12

Human-guided Idea & Hypothesis Lab, governed multi-agent council and multi-provider orchestration. `APP_VERSION` stays 0.14.0. No migration and no new dependency. Live trading stays hard-disabled.

- **Idea Lab** (`research/infinity/ideas.py`, `ideabuilder.py`):
  - ideas with three separate origins, five statuses, versions, decisions and history;
  - deterministic interpretation that asks clarification questions instead of guessing;
  - 10 candidate categories and formal hypotheses that keep the idea id, version, wording and transformation history;
  - research proposals with a content hash, run only after human approval as one `infinity.cycle` that M9 still verifies.
- **Council** (`research/infinity/agents.py`):
  - 22 role contracts, registered in the Phase 14 agent registry (kind `infinity_role`) and checked before every operation;
  - new prohibited operations: `holdout.read`, `approval.override`, `risk.modify`, `code.modify`, `orders.place`, `strategy.promote`, `evidence.upgrade`;
  - reviews over 12 adversarial dimensions with debate records; workflow `infinity.idea_review`.
- **Providers:**
  - native Anthropic and Gemini adapters (no SDK); the OpenAI-compatible adapter reads Retry-After, maps billing errors and lists models;
  - sourced prices only; controlled discovery; explained routing;
  - a governed executor (retries, jitter, cooldown, circuit, timeout, cancel, idempotency, budget, no silent switch from a pinned model);
  - six multi-provider modes;
  - a versioned benchmark (workflow `infinity.provider_benchmark`).
- **API:** 25 authenticated routes (17 Idea Lab, 8 provider intelligence) with Phase 14 policies; the matrix has 367 entries.
- **Android:** Idea Lab and Provider Intelligence sections in the Infinity graph: My ideas, New idea, AI suggestions, Research proposals, Agent council, Hypothesis Studio, Debate room, Idea history and the proposal page.
- **Fixed during M12:**
  - the interpreter read "higher volume" as an upward return direction;
  - a proposal's stored payload status overrode its effective status;
  - `graph.search` results were filtered by a field they do not have.
- **No provider was live-tested.** There is no credential in the build environment; every provider test is mocked.

## Unreleased — THANOS Infinity M11

- **Android: THANOS Infinity command center.**
  - Contents: Overview, Discovery, Research (cross-asset, regime, anomaly), Evidence (verifications, holdouts, contradictions, calibration, methods), Knowledge Graph and Activity, plus finding (16 sections) and verification pages.
  - New code: module `:feature:infinity`, with Infinity code added to `:core:network`, `:domain`, `:data` and `:core:design`.
  - Real API only, through the existing secure client, Hilt and Navigation.
  - Test-only dependencies: Robolectric and Compose UI test.
- **Fixed, backend:** the verification `controls` links now point to `/api/v1/workflow-runs/{id}/{action}`.
- **Fixed, backend:** regime-conditional hypotheses of different levels no longer share an id.
- **Fixed, Android (pre-existing):** 67 Retrofit paths had a doubled `api/v1/` prefix.
- **CI:** `android-jvm` runs `:data:test`; `android-assemble` runs `:feature:infinity:testDebugUnitTest`.

## Unreleased — THANOS Infinity M10

Cross-asset, regime and anomaly question kinds for the Infinity discovery cycle (master plan M10). `APP_VERSION` stays 0.14.0. No migration, no new route, no new dependency. Live trading stays hard-disabled, and nothing in `research/infinity` imports `research.trading`.

- `research/infinity/features.py`: cross-asset features aligned by shared open time with no forward fill, rule-based and HMM regimes, anomaly scores, a clock check, the beyond-own and regime-heterogeneity tests. The existing `crossmarket`, `regimes` and `amqi_x.anomalies` engines are reused unchanged.
- Cycle kinds `cross_asset`, `regime` and `anomaly` (off by default) with placebos in the cycle-wide BH family; candidates stay `information_relation` records with `relation.feature_spec` and `relation.condition`.
- The M9 verifier rebuilds derived features, loads the partner instrument cut at its own holdout, and adds the gates `cross_asset_beyond_own` and `regime_specific`; a two-instrument holdout read is logged on both registrations.
- 8 calibration scenarios; `POST /api/v1/infinity/cycles` takes `kinds` and `cross_sources`.
- Tests: `test_infinity_m10.py` (15, including PostgreSQL).
- Real data (CHECKPOINTS CP-022): no BTC/ETH cross-asset predictor beyond each instrument's own state; volatility clustering in the high-volatility regime is `supported_not_robust` on both.

## Unreleased — THANOS Infinity M9

Scientific validation, adversarial verification and evidence integrity for Infinity findings (see `docs/INFINITY_VALIDATION_STANDARD.md`). `APP_VERSION` stays 0.14.0. No migration; new record kinds go into the existing AMQI knowledge store. No new dependency. Live trading stays hard-disabled, and nothing in `research/infinity` imports `research.trading`.

- `research/infinity/`:
  - `finding.py`: re-loads a stored candidate and re-runs its test on chronological cuts, with bin edges fitted on fit rows only.
  - `sign.py`: direction separate from magnitude (Spearman with a block-bootstrap CI, hit rate, conditional MI given magnitude deciles), lag-1 autocorrelation, Roll bounce and sign-reversal tests, and cross-asset and cross-timeframe sign consistency. A magnitude finding never yields a direction; an unsigned replication is `rejected_directional`.
  - `temporal.py`: purged and embargoed CV with fold-only preprocessing; a leakage audit that catches look-ahead, truncation drift and three planted leaks.
  - `sensitivity.py`: an 11-dimension pre-declared grid with the classes stable, parameter_dependent, fragile, failed and inconclusive.
  - `reliability.py`: a stationary block bootstrap, power and minimum detectable effect, sample adequacy, and an evidence score that refuses profit.
  - `holdout.py`: holdout registration bound to dataset version and content hash, an access log, a configuration budget, repeat-query detection, contamination and invalidation.
  - `controls.py` and `calibration.py`: a 14-scenario adversarial battery and resumable calibration runs.
  - `verification.py`: eight resumable stages, verdict gates (including `no_bounce_flag`), an evidence package per finding, `validation_evidence` written through the knowledge graph, and `reproduce`.
  - `engine.py`: `respect_holdouts` cuts rows at a registered holdout; `window` and per-feature lookback metadata. `meta.py`: verification survival per method.
- `research/amqi_x/knowledge.py`: seven record kinds for verification, calibration and holdouts.
- Backend: workflows `infinity.verify` and `infinity.calibrate` (stage by stage, with pause, resume, cancel and worker recovery), 9 routes under `/api/v1/infinity` with route policies and security matrix rows, and setting `THANOS_INFINITY_VERIFY_STAGE_SECONDS`.
- Tests: `test_infinity_m9_science.py` (25), `test_infinity_m9_verification.py` (14, including PostgreSQL), `test_infinity_m9_api.py` (4).
- Real data: BTCUSDT and ETHUSDT H1 verified against an untouched 2024-07..12 holdout (CHECKPOINTS CP-021).

## Unreleased — THANOS Infinity M1–M8

The first milestones of the THANOS ∞ directive (see `docs/INFINITY_MASTER_PLAN.md`). `APP_VERSION` stays 0.14.0. No migration; records go into the existing AMQI knowledge store. Live trading stays hard-disabled.

- `research/infinity/`:
  - `information.py`: Miller–Madow entropy, mutual information, conditional MI and transfer entropy, with circular-shift nulls and a BH-controlled scan that re-tests survivors on a later split.
  - `mathlab.py`: dimension-checked sparse regression (STLSQ with the one-standard-error rule) and genetic programming, 60/20/20 splits, pipeline-level shift nulls, and `replicate()` with a fixed structure on another dataset.
  - `hypothesis.py`: 18-field hypotheses, evidence levels 0–2 (the directive's text ends there), 10 classifications, the Sellke Bayes-factor bound, priority scoring and budgeted selection.
  - `novelty.py`: a structural novelty archive (relative to this knowledge store only).
  - `graph.py`: a knowledge graph over the AMQI store with epistemic statuses, automatic contradiction records that keep both sides, search, neighbourhood and as-of queries.
  - `meta.py`: method performance, Thompson-sampling allocation (a recommendation only), versioned and reversible parameter experiments that refuse protected parameters (alpha, nulls, splits).
  - `engine.py`: the discovery cycle — questions, experiments, a placebo feature, cycle-wide BH, negative controls, replication, novelty and records.
- `research/amqi_x/knowledge.py`: six record kinds and five lineage relations.
- Backend: `infinity_runtime.py`, the `infinity.cycle` workflow and task, 11 routes under `/api/v1/infinity` with route policies, and settings `THANOS_INFINITY_CYCLE_SECONDS` and `THANOS_INFINITY_MAX_ROWS`.
- Tests: `backend/tests/test_infinity.py` (19 tests).
- Docs: the 15 `docs/INFINITY_*.md` files.

## 0.14.0 — 2026-12-09

Phase 14: zero-trust security, autonomous governance, reliability, adversarial defence and self-healing for Module 13 (see `docs/PHASE14_SECURITY_ARCHITECTURE.md`). **Live trading stays hard-disabled, and there is still no order path.** New Python dependency: `cryptography`. New dev tools: `hypothesis`, `bandit`, `pip-audit`.

- `backend/app/security/`:
  - **Cryptography.** scrypt passwords, RFC 6238 TOTP, an AES-256-GCM SecretBox with key ids, rotation and rewrap, HMAC and constant-time compares.
  - **Identity.** Users, sessions with TTL, idle timeout and revocation, lockout, MFA with recovery codes, and scoped service tokens. Tokens are stored as hashes.
  - **Authorization.** RBAC with five roles and ABAC escalation rules.
  - **Route policy.** `route_policy.py` covers all 322 routes. A route without a policy is refused, and a test fails the build.
  - **Enforcement middleware.** Size limits (content-length and chunked), security headers, cookie stripping, exact-origin CORS, per-IP and per-identity rate limits, idempotency keys with secret withholding, and mutation audit.
  - **Records.** A hash-chained audit trail, with append-only PostgreSQL triggers. Events, 18 detectors and incidents with a lifecycle.
  - **Governance.** An agent registry with policies that can only be narrowed, human-only expiring grants, kill switches and daily budgets, checked at every model call, tool call and workflow claim. A tampered policy fails closed.
  - **Provider guard.** Outbound redaction, per-provider circuit breakers, and tool-proposal validation.
  - **MT5 keys.** Per-terminal keys with signature v2 (key id, time window, nonce, terminal binding). The EA was updated to sign v2. v1 is off by default and refused in production.
  - **Recovery registry.** Seven allowlisted, idempotent, bounded actions. Four of them run automatically from the worker.
  - **Backups.** Encrypted, verified and restore-tested in a temporary database. They include security and trading records and dataset metadata. Retention never drops the newest verified backup.
  - **CLI.** `bootstrap-owner`, `generate-key`, `verify-audit`, `backup`.
- `research/trading/governance.py`: an independent trading governance check before every paper create, start, resume and step. It re-derives the package, profile, eligibility and journal hashes.
- **APIs.** `/api/v1/security`, `/identity`, `/governance`, `/incidents`, `/recovery`, `/audit` (51 routes).
- **Decisions.** Workflow approvals and resolutions, discovery promotion and pattern review are now recorded under the authenticated identity, not a name from the request body.
- **Migration.** Alembic `0009_security` adds 18 tables and the triggers.
- **Settings.** `THANOS_AUTH_MODE` (default `enforced`), `THANOS_SECURITY_URL`, `THANOS_SECRET_KEYS`, session and lockout limits, `THANOS_CORS_ORIGINS`, `THANOS_MAX_REQUEST_BYTES`, rate limits, `THANOS_MT5_LEGACY_V1`, `THANOS_MT5_SIGNATURE_WINDOW_SECONDS`, `THANOS_BACKUP_PATH`, `THANOS_BACKUP_KEEP`. Production refuses: disabled auth, missing keys, legacy v1, and non-https CORS.
- **Android.**
  - A Keystore-encrypted token store, one authenticated OkHttp client (bearer token, no cookies, idempotency keys), and 401 sign-out.
  - Release builds allow no cleartext; debug allows it only to local hosts. Backups are excluded, and `FLAG_SECURE` is set.
  - A sign-in form and the Security & Governance Center (sections A–P), which shows only the actions the identity may take.
- **Compose and CI.**
  - Compose passes the new variables and adds a backup volume.
  - CI runs the backend tests against a PostgreSQL service, and a new `security-scan` job runs bandit (with `.bandit-baseline.json`) and pip-audit.
- **Tests.** 81 Phase 14 tests: unit, API and authz, governance and live-trading proof, recovery and backup, Hypothesis fuzz, and PostgreSQL migration. Seven Android JVM tests.

## 0.13.0 — 2026-12-09

Phase 13: trading intelligence, the read-only MT5 bridge, paper trading and risk-governed simulated execution for Module 12 (see `docs/TRADING.md`). **Live trading stays hard-disabled, and there is no broker order path.** No new Python or Android dependency. The trading core imports no model provider.

- `research/trading/`:
  - **Strategy packages:** typed data; the version is the hash of the body.
  - **Eligibility ladder:** research_candidate → reproduced → purged_cv_validated → embargoed_walk_forward_validated → untouched_holdout_validated → adversarial_validated → cost_robust_validated → paper_eligible → paper_testing → paper_validated → human_review_required. The holdout reservation has a 5-read budget and an access log, and a failed structure is refused on that holdout again.
  - **Data capability levels** (OHLC … ORDER_FLOW), checked against what the data actually is.
  - **Risk:** 16 required limits, a fail-closed pre-trade check, portfolio exposure with unknown correlations counted as full, and a kill switch at global, account and strategy scope.
  - **Execution simulator:** conservative candle assumptions, with the limitations returned on every result.
  - **Paper engine:** deterministic and causal, with a look-ahead guard, crash recovery by replay, idempotent trade events, and halt or stop flattening the account.
  - **Store:** an append-only hash-chained journal, immutable rows, and every evaluation recorded as an experiment with replay.
- **MT5 bridge:**
  - the read-only MQL5 EA `ThanosBridge.mq5`, not compiled, with no order calls;
  - HMAC-signed push messages, operator pairing, and stale, duplicate and out-of-order detection;
  - per-field quality, a recorded time basis, and an account login sent only as a hash;
  - closed MT5 bars appended to `mt5.*` datasets.
- **Backend:**
  - `/api/v1/trading` (46 routes), with writes accepted only from a trusted network;
  - `trading_runtime`, `mt5_runtime`, `risk_runtime`;
  - Alembic `0008_trading` (12 tables).
- **Workflows:** the task `trading.paper.run`, workflow `trading.paper` and event `trading.paper.finished`. The new permission `paper_trading` is the only new one; `trading`, `order_execution` and `broker_settings` stay forbidden.
- **Settings:** `THANOS_MT5_BRIDGE_SECRET` (a SecretStr of at least 16 characters), `THANOS_MT5_STALE_SECONDS`, `THANOS_MT5_HEARTBEAT_TIMEOUT_SECONDS`, `THANOS_TRADING_MAX_PAPER_ACCOUNTS`, `THANOS_TRADING_BATCH_BARS`, `THANOS_TRADING_BATCH_SECONDS`.
- **Android:** a Trading Center (sections A–S) opened from Quant Lab, with a fixed paper-only banner, data-source labels, stale and alert warnings, and loading, offline, error, partial and empty states. `TradingApi` DTOs and helpers in `:core:network`.
- **Real data:** four pre-declared rules on Binance BTCUSDT and ETHUSDT H1 were all rejected at purged CV, and the holdouts stayed untouched (CP-018).

## 0.12.1 — 2026-12-09

AMQI X validation and experiment registry (see `docs/AMQI_X.md` section 4).

- **Purged cross-validation** of the selection procedure: 5 contiguous folds, with an embargo of max(split embargo, horizon) around each fold. Hypothesis-lab thresholds are refit per fold, and outcomes are purged at fold edges. It gates `out_of_sample_validated`. Before, purged CV was computed and only reported.
- **Embargoed walk-forward** with a frozen rule over the bars after the training split: 4 windows separated by the embargo, outcomes purged at window ends, and a Fisher-combined p. It gates `walk_forward_validated`. The Phase 09 walk-forward included the training region and had no embargo.
- **Untouched final holdout:**
  - A new configuration is refused without reading the bars once 25 configurations have read it.
  - `walk_forward_validated` needs the holdout to confirm.
  - Magnitude tests count as their own configuration.
  - Genome novelty no longer reads holdout bars.
- **Experiment registry:** every study run, completed or **failed**, is registered in the Phase 08 `research_experiments` table. Each row holds the bar digest, split, seed, parameters, engine and code versions, and a result hash. Program results carry the `experiment_id`.
- **Reproducibility:** `director.reproduce` replays a run against a snapshot of the knowledge state at its start. The verdict is `reproduced`, `not_reproduced`, `code_changed` or `data_changed`, and every reproduction is registered too.
- **API:** `GET /amqi/experiments`, `GET /amqi/experiments/{id}` (integrity and reproductions) and `POST /amqi/experiments/{id}/reproduce` (trusted-only). There are 24 routes.
- `ResearchStore.experiment(id)`, `KnowledgeStore.holdout_seen`, `knowledge.snapshot`.

## 0.12.0 — 2026-12-09

Phase 12: AMQI X, the offline market scientist for Module 11 (see `docs/AMQI_X.md`). It runs on the Phase 08 discovery, Phase 09 intelligence, Phase 10 workflow and Phase 11 data layers. No new Python or Android dependency. No orders, no signals, and no provider is required.

- `research/amqi_x/`:
  - **Modes:** `full_offline` (default), `local_ai`, `selected_provider` and `hybrid`. A model may only narrate. The narration route is checked against the registry before and after the call, and a verifier flags invented numbers and promotional phrases.
  - **Research director:** deterministic, scoring novelty, information gain, uncertainty, data availability, feasibility, relevance, independent validation, expected value and cost. Profit-type factors are refused. Every decision is recorded. Programs run as Phase 10 workflows with pause, resume and cancel.
  - **Engines:**
    - matrix-profile motifs with descriptive DTW;
    - a market grammar over Phase 09 events;
    - market genomes with similarity search;
    - anomalies in six classes;
    - a hypothesis lab with 7 deterministic generators and a recorded 12-state lifecycle;
    - a causal ladder;
    - cross-market and point-in-time multi-timeframe studies;
    - NSGA-II and MAP-Elites strategy discovery, which yields candidates only.
  - **Validation:**
    - a sealed holdout with an access register and budget;
    - a BH family of max(batch, effective ledger trials), with repeats recorded and not counted;
    - event thinning, PBO, DSR and purged CV;
    - a synthetic-data grade cap.
  - **Adversarial challenge:** 15 tests on top of the Phase 09 set, each with a full record. A CRITICAL failure rejects and any other failure downgrades. Hypothesis, grammar and motif findings are challenged before they are stored.
  - **Historical time machine:** a leak check and counterfactuals.
  - **Synthetic universe:** 14 labelled scenarios, null calibration and a positive control.
  - **Knowledge library:** 18 record kinds, immutable and SHA-256 verified, with lineage. Rejections are mirrored into Phase 08 negative knowledge, and a known failure is skipped until newer data exists.
- `/api/v1/amqi` (21 routes). Program controls and saving synthetic series are accepted only from loopback or `THANOS_WORKFLOW_TRUSTED_NETWORKS`.
- Workflow task `amqi.research.run`, built-in workflow `amqi.program`, typed event `amqi.program.finished`.
- New settings: `THANOS_AMQI_MODE`, `THANOS_AMQI_PROVIDER`, `THANOS_AMQI_MODEL`, `THANOS_AMQI_MAX_PROGRAMS`, `THANOS_AMQI_MAX_STUDIES`, `THANOS_AMQI_BATCH_SECONDS`.
- Alembic `0007_amqi`: 7 `amqi_*` tables.
- Phase 08 backtester: no trade when the ATR is too small to give a stop distance. Before this it divided by zero after flat weekend candles.
- Android:
  - `AmqiApi` in `:core:network` and `AmqiApiTest` (6 tests);
  - Quant Lab section F "AMQI X" with status, policy, opportunities, programs and their controls, the knowledge library, record detail (synthetic and weak grades marked) and calibration;
  - the `amqi` route now opens that section instead of a pending card.
- Real-data run:
  - Binance BTCUSDT/ETHUSDT H1, 2023-01 to 2024-06, and Dukascopy EURUSD M1 for 9 trading days.
  - The first program exposed four defects, which are fixed and covered by tests (CHECKPOINTS CP-016).
  - After the fixes, no real-data finding reached `statistically_supported`.
- Not done: the prompt sections after "15.1 Negative Knowledge Engine" (the prompt was truncated). Narration was not tested against a live provider. Magnitude findings are not adversarially challenged.

## 0.11.0 — 2026-12-09

Phase 11 quantitative research lab: Module 10 (see `docs/QUANT_LAB.md`). It extends the Phase 08 discovery, Phase 09 intelligence and Phase 10 workflow engines and does not duplicate them. No new Python or Android dependency. No orders, no live prices, no MT5 connection.

- `research/quant/`:
  - an instrument registry (7 instruments) with a hashed metadata version;
  - provider declarations for Binance public klines, Dukascopy BID candles and MT5 CSV exports. Provider state is derived from recorded events, and `live_tested` is set only by a real network success;
  - chunked, idempotent, resumable acquisition with backoff, `Retry-After`, rate-limit stop, cancel, and limits on bars, raw bytes and concurrency;
  - write-once, content-addressed raw storage that is hash-verified on every read;
  - partial acquisitions are never registered;
  - seven-dimension quality with findings, coverage against session calendars, six assessment states, and research eligibility gates. No record is deleted. Synthetic series are never eligible;
  - immutable provenance and experiment dependencies;
  - nine experiment kinds with config hashes, repeat detection, gross and net backtests, BH/Holm, deflated Sharpe with effective trials, out-of-sample and walk-forward checks, evidence labels (tradability always `not_assessed`), deterministic result hashes and reproducibility checks;
  - performance, risk and validity analytics;
  - multi-market analytics with explicit timeframe conversion;
  - comparisons that flag incompatible inputs;
  - reports with source, hashes, code version, config hash, parameters, statistics, warnings, limitations and reproducibility.
- Workflow tasks `market_data.acquire`, `market_data.validate` and `quant.experiment.run`, the built-in workflows `quant.acquire` and `quant.experiment`, and the typed events `quant.dataset.registered` and `quant.experiment.completed`.
- `/api/v1/quant/*` (29 routes). Acquisition and run controls are accepted only from loopback or `THANOS_WORKFLOW_TRUSTED_NETWORKS`.
- New settings: `THANOS_QUANT_IMPORT_PATH`, `THANOS_QUANT_MAX_ACQUISITIONS`, `THANOS_QUANT_MAX_RUNS`, `THANOS_QUANT_MAX_BARS`, `THANOS_QUANT_RAW_MAX_MB`, `THANOS_QUANT_BATCH_SECONDS`.
- Alembic `0006_quant`: 12 `quant_*` tables.
- `research/discovery/data_quality.py` knows BTCUSDT and ETHUSDT (tick 0.01, 24x7).
- Android:
  - Quant Lab sections Data, Datasets, Acquire, Experiments and Reports beside the existing Backtest section, with no new route;
  - `QuantApi` in `:core:network`;
  - `QuantApiTest` (9 tests).
- Real acquisitions run: Binance BTCUSDT/ETHUSDT H1 (Jan–Jun 2024) and Dukascopy EURUSD M1 (2 days).
- Not done:
  - authentication (Module 13);
  - bid/ask or tick data;
  - a live MT5 import;
  - a Compose run;
  - a device test.

## 0.10.0 — 2026-12-09

Phase 10 workflow and automation engine: Module 09 (see `docs/WORKFLOW_ENGINE.md`). One new Python dependency: `redis>=5.2,<7`. No new Android dependency. No orders, no shell, no source writes.

- `ai/workflows/`:
  - versioned immutable definitions with a SHA-256 content hash;
  - eight step types (task, condition, parallel, join, delay, approval, emit_event, workflow_call);
  - DAG validation with structured errors;
  - bounded, redacted context and `$input`/`$steps` references.
- Task registry with declared schemas, permissions, timeouts, retry and idempotency flags. Eight permissions are refused outright (trading, order execution, broker settings, shell, code execution, source write, git push, security policy). Adapters call the existing engines:
  - agents, web search/fetch, memory search/add (approval required);
  - engineering debug/review (preview only);
  - Phase 08 discovery cycles and Phase 09 research/scan jobs, with pending/poll.
- Execution:
  - PostgreSQL-authoritative state with optimistic concurrency;
  - explicit state machines with every transition persisted;
  - a transactional outbox;
  - Redis Streams with a consumer group, reclaim and dead letters, and a database fallback when Redis is down;
  - workers with registration, heartbeat, leases, lease renewal and graceful shutdown;
  - reconcile for expired leases, due retries, stale work, expired approvals and lost workers;
  - uncertain outcomes of non-idempotent tasks stop in `recovery_required` until an operator resolves them.
- Retries classify failures, apply exponential backoff with jitter, and honour `retry_after`. `Idempotency-Key` returns the existing run.
- Approvals are bound to an action hash and checked for staleness. Decisions are accepted only from loopback or `THANOS_WORKFLOW_TRUSTED_NETWORKS` and recorded as unauthenticated.
- Scheduler: `once`, `interval` and `cron` with IANA zones. The DST gap is skipped and the overlap fires once. Unique claims prevent duplicate runs. Missed runs follow `skip` or `run_once`.
- Typed event bus with subscriptions, filters, deterministic ids, and loop prevention (chain depth, self-trigger, hourly cap).
- `/api/v1/workflow-*` (29 routes). `AppError` responses can now carry `details`. New settings: `THANOS_WORKFLOW_URL`, `THANOS_WORKFLOW_CONCURRENCY`, `THANOS_WORKFLOW_TRUSTED_NETWORKS`.
- Worker process `python -m app.workers.main`. Compose adds a `worker` service (no Docker socket, sandbox disabled) and Redis AOF on a named volume.
- Alembic `0005_workflows`: 17 `wf_*` tables.
- Android:
  - Workflows screen replaces the pending placeholder. It shows system, queue and worker status; approvals; definitions; runs with steps; and schedules. Controls are run, pause, resume, cancel, approve and reject.
  - Test: `WorkflowApiTest`.
- `docs/IMPLEMENTATION_ROADMAP.md` now records what each prompt delivered. Module numbers are unchanged.
- Not done:
  - authentication (Module 13);
  - a Compose run (no Docker daemon);
  - a device test;
  - cancelling a run does not cancel an already-submitted Phase 08/09 job.

## 0.9.0 — 2026-12-09

Phase 09 chart intelligence and autonomous market learning. No new Python or Android dependency. No live data feed, no orders.

- `research/intelligence/` (see `docs/CHART_INTELLIGENCE.md`):
  - point-in-time events (`index`/`confirm`/`known_at`) and a truncated re-detection check;
  - detectors: structure, liquidity, zones, support/resistance, candles;
  - regimes: rule states, HMM, CUSUM;
  - closed-bar multi-timeframe context;
  - pattern discovery: SAX, DBSCAN, precursors, sequences;
  - a nine-level evidence ladder;
  - market behaviour profiles with sessions (DST handled);
  - cross-market studies that are never causal;
  - a hypothesis engine with retest reasons and negative knowledge;
  - 14 adversarial tests;
  - lineage that refuses a strategy citing a pattern of unknown or low evidence;
  - annotations with replay and offline HTML;
  - seven explained research-priority rankings;
  - 19-section hashed reports;
  - an advisory research context that refuses live execution;
  - explicit Dukascopy acquisition with hashed raw files.
- Research orchestrator:
  - manual 11-step research at quick, standard or deep depth;
  - autonomous scans with include/exclude;
  - schedules of at least 300 s;
  - per-stage checkpoints, pause, resume and cancel;
  - recovery of interrupted jobs;
  - limits on workers, RSS, wall time, bars and instruments.
- `/api/v1/intelligence/*` (32 routes). New settings: `THANOS_RESEARCH_MAX_JOBS`, `THANOS_RESEARCH_MAX_RSS_MB`, `THANOS_RESEARCH_JOB_SECONDS`.
- Alembic `0004_intelligence` adds 12 tables in the Phase 08 database. Findings are append-only; jobs and schedules are mutable.
- Android: Market Intelligence screen, reached from Quant Lab:
  - dashboard A–I and job controls;
  - rankings and reports;
  - an annotated chart with point-in-time replay.

  Test: `IntelligenceApiTest`.
- Fixed during the real-data run:
  - Hypotheses and patterns needed only sign agreement on the holdouts. They now need a combined out-of-sample p < 0.05.
  - A finding on more than half of all bars stays at `statistically_supported`.
  - The breakout environment label was biased toward "breakout" on random walks. It now uses a binomial test against 0.5.
  - Reports showed a null `code_version`.
  - A re-studied pair counted more than once in rankings.
- Fixed by the lookahead check: range and liquidity acceptance read bars past the end of the data. Duplicate liquidity ids and session levels were also fixed.
- Real data: one year of BTCUSDT/ETHUSDT H1 from Binance's public kline archive. XAUUSD/FX not run: Dukascopy returned HTTP 429.
- Not done:
  - Postgres upgrade;
  - device test;
  - MT5 EA, ONNX and Telegram integration. None of these exist in this repository.

## 0.8.0 — 2026-12-08

Phase 08 discovery and intelligence engine. New backend dependency: `numpy>=2.0,<3`. No Android dependency. No live data feed, no orders.

- `research/discovery/`, which provides:
  - versioned datasets and a quality gate;
  - causal features with a look-ahead check;
  - statistics: BH, Holm, deflated Sharpe and an analytic random-subset test;
  - chart detectors with written definitions and measured evidence;
  - causal research that never returns "causal";
  - pattern discovery with a ten-step evaluation;
  - a strategy spec with complexity limits, and ten generator families;
  - a candle-by-candle backtester, a visual payload verified against trade records, and replay;
  - adversarial testing, portfolio research;
  - an append-only research store (negative knowledge, strategy DNA, experiments, patterns, audit);
  - a sixteen-step discovery loop with ten agents, parallel steps, timeouts, retries, cancellation, checkpoints and resume.
- `/api/v1/discovery/*` routes. Settings: `THANOS_RESEARCH_DATA_PATH`, `THANOS_RESEARCH_URL`, `THANOS_RESEARCH_PARALLEL`, `THANOS_RESEARCH_MAX_BARS`. Without a data path the routes return 503 `research_not_configured`.
- Alembic `0003_research`.
- Live promotion is refused with 403 `live_trading_disabled`. The highest status a human can set is `paper_candidate`.
- CI lint now covers `research/`.
- Android: Quant Lab on the `quant` route, which shows:
  - candles with entry/exit markers and SL/TP lines;
  - a replay slider and an equity curve;
  - whether the chart matches the records;
  - a synthetic-data warning and discovery cycle status.

  Test: `DiscoveryApiTest`.
- Docs: `DISCOVERY_ENGINE.md`; AMQI X boundaries updated.
- Not done: a real-market run (Dukascopy returned HTTP 429), Postgres upgrade, device test.

## 0.7.0 — 2026-12-08

Phase 07 software engineering engine. No new Python or Android dependency. No live model call.

- `ai/engineering/`: project registry confined to `THANOS_ENGINEERING_ROOTS`, repository intelligence, Python `ast` index (symbols, imports, callers, routes, models, test mapping, cycles, duplicates, dead-code candidates, impact, staleness), deterministic planner, workflows A–J, 20 engineering agent roles, validated create/replace/delete/move patches, static review, failure parsing with ranked hypotheses, test discovery and Test Evidence Records, dependency inventory with OSV advisories, safe git.
- Runs execute in a private clone. Patches come from the Phase 03 gateway through the Phase 04 `ModelCaller`. Tests run in Docker with no network, no capabilities, a read-only root, and uid 65534; without Docker they are `not_run`. Self-repair stops after two attempts, a repeated patch, or a repeated failure. A checkpoint commits only reviewed paths and is refused when tests failed, a critical finding is open, or a reviewed file changed during tests.
- The workspace git directory is outside the sandbox mount, so files written in the container cannot plant git config that the host would execute.
- Approvals: `proceed`, `delete`, `accept_critical`, `apply_to_source`, `rollback_source`. Applying to the source refuses a dirty tree and never commits or pushes.
- Engineering memory: one untested episodic record per run and a procedural record after a successful repair, scoped to the project and base commit.
- `/api/v1/engineering/*` routes; settings `THANOS_ENGINEERING_*` and `THANOS_SANDBOX_*`; `infrastructure/docker/sandbox-python.Dockerfile`.
- Phase 04 tool registry lists the four engineering tools with `implemented=False`. `shell.exec` stays denied.
- `lookup_repo` returns `pushed_at`.
- Android: Software Engineering Center on the `coding` route (projects, code, debug, tasks, review, test, git, sandbox) with loading, offline, error, approval, and blocked states. `EngineeringApiTest`.
- Docs: `SOFTWARE_ENGINEERING_ENGINE.md`, `CODING_SANDBOX.md`, API contracts, security policy. A stale "no search route" paragraph in `API_CONTRACTS.md` is marked superseded.

## 0.6.1 — 2026-12-08

Review of Phases 01–06. Bug fixes only. Phase 07 was not started. No dependency added.

- Docker image now copies `ai/` and `research/`. The image built from `backend/Dockerfile` could not import `app.main` since Phase 03. CI builds the image and imports the app.
- `POST /ai/chat/stream` routes before the response starts. A missing provider is a 409 JSON error, not an empty 200 stream. Provider connection errors during a stream become `response.failed`.
- `web.fetch` connects to the vetted IP (DNS rebinding), caps the body while reading, keeps the port for robots, escapes plain text before extraction, and maps malformed URLs, unreachable hosts, and timeouts to 400/502/504.
- GitHub lookup rejects `.`, `..`, `?`, and `#` in names. Brave search maps transport errors and uses a one-hour rate window instead of a lifetime cap of 10.
- `GET /market/candles` with an unlisted symbol returns 400 `unsupported_symbol`, not 500.
- Agent run store evicts the oldest finished run at the 30-run cap instead of refusing every later run. Model timeouts are caught on Python 3.10. Retryable codes match the provider error kinds.
- Memory: a parent can be deleted after its chunks; deleted rows no longer count toward the owner cap; vector search obeys project scope, `kind`, and `trusted_only` and compares only the requested embedding model; deleting a memory removes its vectors; `expires_at` must be ISO 8601; import reports rejected rows; RAG passes its filters through and skips a hit that does not fit the budget.
- `THANOS_DECLARED_MODEL_TAGS` lets reasoning, coding, and research routing find a model.
- Android: `WebHealthDto.liveSearchTested` reads `live_search_tested`.
- Agent and web state files are written to a temporary file and renamed.

## 0.6.0 — 2026-12-08

Phase 06 web read path. Playwright is not installed. Search without a provider returns no hits.

## 0.5.1 — 2026-12-08

Android compile fix. No Phase 06 browser. No new dependency.

- `RetrofitHealthApiFactory`, `RetrofitAgentsApiFactory`, and `RetrofitMemoryApiFactory` build `OkHttpClient` inside `create()`. The app module does not depend on OkHttp.
- Actions run 48116350607 on `5bf797c` failed `:app:compileDebugKotlin` for that visibility gap. This note does not claim the follow-up assemble.

## 0.5.0 — 2026-12-08

Phase 05 memory. No Qdrant. No generated embeddings. No Phase 06 browser.

- SQL store behind `THANOS_MEMORY_URL`. Unset means not configured.
- Keyword search, evidence-gated validation, and untrusted RAG context.
- Alembic `0002_memory` authored and not applied here.
- Android Memory Center calls the health and list routes. Gradle was not run.

## 0.4.0 — 2026-12-08

Phase 04 agent control plane. No LangGraph install. No MT5 orders. No live provider call.

- Deterministic planner, tool gateway, approvals, and run store.
- `POST /api/v1/agents/runs` fails closed when no model is configured.
- Android Agent Center calls the agent API. Gradle was not run for this commit.

## 0.3.2 — 2026-12-08

Dependabot ignores now match the failures that actually compiled, or failed to.

- Hilt ignores start at 2.59, the release that requires AGP 9. 2.60.1 was not merged.
- KSP ignores start at 2.0.22 so only the 2.0.21 line that matches the Kotlin pin can update.
- Serialization ignores start at 1.8.0. Coroutines ignores start at 1.10.0. Both lines moved to Kotlin 2.1.
- hilt-navigation-compose 1.3.0 and newer stay ignored. The app still calls the 1.2.0 `hiltViewModel()` import, and 1.4.0 requires AGP 9.1.
- Retrofit 3.x patches are allowed again. The pin is already 3.0.0.
- AGP 8.10.1 passed CI and is the only Dependabot Android bump merged in this pass.

## 0.3.1 — 2026-12-08

CI pins and one library bump. No app-version change. Phase 04 was not started.

- GitHub Actions: checkout v7, setup-python v7, setup-java v6, gradle/actions v6.
- Retrofit 3.0.0. Gradle was not run where this was written.
- Kotlin 2.5, AGP 9.5, Hilt 2.61, and Navigation 2.10 stay off main. They need a newer Gradle or AGP than the pins that already assemble.

## 0.3.0 — 2026-12-08

Phase 03 AI core and Dukascopy history.

- OpenAI-compatible adapter, strategy router, fallback helper, chat and stream routes.
- Models stay empty until configured. Costs stay unknown without a price source.
- Historical Dukascopy `.bi5` reader. No MT5 orders.
- Dependabot upgrade PRs that fail CI are documented and not merged.
## 0.1.0 — 2026-12-08

Phase 01 foundation.

- Replaced the 19-byte stub README with an accurate overview. The stub remains in git history.
- Added the FastAPI application, settings validation, JSON logs, health and readiness routes, Alembic baseline, and pytest suite.
- Added provider-independent AI contracts, an in-memory registry, and a non-network router.
- Added the Android Gradle project skeleton. It was not compiled in this phase.
- CI on `e3da94b` passed backend tests, secret scan, Compose config, Android JVM tests, and debug assemble. `main` requires those checks.
- Live trading cannot be enabled. No provider, agent, or broker integration was added.

## 0.2.0 — 2026-12-08

Phase 02 Android foundation.

- Command screens for chat, agents, research, quant, and secondary destinations.
- Bottom navigation. Pending states only.
- Dukascopy/MT5 data contract with no loaded series.
- Android docs under `docs/android/`.

# THANOS Command — detailed execution plan for Master Plan v1.0

> **کورتەی خاوەن (کوردی):** ئەم فایلە ماستەر پلانی v1.0 دەکاتە پلانێکی جێبەجێکردنی ورد کە لەسەر کۆدی ڕاستەقینەی ڕیپۆ بنیات نراوە (CP-044). هەر WPێک فایل، فەنکشنی هەبوو بۆ دووبارە بەکارهێنانەوە، ڕووتی نوێ، تێست و پشکنینی تێپەڕینی هەیە. چوار ڕاستکردنەوەی گرنگ: (١) ڕیپۆ لە CP-044 / 0.29.0دایە و export/import پێشتر کراوە. (٢) «بێ لۆگین» بە دروستکردنی sessionی ناوخۆیی لە ڕێگەی bridge دەکرێت، نەک کوژاندنەوەی auth، چونکە ئەپەکانی تری مۆبایل دەتوانن 127.0.0.1 ببینن. (٣) WP5–WP8 زۆربەیان هەن (Idea Lab، Programmes، Graph، Strategy DNA، M16)، بۆیە کارەکە بەستنەوە و UIیە، نەک دووبارە نووسینەوە. (٤) tickی Dukascopy بۆ ١ ساڵ کرداری نییە، بۆیە ١ ساڵی FX لە کاندڵی M1 دێت لەگەڵ `spread: unavailable`، و spreadی پێوانەکراو تەنها نموونەیەکی کورتە.

## Context

The owner wrote a new master plan (`THANOS_AI_MASTER_PLAN.md`, v1.0, 2026-12-12, Sorani with an English prompt in §13) and will hand it to another coding agent to implement. This document turns it into an executable plan grounded in the repository as it is now. The goal: open the phone app and land directly on a five-tab "THANOS Command" UI with no login. Ask "test 1 year of XAUUSD / EURUSD / BTCUSDT on M5" and get one immutable, hashed report: data provenance, metrics, risk, labelled costs, charts, verdict and a shareable PNG. Nothing already built is lost, and live trading stays off.

**Source:** the owner's plan is kept verbatim in `docs/MASTER_PLAN_V1.md`. This document was written and checked against the tree at CP-044 (`8ef8230`); where the two disagree, this document wins for execution and `docs/DEVELOPMENT_STATUS.md` wins for the current state. Progress is tracked as tasks `MP1-WP0` … `MP1-WP10` in `docs/EXECUTION_JOURNAL.json`.

---

## 1. Corrections to the master plan (verified in the tree)

| # | Master plan says | Repository says | Consequence |
|---|---|---|---|
| C1 | CP-043, app 0.28.0, "no mobile export" | **CP-044**, app **0.29.0** (versionCode 3), backend 0.14.0, head `0012_quant_focus`. Encrypted export/import is done (`backend/app/phone_data.py`, setup screen **Your data**); also sticky service and lease release after process death | WP9 "Export/Import" = move it into Settings, not build it |
| C2 | WP0 option "disabled on loopback only" | `backend/app/embedded.py` docstring: *loopback is reachable by other apps on the same phone, so every route still needs a session*. Settings validator refuses `auth_mode=disabled` in production; AGENTS.md forbids weakening it | Use **local_owner**: the app gets a session **in-process through the Chaquopy bridge**; HTTP stays authenticated. No new `auth_mode` value |
| C3 | WP5–WP8 as new builds | Already exist: Idea Lab with formalization and human approval (M12, `research/infinity/ideas.py`, `/infinity/ideas/*`), programmes (M25), focus (M27), knowledge graph and Android `GraphScreen.kt` (M1–M8, M11), Strategy DNA mutation behind the M15 gate, M16 proposals-only, negative knowledge (AMQI X) | WP5–WP8 = **wire and fill gaps** (named below), never rebuild |
| C4 | FX + spread → Dukascopy ticks for 1y | `DukascopyTicksProvider.max_days = 31`; one hourly file takes 13–90 s (KNOWN_ISSUES M23 #4), so a year is days of fetching | 1y FX/metal = Dukascopy **M1 candles → resample**, `spread: unavailable`. Measured spread only as an optional **tick sample window ≤ 31 days**, labelled as a sample |
| C5 | — | `Simulator._spread` silently returns 0.0 when no spread column and no fixed spread (`research/discovery/backtest.py:136`) | The report must label it; add a backtest note |
| C6 | — | `backtest.metrics` annualises with 260 days even for 24×7 crypto | Add optional `periods_per_year`; **default unchanged** (stored hashes stay reproducible); the test bench passes 365 for `crypto_24x7` and records it |
| C7 | Design tokens last (WP10) | Cards and charts are first needed in WP4 | Build the token preset and card components **in WP4**; WP10 keeps motion, empty states and polish |
| C8 | Five-tab shell implied in WP10 | WP0's outcome is "open → Cmd" | Five-tab **navigation skeleton in WP0**, mapping tabs to existing screens; later WPs fill each tab |

---

## 2. Decisions (taken; the implementing agent does not reopen them)

- **D1 — Local owner (WP0).** In the embedded flavour only, the bridge auto-creates the owner with an unusable random password (generated, hashed, never stored or shown) and mints a normal `SecSession` for it. The token goes Kotlin → `KeystoreTokenStore`. On a 401 the client re-mints through the bridge and retries once. There is no HTTP route that mints a session without credentials. If the owner has MFA enabled (an imported older install), the local session is refused (`mfa_enabled`) and the old sign-in form is shown as a fallback. Remote flavour: unchanged.
- **D2 — Old screens stay.** Every existing NavHost route stays registered. The bottom bar becomes `Cmd | Data | Lab | Graph | Improve`. The old screens (Quant Lab, Trading, Security, Workflows, Agents, Memory, Engineering, Market Intelligence, Idea Lab, Providers, Live) are reachable from tab sections and from a **More** sheet. Nothing is deleted.
- **D3 — One report path.** A new test bench orchestrates existing parts: `MarketDataEngine` resolve, `AcquisitionService`, `quality`, `bars.resample`, `ExperimentService` and the Phase 08 backtester. It writes one append-only, hashed `test report`. There is no second backtester, no second ladder and no "demo" engine.
- **D4 — Verdict is read, never computed.** Every test-bench report is `HISTORICAL ONLY` plus `NOT LIVE`. `PAPER ELIGIBLE` appears only when the Phase 13 ladder (`research/trading/eligibility.py` / `validation.py`) already has that strategy version at `paper_eligible` or above. The test bench never promotes.
- **D5 — Strategy is required for performance.** A test names a strategy: a Strategy DNA record, a Phase 08 spec, or a formalized Idea Lab candidate. Without one, the request produces a **data report** only (integrity, coverage, descriptive statistics, no PnL). No default strategy is invented.
- **D6 — Unified version (WP9).** The backend `APP_VERSION` equals the Android `versionName` from WP9 on, and `scripts/check_docs_consistency.py` fails CI if they differ.
- **D7 — Delivery cadence.** One commit and one checkpoint per WP (CP-045 … CP-055). There are four draft PRs: **A** WP0–WP1, **B** WP2–WP4, **C** WP5–WP8, **D** WP9–WP10. CI must be green before the next PR starts. Stop and report at each PR boundary.

---

## 3. Definition of done (applies to every WP)

1. Code and tests. Backend: `ruff check backend ai scripts research`, then `cd backend && pytest -q -rs` (full suite; record the exact line in CHECKPOINTS).
2. New routes: add an entry in `backend/app/security/route_policy.py` (pattern: `("POST", "/quant/focus/{symbol}/acquire"): R("authenticated", "research:write", ...)`). Regenerate with `python scripts/generate_security_matrix.py` and pass `--check`. `test_route_inventory_equals_the_policy_table` must pass.
3. Repository checks: `scripts/check_secrets.py`, `scripts/check_module_registry.py`, `scripts/check_docs_consistency.py`.
4. Android, when touched: `gradle :domain:test :core:network:test :data:test :feature:infinity:testDebugUnitTest :feature:command:testDebugUnitTest :feature:embedded:testDebugUnitTest :app:testRemoteDebugUnitTest :app:assembleRemoteDebug :app:compileEmbeddedDebugKotlin -x :embedded:installDebugPythonRequirements`. If the SDK is missing, write **NOT RUN** and why; CI builds both flavours.
5. Docs in the same commit: `CHECKPOINTS.md` (new CP section: changed, executed, CI run, NOT RUN, recovery), `docs/DEVELOPMENT_STATUS.md` (current-state table and a row), `KNOWN_ISSUES.md` section, `NEXT_ACTIONS.md` (must name the newest CP), `CHANGELOG.md`, `DEVELOPMENT_JOURNAL.md`, `docs/EXECUTION_JOURNAL.json` (task ids `MP1-WP0` … `MP1-WP10`, `latest_checkpoint`), `docs/MODULE_REGISTRY.md` when a status moves, plus the feature doc named in the WP.
6. Version: bump `versionCode`/`versionName` in `android/app/build.gradle.kts` in every PR that changes Android behaviour (PR A → 0.30.0/4, B → 0.31.0/5, C → 0.32.0/6, D → 0.33.0/7). `DEVELOPMENT_STATUS.md` must name it (the docs check enforces this).
7. Never: lower a gate or limit, register partial data, add an unprobed symbol, derive spread from candles, enable live, log a token or key.

---

## 4. Work packages

### WP0 — Embedded without login + five-tab skeleton (CP-045)

**Reuse:** `IdentityService.bootstrap_owner` / `login` session creation (`backend/app/security/identity.py:120,246`), `embedded.create_owner` and `has_owner`, `Bridge` (`backend/app/embedded.py:317`), `KeystoreTokenStore`, `TokenSource` / `AuthInterceptor` (`android/core/network/.../SecureHttp.kt`), `EmbeddedController`, `RuntimeGate` (`android/app/src/embedded/.../RuntimeGate.kt`).

**Backend**
- `identity.py`: add `bootstrap_local_owner()` (username `owner`; password = `secrets.token_urlsafe(48)` hashed and discarded; refused if any user exists) and `issue_local_session(user_id, device, client)`. The second shares the private session-creation code with `login` (extract `_new_session`; `login` behaviour unchanged). It refuses a non-owner, a disabled user, or an owner with `mfa_enabled` (`IdentityError("mfa_enabled", …, 409)`).
- `embedded.py`: `local_session(settings)` bootstraps if no user, mints the session, and audits `identity.bootstrap_local_owner` / `identity.local_session` (actor `embedded`). `Bridge.local_session(home) -> json` returns `{"ok", "token", "username", "expires_at"}` and never raises. Errors go through `_safe`; the token never reaches a log.
- Settings: no change (`auth_mode="enforced"`; the live flag still aborts startup).

**Android**
- `TokenSource`: add `fun refresh(): String? = null`. `AuthInterceptor`: on a 401 with a token, call `refresh()`; if a new token comes back, retry **once** with it; otherwise `onUnauthorized()` as today. The remote flavour returns null, so its behaviour is unchanged.
- Embedded `TokenSource` decorator over `KeystoreTokenStore` whose `refresh()` calls `bridge.localSession(home)` through `EmbeddedController`. Wire it in `ThanosApplication` per flavour: an `src/embedded` / `src/remote` provider with a Hilt `@Binds` or a flavour object.
- `EmbeddedController`: `ensureSession()` after a successful start. `EmbeddedUiState.ready` becomes `runtime.running && sessionReady`. The owner form disappears from the first-run path (keep `createOwner` for the MFA fallback only).
- `RuntimeGate`: when ready, show content at once (no "Open THANOS" press). While starting, show a "Backend starting" view (three slow dots, honouring reduced motion) and the error with Retry. Keys, export/import and resources move to a Settings route (reuse `EmbeddedSetupScreen` panels).
- `ThanosApp.kt`: bottom bar `Cmd | Data | Lab | Graph | Improve`, start destination `cmd`. Interim mapping: Cmd → `DashboardRoute` plus a focus chip and backend status; Data → Quant Lab Data/Focus sections; Lab → Quant Lab experiments plus Idea Lab; Graph → Infinity `GraphScreen`; Improve → Infinity Improvements tab. Add a "More" sheet listing every old route. `BuildConfig.LOCAL_OWNER` (true for embedded) hides the Security Center login form.

**Tests:** new `backend/tests/test_wp0_local_owner.py`:
- bootstrap creates exactly one owner and runs once;
- a minted token resolves to the owner principal;
- a request **without** a token is still 401 on loopback;
- MFA blocks the local session;
- no token appears in the logs (`caplog`);
- `THANOS_LIVE_TRADING_ENABLED=true` still aborts startup;
- `Bridge.local_session` returns JSON on every failure.

Android:
- `SecureHttpTest`: refresh-once and no infinite loop;
- `EmbeddedControllerTest`: ready after the session;
- Robolectric gate test: no "Sign in", "Username" or "Password" text in embedded;
- bottom bar test: five tabs, `cmd` start.

**Docs:** `docs/INFINITY_PHONE.md` (owner automatic; how the session works), `docs/SECURITY_POLICY.md` / `docs/PHASE14_SECURITY_ARCHITECTURE.md` (the local-owner paragraph).

**Done when:** the embedded app opens → backend running → Cmd, with no username or password anywhere, and an unauthenticated curl to `127.0.0.1:8765/api/v1/quant/status` is still 401.

### WP1 — Source ranker + acquire any registry instrument (CP-046)

**Reuse:**
- `MarketDataEngine.catalogue/resolve` (`research/quant/engine.py`);
- `_history_source` / `_feed_source` / `acquire_target` (`backend/app/api/v1/quant.py:1073–1160`);
- `AcquisitionService.create/resume/finalize` (chunks, checkpoints, backoff, `Retry-After`, never registers partial);
- provider `max_days` and `oldest_start`;
- `focus.require`, `focus._derivable`;
- `quality.coverage` (FX session calendar already in `expected_grid`);
- `crosscheck.compare_pair/compare_ecb`.

**New `research/quant/ranker.py`** (pure, no I/O): `rank(instrument, timeframe, start, end, needs, providers, live_tested) -> Plan`. The policy follows master plan §4.2, in order:
1. FX/metal with `spread`/`ticks` and window ≤ 31 d → `dukascopy_ticks`. With window > 31 d → `dukascopy` candles plus `spread: unavailable`, with an offered `tick_sample` (last ≤ 31 d) as a separate acquisition.
2. FX/metal otherwise → `dukascopy` (native M1, `resample_to=TF`).
3. Crypto → `binance`.
4. `kraken` only if `start ≥ provider.oldest_start(tf)`; label `window_limited` with the first bar.
5. `mt5_export` when configured.
6. ECB: never a price source; listed as `crosscheck_only` for supported pairs.

`Plan` holds:
- `chosen`, `native_timeframe`, `resample_to`;
- `acquisitions` (the range split by `max_days`);
- `reason`;
- `alternatives` (each with why not);
- `single_source` (only one price source can serve this instrument and TF), `single_source_reason`;
- `crosscheck_with` (second source or ECB that covers the window);
- `labels` (`spread_unavailable`, `window_limited`, `tick_sample`).

Windows: `1y | 6m | 30d | {from,to}`. The end clamps to the last settled bar (day for Dukascopy, hour otherwise).

**Wire (extend only):**
- `MarketDataEngine.resolve` orders candidates via `ranker` and adds `plan` and `single_source` keys (existing keys unchanged).
- `_history_source` becomes a thin wrapper over `ranker`.
- New `POST /quant/acquire-best` (`{instrument, timeframe, window, needs[], follow?}` → plan plus created or existing acquisitions and their workflow run ids; idempotent through the existing acquisition key). It obeys the focus exactly like other explicit requests.
- `GET /quant/acquire-best/status?ids=` aggregates: complete only when every acquisition is `completed` and registered; `partial` names the failed chunks and offers resume.

**Tests:** new `backend/tests/test_wp1_ranker.py` (table-driven):

| Request | Expected plan |
|---|---|
| XAUUSD M5 1y | dukascopy M1, resample M5, spread_unavailable, tick_sample offered |
| EURUSD M5 7d + spread | dukascopy_ticks |
| BTCUSDT M5 1y | binance, single_source true |
| USDCHF H1 1y | kraken refused for the window, reason names its first bar; no source → clear refusal |
| EURUSD | crosscheck_with kraken/ECB |
| any | ECB never chosen; unknown symbol 404 |

Route tests with an injected `client_factory`: 503 → resume path, partial never registered, focus refusal.

**Docs:** `docs/QUANT_LAB.md` §17 "Source ranker".

**Done when:** a request for any registry instrument returns a ranked plan with reasons, and acquisition starts with resume and provenance.

### WP2 — Test pipeline API + worker → immutable report (CP-047)

**Reuse:**
- `ExperimentService.create/start_run/step/finalize` (`research/quant/experiments.py`; kinds `single`, `out_of_sample`, `walk_forward`, `robustness`; BH/Holm, DSR, evidence labels; reproducibility);
- `research.discovery.bars.resample`;
- `DatasetStore` lineage;
- workflow registry pattern of `quant.acquire` (`backend/app/services/workflow_runtime.py`);
- Pillar 1 leases (jobs survive Android).

**New:**
- `research/quant/testbench.py`: `TestRequest` (`instrument, timeframe, window, strategy_ref?` where `strategy_ref` is `{dna_id | spec | idea_candidate_id}`, `risk_per_trade` within the existing (0, 0.05] bound, `assumptions {commission_rate, slippage, fixed_spread?}` each labelled, `depth: quick|full`).
- Stages: `resolve → acquire (wait) → quality → resample/register derived version → experiment(s) → report`. `quick` = `out_of_sample`; `full` = `walk_forward` + `out_of_sample` + `robustness`.
- A partial acquisition auto-resumes at most 3 times, honouring `Retry-After`. Then the test stops in state `data_partial` with a Resume CTA, and no report is written.
- `research/quant/report.py`: `build_report(...)` → canonical JSON. `report_hash = sha256(sorted JSON)`; `deterministic_hash` excludes timestamps (used by reproduce).
- Store: new table `quant_test_reports` (QuantBase: `id, request_hash, report_hash, deterministic_hash, created_at, instrument, timeframe, kind (data|strategy), verdict, origin (human|system), body JSON`). Write-once: a second write of the same id is refused. Add Alembic `0013_test_reports`. The SQLite stores get the table through `create_and_upgrade`.
- Update every head claim: `docs/DEVELOPMENT_STATUS.md` and `PROJECT_MEMORY.md` (the docs check reads these for "head is `…`"), plus the current lines in the README and `docs/RELEASE_READINESS.md`.
- Workflow `quant.test` (idempotent steps, Pending/poll like `quant.acquire`). Registered in `worker_capabilities`; declares no forbidden capability.
- Routes:
  - `POST /quant/tests` (202);
  - `GET /quant/tests`;
  - `GET /quant/tests/{id}` (stage, progress, state);
  - `GET /quant/tests/{id}/report`;
  - `GET /quant/tests/{id}/trades?offset&limit`;
  - `POST /quant/tests/{id}/reproduce`.

**Tests:** `backend/tests/test_wp2_testbench.py`:
- end to end with fixture bars through a fake provider → report with hash;
- the same request twice gives the same `deterministic_hash`, the second linked as a repeat;
- partial → `data_partial`, no report;
- report immutable;
- no strategy → `kind=data` with no PnL keys;
- verdict never `PAPER ELIGIBLE` without a ladder record;
- `test_schema_integrity` passes with the new table;
- the migration upgrades and downgrades on SQLite (and PostgreSQL where `THANOS_TEST_POSTGRES_URL` is set).

**Docs:** `docs/QUANT_LAB.md` §18 "Test bench and reports", `docs/API_CONTRACTS.md`.

### WP3 — Full metrics, blotter, cost and risk labels (CP-048)

**Reuse:** `backtest.metrics` (trades, total_return, sharpe, sortino, max_drawdown, profit_factor, win_rate, expectancy_r, max_consecutive_losses, exposure, VaR/CVaR), `Trade` (MAE/MFE), `research/trading/risk.evaluate(profile, intent, ctx)` with the immutable risk profile, `stats.bootstrap_ci` / `amqi_x.rigor.bootstrap`, `quality.coverage`, provenance rows, `crosscheck`.

**Changes (additive keys only):**
- `metrics(..., periods_per_year=None)` adds `gross_pnl, net_pnl, total_commission, spread_cost, avg_trade, avg_win, avg_loss, max_drawdown_duration_bars, time_in_market`.
- `Simulator` appends a note when the spread falls back to 0.

The report sections follow master plan §6:
- **data**: sources, `best_source_reason`, rows, gaps, session gaps (from `coverage`), quality state, lineage, raw hashes, `single_source` / `crosschecked` plus the crosscheck result when `crosscheck_with` covers the window;
- **performance**: all metrics, labelled "simulated";
- **risk**: risk per trade used; **limit hits** from replaying each simulated trade through `risk.evaluate` against the active profile (report-only, counts by limit; never relaxes);
- **costs**: `spread_source ∈ {measured, fixed_assumption, unavailable}`, commission and slippage as labelled assumptions, plus a red caveat when unavailable;
- **stress**: a bootstrap of the trade sequence → drawdown percentiles (report only; resolves "don't forget" #10).

**Tests:** new keys present and old keys equal to before (golden values from an existing fixture); annualisation default unchanged; limit-hit counts on a crafted losing streak; `unavailable` label when no spread column; crosscheck section present for EURUSD when a second dataset exists.

### WP4 — Charts, Result UI, Share PNG, tokens and cards (CP-049)

**Backend (report body, computed once on the server):** equity (≤ 500 points), underwater drawdown, a price window with entries and exits around ≤ 5 sample trades (≤ 300 bars), a return histogram (fixed bins), and a regime strip only if regime lanes exist for the dataset (otherwise the report says it is omitted and why).

**Android:**
- `core/design`: `InfinityColors.command()` preset with the master plan hex values (bg `#0B0E14`, surface `#12161F`, card `#1A2030`, border `#2A3344`, cyan `#3DE0FF`, gold `#D4AF37`, success `#3DDC97`, fail `#FF6B6B`, text `#E8EEF7`, muted `#8B97AB`), applied through `LocalInfinity`, so every existing Infinity screen adopts it. `ThanosTheme` (`core/design/Theme.kt`) maps the same values.
- `CommandDimens`: 16/12/24/16, radius 18, CTA 52 dp. Contrast checked against WCAG AA in a unit test.
- Components (new): `MetricCard`, `ResultCard`, `InstrumentCard`, `JobCard`, `EquityChart`, `DrawdownChart`, `PriceEntriesChart`, `Histogram`. Promote the private `EquityChart` / `CandleChart` from `QuantLabScreen.kt` into these; the old call sites call the new ones.
- Lab tab: test request form (instrument from `/quant/instruments`, TF, window, strategy picker over Strategy DNA, specs and Idea candidates, depth), a `JobCard` with live stage, and `ResultDetailScreen` in the master plan §6 section order.
- Robust and rejected cards have the same size, place and weight. `NOT LIVE` is always visible. Every number comes from the report DTO; the UI computes nothing.
- Share: render `ResultShareCard` offscreen (`rememberGraphicsLayer` → `toImageBitmap`) to `cacheDir/share/*.png`, then `FileProvider` (non-exported) and `ACTION_SEND image/png`. `FLAG_SECURE` stays. The card shows symbol, TF, window, verdict, NOT LIVE, max DD, win rate, trades, source plus `single_source`, the hash prefix, and "historical simulation".

**Tests:**
- Robolectric: DD and verdict shown; a rejected card has the same size as a robust one;
- NOT LIVE present; share-card text contains the hash and caveats;
- DTO mapper tests;
- `verify_apk.py` still accepts (the manifest provider is not exported).

**Done when:** master plan §1 acceptance table, rows 1–7, is visible for a completed test.

### WP5 — User hypotheses into the same ladder (CP-050)

**Reuse:** Idea Lab (`/infinity/ideas`, `…/hypotheses/{cid}/formalize`, proposals with human approval → `infinity.cycle`), `ideabuilder`.

**Gaps to build:**
- `POST /quant/tests` accepts `idea_candidate_id`, refusing with `formalize_first` unless the candidate is formalized to a Phase 08 spec;
- `origin=human` is carried into the report and its knowledge record;
- Lab tab "Test a hypothesis" entry: text → idea → candidates → formalize → test, with progress.

**Tests:** an unformalized candidate is refused; a formalized one gives a report with `origin=human`; a system cycle gives `origin=system`.

### WP6 — Autonomous programme + focus enforcement (CP-051)

**Reuse:** M25 `research/infinity/program.py` and `/infinity/programs`, M27 `focus` and `backend/app/services/focus_guard.py`, focus acquire with follow.

**Gaps to build:**
- `POST /infinity/programs` and programme schedules **require a focus** (409 `no_research_focus` with `cta: "set_focus"`). This is a deliberate change from M27 rule 5; document it in KNOWN_ISSUES.
- Cmd tab **Run** = one idempotent composite `POST /infinity/focus-run`: acquire-best (WP1), then feed follow (existing), then programme.
- A feed picker replaces the typed feed id (KNOWN_ISSUES M25 #4).
- Cmd shows Robust / Rejected / Running counts from stored records.

**Tests:** a programme without a focus is refused; the composite is idempotent; counts come from the store.

### WP7 — Knowledge graph API + Graph tab (CP-052)

**Reuse:** `research/infinity/graph.KnowledgeGraph` (`neighbourhood`, `search`, `contradictions`, `summary`), `KnowledgeStore`, `GraphScreen.kt`.

**New:**
- `GET /infinity/graph?filter=robust|rejected|user|system&limit≤300`: nodes (id, kind, label, verdict, origin) and edges (relation), deterministic order, contradictions included.
- A finished test report writes an append-only `test_report` knowledge record linked to its strategy or hypothesis.
- Graph tab: filter chips on the existing `GraphScreen`.

**Tests:** filter semantics, cap, test-report nodes linked, contradictions present.

### WP8 — Improve loop (CP-053)

**Reuse:** negative knowledge (AMQI X knowledge store), Strategy DNA mutation and crossover only from `robust_under_stress` parents (M15 gate), M16 proposals (`/improvements`, the system never applies).

**New:**
- A failed test or rejected record writes a negative-knowledge entry with its reasons (when not already present).
- `GET /infinity/improve/summary` (read-only: failures with reasons, negative knowledge, eligible parents (honestly empty when none), open M16 proposals).
- Improve tab with a permanent NOT LIVE banner. "Mutate" is disabled with the gate reason when there is no robust parent.

**Tests:** failures are listed; mutation is refused for a non-robust parent (reuse the M15 gate test); no endpoint applies a patch.

### WP9 — Phone polish (CP-054)

**Reuse:** CP-038 Providers screen (key → Discover → Select), `RateLimitRetry.kt`, CP-044 export/import panel, `EmbeddedController` status.

**Build:**
- Top-bar status chip: cyan = running, gold = starting, red = failed plus reason ("Backend not answering").
- "No models available" → a single CTA chain.
- Rate-limit messages always name the provider and the `Retry-After`; one shake per badge.
- Settings: Export/Import, provider keys, About (app and backend version, D6).
- Offline and empty states with one next action.
- Accessibility: chart summaries for TalkBack, 48 dp targets, font scale.
- D6: version equality check added to `check_docs_consistency.py`.

R8 / keep rules: attempt only behind the emulator smoke test; otherwise R8 stays off and is recorded. LICENSE: **owner's choice**; do not add one.

**Tests:** chip states, rate-limit text, version-equality check test, Settings panels.

### WP10 — Motion, empty states, onboarding, docs, CI (CP-055)

- `CommandMotion`: tab fade plus 8–12 dp slide at 200 ms FastOutSlowIn; card rise 12 dp; determinate progress plus a low-alpha cyan pulse; one-shot equity draw at 500 ms; badge scale 0.92→1; one rate-limit shake; graph settle with edge fade. All off under `rememberReducedMotion()`; no endless glow.
- Optional onboarding (Focus → Data → one test), skippable, flag in prefs.
- Final docs sweep: README current state, `docs/INFINITY_PHONE.md`, `docs/QUANT_LAB.md`, `docs/RELEASE_READINESS.md` (re-score criteria), `docs/MODULE_REGISTRY.md`.
- CI green: backend-tests, security-scan, secret-scan, compose-config, android-jvm, android-assemble, android-embedded.

---

## 5. Master plan §11 acceptance → concrete checks

| # | Criterion | Check (agent) | Owner part |
|---|---|---|---|
| 1 | No login | WP0 tests; unauthenticated curl still 401 | Real phone open → Cmd |
| 2 | Any instrument | WP1 ranker table; real run: BTCUSDT M5 1y (Binance), EURUSD and XAUUSD M5 1y (Dukascopy; may end `partial` → resume; recorded honestly) → WP2 reports with hashes in the CP | — |
| 3 | Honesty | DD and fail visible (WP4 tests), `spread_source`, `single_source`, NOT LIVE always | — |
| 4 | Visual | equity, DD, share PNG (WP4), graph (WP7) | View on phone |
| 5 | Old work kept | full backend suite plus all Android tests green; no route removed (`route_policy` diff only adds) | — |
| 6 | Mobile | export/import in Settings, backend status, models CTA (WP9) | 24 h run, import on phone |
| 7 | Money | `THANOS_LIVE_TRADING_ENABLED=true` aborts; no order path added (grep of the diff) | — |
| 8 | CI | 7/7 jobs green on each PR | Dispatch `android-release` with secrets |

## 6. Verification (end to end, in the container)

1. `ruff check backend ai scripts research && cd backend && pytest -q -rs` (with `THANOS_TEST_POSTGRES_URL` when PostgreSQL is available).
2. Embedded smoke on Linux:
   - in a temp home, `Bridge().start(home, 8765)`, then `Bridge().local_session(home)`;
   - `curl -H "Authorization: Bearer …" -X POST 127.0.0.1:8765/api/v1/quant/tests` with `{"instrument":"BTCUSDT","timeframe":"M5","window":"1y","strategy_ref":{…}}`;
   - poll `GET /quant/tests/{id}` until done, then `GET …/report` and check the hash, sections and verdict;
   - check that `curl` without a token gets 401.
3. The same for EURUSD and XAUUSD M5 1y (Dukascopy). Record `partial` and resume passes exactly as observed.
4. Android: the Gradle line in §3; Robolectric screens for each tab; `verify_apk.py` in CI.
5. Write NOT RUN for anything not executed (real phone, MT5, live provider, Docker gate).

## 7. Out of scope (unchanged)

Live orders; lowering gates; auto-applying patches (M16); unprobed symbols; synthetic ticks or spreads; a second "demo" engine; Phase 15 (needs its own prompt).

---

## 8. Execution prompt (replaces master plan §13; paste to the implementing agent)

```
# THANOS AI — Master plan v1.0 execution (THANOS Command)
Repo: hamahasan441-png/ThanosAi. Start from the git tree (CP-044 or later). Do not recreate the repository.

Read first, in order:
AGENTS.md, PROJECT_MEMORY.md, docs/DEVELOPMENT_STATUS.md, docs/MASTER_PLAN_V1_EXECUTION.md (THE PLAN),
docs/MASTER_PLAN_V1.md (owner's original, Sorani), KNOWN_ISSUES.md, NEXT_ACTIONS.md, docs/NEXT_ACTIONS.md,
docs/EXECUTION_JOURNAL.json, docs/MASTER_AUDIT_2026.md, docs/RELEASE_READINESS.md, docs/INFINITY_PHONE.md,
docs/QUANT_LAB.md, docs/TRADING.md, docs/INFINITY_STRATEGY_DNA.md, docs/INFINITY_SELF_IMPROVEMENT.md,
docs/SECURITY_POLICY.md, docs/MODULE_REGISTRY.md.

Execute docs/MASTER_PLAN_V1_EXECUTION.md exactly:
- Its §1 corrections and §2 decisions (D1–D7) are settled. Do not reopen them.
- Work packages in order WP0 → WP10. One commit and one checkpoint per WP (CP-045 … CP-055).
- Every WP meets the §3 definition of done (tests, route policy and security matrix, repository checks,
  Android build line or an honest NOT RUN, docs and execution journal, version bump per PR).
- Draft PRs: A = WP0–WP1, B = WP2–WP4, C = WP5–WP8, D = WP9–WP10. Push, open the draft PR, wait for CI 7/7 green,
  record the run in CHECKPOINTS, then stop and report to the owner before starting the next PR.

Hard rules (never break):
1. Live trading stays hard-disabled; THANOS_LIVE_TRADING_ENABLED=true must still abort startup. Add no order path.
2. Embedded: no login screen, no username or password (D1: owner auto-created; session minted in-process through
   the Chaquopy bridge; HTTP on 127.0.0.1 stays authenticated). Do not add auth_mode values and do not weaken the
   settings validator. Remote keeps its sign-in.
3. Extend only. Do not delete or replace working modules or routes. Reuse the functions named in the plan.
   Do not lower any gate (purged CV, holdout budget, BH, adversarial, M9/M15) or any risk limit.
4. Every number on screen comes from a stored immutable report. Good and bad results get equal visibility.
   Never invent profits, spreads, fills or data.
5. No instrument without a successful probe. Never register a partial acquisition as complete. Never derive
   spreads from candles; label costs measured, fixed_assumption or unavailable.
6. Verdict: HISTORICAL ONLY or PAPER ELIGIBLE (read from the Phase 13 ladder only) plus NOT LIVE, always.
7. A check that did not run is NOT RUN, never passed. No secret, token or key in source, logs or BuildConfig.

Out of scope: live orders; lowering gates; auto-applying patches (M16); unprobed symbols; synthetic
ticks or spreads; a second "demo" engine; Phase 15; choosing a LICENSE (the owner's choice).

Start now with WP0 (§4 of the plan), then WP1, then open draft PR A.
```

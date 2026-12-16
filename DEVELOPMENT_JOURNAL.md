# Development journal

## 2026-12-16 — Master Plan v1.0 WP1–WP10 (CP-046 … CP-055)

- **Extended the existing engine instead of duplicating it.** The test bench (`research/quant/testbench.py`) calls the existing `MarketDataEngine`/ranker, `AcquisitionService`, `DatasetStore`, quality view and Phase 08 `run_backtest`; it adds no second backtester. The report (`research/quant/report.py`) replays simulated trades through `research.trading.risk.evaluate` and reads the verdict from the Phase 13 ladder only (`HISTORICAL ONLY` unless a ladder record says paper eligible; always `NOT LIVE`).
- **Two hashes, one immutable row.** `report_hash` covers the canonical body including timestamps; `deterministic_hash` strips timestamps, so `POST /quant/tests/{id}/reproduce` rebuilds the rule on the stored dataset and matches the deterministic hash. A second report for one test is refused by the store. Knowledge records dedupe on deterministic hash, so an identical re-test writes no duplicate.
- **WP5/WP6/WP7/WP8 are wiring, not new engines.** Strategy DNA resolves from the existing M15 payload plus Phase 08 `strategy(version)`; Idea candidates must be formalized and carry a Phase 08 spec; programmes now always need a focus (a deliberate M27 rule 5 change); the graph filters existing knowledge records; the Improve loop writes `test_report` records and negative knowledge and reports M15-gated eligibility and M16 proposals without applying anything.
- **D6 version equality:** app 0.33.0 / versionCode 7 and backend `APP_VERSION` 0.33.0, checked by `scripts/check_docs_consistency.py`. Migration head `0013_test_reports`; security matrix regenerated with 426 entries.
- **Executed here:** focused backend tests (`test_master_plan_v1.py`: 10 passed; WP0/WP1/M27/security: 50 passed) on Python 3.12 in `.venv`, SQLite only, mock HTTP transport. Earlier full backend suite on the combined working tree (Python 3.12 `.venv`, SQLite only): `885 passed, 4 failed, 16 skipped in 772.99s`; the 4 failures were stale route-count/focus assertions (m10, m20, two m25 API tests), fixed and re-run (`4 passed`). Full suite was not rerun after rebasing onto PR #55 WP0. `ruff check backend ai scripts research` clean; docs consistency, security matrix `--check` (426 entries), secret scan, module registry and Android structure checks passed.
- **NOT RUN here:** Android Gradle compile/JVM/Robolectric tests (no Android SDK/Gradle/JDK), a real phone, Docker sandbox, PostgreSQL, Redis, MT5, live providers. No secret, token or key was written to source, logs or BuildConfig.

## 2026-12-13 — Master plan v1 WP0: embedded without login + five-tab skeleton (CP-045)

- **"No login" was made by adding a session, not by taking authentication away.** The master plan floated disabling auth on loopback. The embedded docstring already warns that other apps on the phone can reach `127.0.0.1`, and AGENTS.md forbids weakening the validator. So the backend signs the sole owner in **in process**: `bootstrap_local_owner` creates the owner with a random, discarded password and `issue_local_session` mints a normal session. `auth_mode` stays `enforced`, no HTTP route mints a session without credentials, and an unauthenticated loopback call is still 401 (a backend test asserts it).
- **`login` was not duplicated.** The session-creation code was extracted into a private `_new_session`; `login` and `issue_local_session` both call it, so the local session is identical to a password one and `login`'s behaviour is unchanged.
- **The token never touches a log.** `Bridge.local_session` returns it once as JSON and the Kotlin `LocalSessionReply.toString()` redacts it (`hasToken=…`); a `caplog` test checks no record contains it. On a 401 the client re-mints once through the bridge and retries (`TokenSource.refresh` + `AuthInterceptor`), bounded so it cannot loop.
- **Two-factor and multi-account owners keep the password path.** An imported install can have MFA or more than one account; `issue_local_session` refuses those (`mfa_enabled` / `not_single_owner`) and the app falls back to the in-app Security Center sign-in. The in-process path never bypasses MFA.
- **Nothing was deleted for the five tabs.** `ThanosApp` now shows `Cmd | Data | Lab | Graph | Improve`, but every pre-WP0 NavHost route stays registered and is reachable from a **More** sheet; provider keys and export/import moved from the first-run gate into the app's Settings route. A plain unit test pins the five tabs, the start destination and that More covers the old screens.
- **Android NOT RUN here (no SDK); CI builds both flavours.** Backend ruff clean and `test_wp0_local_owner.py` (7) pass locally.

## 2026-12-12 — Pillar 1: surviving Android, export and import (CP-044)

- **The engine already knew how to recover; it was just slow on a phone.** Leases expire after 60 s and reconcile runs every 15 s, so a resumed phone sat idle for up to 75 s, and the lease-lost path was only reached by the next worker's reconcile. A new process knows for certain that every lease in the database belongs to a process that is gone, so it hands them back at once through the same `_lease_lost` path. No new retry rule was invented: idempotent steps retry, the others still wait for review.
- **Proved with a real kill.** The recovery test starts the embedded backend in a child process, waits until a slow idempotent step is leased, sends `SIGKILL`, and starts a new backend on the same files: the step runs again as attempt 2 well under the lease time.
- **Export is a whole-directory snapshot, not a database dump.** Copying a live SQLite file can tear it; the export stops the backend and uses the SQLite backup API, and skips `-wal`/`-shm` files. Restoring a dump per store would have been a second persistence path.
- **The format resists the attacks a file on shared storage meets.** Chunk nonces bind position and the last chunk, so reordering, truncation and appended data fail authentication; tar members are checked against a manifest and must stay under `data/`; nothing is swapped in until every file verified. The old data is moved aside, never deleted.
- **Provider keys stay behind on purpose.** They are sealed by the Android Keystore; exporting them would mean decrypting them into a file.
- **Gradle here needed help:** JDK 17 for the toolchain and Google's Maven Central mirror via a local, uncommitted init script, because Maven Central answered 429 for Robolectric. Nothing in the build files changed for this.

## 2026-12-12 — Master audit and release hardening (CP-043)

- **The baseline in the prompt was one merge behind.** It named `08733e07` / CP-041; `main` was at `652ead0` / CP-042. The tree was taken as the truth, as the prompt itself asked.
- **The worst defect was a future one.** The phone builds each database from the ORM models with `create_all`, which never adds a column to an existing table. Only the quant store had an additive upgrade, and nothing tested it. No column has been added to the other six stores since M18, so no installed phone is broken today; the first such change would have broken every existing phone database on its first query. The fix is one shared helper that adds only nullable columns and refuses anything else, so a non-additive change cannot be applied silently on a device.
- **Two schemas, one truth.** Servers get Alembic's schema and phones get the models'. Nothing compared them. Measuring showed they agree on every table, column and nullability (only String/Text and index-vs-constraint spellings differ), so the new test locks in agreement instead of fixing drift.
- **The requested lifecycle already existed.** The prompt's DISCOVERED → … → APPROVED_FOR_MANUAL_REVIEW is the Phase 13 ladder under other names, and the project forbids a second ladder. The audit maps the names instead of adding a parallel state machine that would look like progress.
- **Stale docs were the cheapest risk to remove.** Two files said the migration head was `0009_security` and the README still opened with "Phase 01 is the foundation only". A script now checks the facts that can be read from the tree, so the next stale claim fails CI.
- **pip-audit noise.** The container's own setuptools, wheel and soupsieve were flagged; the backend's dependency closure in a clean venv had no known vulnerability. CI already audits a clean runner.
- **What could not be done here:** no Android SDK, no Docker daemon, no phone, no MT5 terminal, no provider key. Each is a named blocker, not a pass.

## 2026-12-12 — THANOS M28: signed release APK 0.28.0 (CP-042)

- **Why a release key matters on a phone with no computer.** A debug key changes per build machine, and Android refuses an update signed by another key; the only way out is to uninstall, which deletes the owner, keys and research. One release key, kept by the owner, lets every later version install over the last one. The smoke test checked exactly that: a rebuilt APK installed over the running one kept the owner, the session and the targets.
- **The key never touches the repository.** It is read from environment variables or an ignored properties file; without them the build is unsigned rather than signed with something guessable. The certificate subject is neutral ("CN=THANOS AI, O=THANOS"); a first key with a guessed country code was discarded before anything was signed with it.
- **CI cannot hand out the APK.** The repository is public, and an artifact there is downloadable by any signed-in GitHub user. The owner asked for the APK to go to them only, so the CI job proves the release build signs and stops there.
- **The smoke test found a real bug.** After signing in, Quant Lab still said "unauthenticated", although every request now succeeded: the load before sign-in had written that message, and a clean load kept whatever message was there. JVM tests could not see it, because they never sign in halfway through a session.
- **What the emulator could not show.** It has no internet in this environment, so the target acquisition failed; the phone backend reported it as a failure and registered nothing. Data acquisition on a phone is therefore still not run, and the report says so.

## 2026-12-12 — THANOS Infinity M27: research focus, Kraken and the cross-source check (CP-041)

- **The user's correction shaped the design.** The first plan made the target a list of pairs. The user rejected it: the app should let them pick a pair *and a timeframe*, and the rest follows. A target is therefore (instrument, timeframe), and `GET /quant/focus/options` offers only the timeframes that some source actually serves for that pair.
- **What "serves" means.** A dataset serves a target when it is the same instrument and its timeframe divides the target's. M1 data serves an H1 target, because research resamples it; H4 data does not. Without this rule a target of EURUSD H1 would refuse the Dukascopy minute history it was built from.
- **Nothing autonomous on everything.** Before M27 an autonomous scan with an empty `include` took every stored dataset. Now it needs a focus. Explicit single requests with no focus behave as before, so existing work and tests are unchanged. Context reads (`cross_sources`, the other series of a multi-market comparison) may still name other instruments; they are inputs, not research targets.
- **Free sources, checked honestly.** Of the sources probed, only Kraken's public OHLC and the ECB reference rates answered without a key (Stooq returned nothing, FXCM's archive 404; Yahoo, HistData, TrueFX and Alpha Vantage were excluded for terms, form tokens, logins or keys). Kraken serves only its last 720 bars, so it is a recent window, not a history; that limit is refused with a reason rather than papered over.
- **A source can be wrong for one pair.** Kraken EURUSD sat a median 6.6 bp from the ECB fixing, inside the bar's range every day. Kraken USDJPY sat 96 bp away and was inside the range on only 8 % of days: 286 of its 701 hourly bars had no trade. The mapping was removed instead of shipping a source that would mislead research.
- **The probe was not forced.** Dukascopy answered 503 for much of the afternoon. The probe paced itself and backed off; it did not retry harder or disguise itself. NZDUSD, the Dukascopy mappings for the three new pairs, and the six index CFDs therefore wait for a probe that completes, and are listed in KNOWN_ISSUES.
- **The security matrix became generated.** Five more routes would have meant hand-editing three tables again. `scripts/generate_security_matrix.py` reproduced the existing document exactly before it was trusted, and CI now fails when the document and the policy disagree.

## 2026-12-12 — THANOS Infinity M26: market views and navigation on Android (CP-040)

- **Only what the backend computed.** Every number in a gauge or line comes from a route response; the app scales it for drawing and nothing more.
  - A null z has no marker. A gauge with no marker reads as "not measured"; a marker at zero would read as "measured, ordinary".
  - The price line needs at least two finite closes, or it is not drawn.
- **Results are tagged with their dataset.** The Live view shows results for the feed's newest snapshot. Regimes and physics are computed on request, so a result could belong to another dataset picked elsewhere in Quant Lab. Each result therefore carries the label of the dataset it was computed for, and the Live view draws it only when that label matches.
- **The chart route does not cut the holdout.** `/intelligence/chart` with no families and no outcomes returns bars only, at most 3,000. The view asks for the last 500 rows of the snapshot. It is a picture of prices, not a research input, and it reads no holdout registry.
- **Lint caught a crash.** `URLEncoder.encode(String, Charset)` exists only from API 33. The JVM route test passed with it, but on a phone with Android 8–12 the home links would have thrown. The `"UTF-8"` overload works on every level. Lint is the check that knows the minSdk, which is why it runs before every commit.
- **Release moved last.** The user then asked for every major pair, gold, silver and indices from several free sources, with a target pair and timeframe chosen in the app (M27). Signing an APK before that would ship a build without it, so the release is now M28.

## 2026-12-12 — THANOS Infinity M25: autonomous research programmes (CP-039)

- **Pre-registration is the point.** A programme writes its candidates, the research end and the holdout start before the later bars are in the store. The holdout registry then refuses any holdout that a record already read, so the order cannot be faked afterwards.
- **One holdout at a time.** A round is blocked while another active holdout covers the feed's data, and a new round waits for a person to retire the last one. A programme therefore does not run unattended for many rounds. That is deliberate: retiring a holdout is a human decision (M20).
- **Driven by the feed, not by a timer.** The programme creates a workflow subscription on its feed's `quant.feed.snapshot` events. Pausing or stopping the programme pauses or disables that subscription. A step in progress holds a per-programme lock, so two snapshots arriving together cannot start the same round twice.
- **The real run used a clock.** Waiting weeks for 500 new hourly bars was not possible in one session. The feed's clock therefore started on 2026-09-15 and was then set to real time. The later bars are historical Binance data, but they were fetched only after the pre-registration record existed. Both times are in the evidence. A programme left on a live feed waits for bars that do not exist yet.
- **What held.** The candidate that survived describes the bar range, not price direction. A range that is large relative to ATR is followed by a smaller one; this is volatility mean reversion, a known stylised fact. The information relation was magnitude-only (`rejected_directional`), and the transfer-entropy relation failed the holdout.
- **The Live charts were not built.** The plan put a price stream, a regime band and physics gauges on the Live screen in M25. The routes that compute them exist (`/intelligence/chart`, `/intelligence/regimes/timeline`, `/infinity/physics/profile`), but the screen does not draw them yet. They move to M26 and are not claimed here.

## 2026-12-12 — Keyless web search, changeable provider models and HTTP 429 handling (CP-038)

- **Why now.** The user has no Brave key, no server and no PC, only provider keys on the phone. That exposed three real gaps:
  - search on the phone was never configured;
  - no AI model was ever registered on the phone, because the phone passes keys only and `build_runtime` registers models from `THANOS_*_MODELS` lists alone;
  - a provider's 429 surfaced as a 502 with no wait.
  The OpenAI key on the phone was also dead: OpenAI has no default base URL.
- **Free search that says what it is.** DuckDuckGo's HTML page, Wikipedia and OpenAlex need no key, and each covers different ground: the web, encyclopedic pages, papers. They are tried in order, and the answer names the provider that gave it.
  - DuckDuckGo sometimes answers with a human check. That is reported as `search_blocked` and the next provider answers.
  - THANOS does not rotate User-Agents or try to pass the check. An earlier probe that cycled User-Agents was refused by this session's own guard, and that was the right call.
- **Live outcomes vary.** From this container DuckDuckGo gave real hits once and a human check once, Wikipedia gave 429 (a shared cloud address), and OpenAlex answered. The router exists for exactly this. A phone's own address will fare differently, and that was not tested.
- **Model choice instead of model lists.**
  - The owner's chosen list replaces the settings list for that provider. A key alone lets discovery run, and nothing routes until a model is chosen.
  - Ids are validated, not checked against the provider: discovery shows what is real, and a probe tests it.
  - Changing the list needs `agents:configure` (owner and administrator), which the RBAC table already described as "change an agent's model strategy". A new permission was not added.
- **Rate limits: wait as asked, and do not call early.**
  - Gemini puts the wait in the body (`RetryInfo`), OpenAI in reset headers, Anthropic in reset timestamps. All of them are read; only the one wait field is taken from a body.
  - Calling a limited provider again before its wait only earns another 429, so the gateway refuses with 429 and `Retry-After` until the cooldown ends.
  - OpenAI's `insufficient_quota` arrives as a 429 but is a billing state, so it is no longer retried.
- **Android retries only what is safe to repeat.** That means GET, HEAD and OPTIONS, plus calls THANOS's limiter refused before doing anything. A chat call refused because the provider is cooling down is not retried: the screen shows the wait.
- **A stale table found.** Regenerating the security matrix showed that its "By area" counts had not changed since M11. It is now generated with the route table.

## 2026-12-11 — THANOS Infinity M24: tick replay, measured costs and strategy conditions (CP-037)

- **Replay what was stored, and prove it.** The M19 tick provider kept every raw hourly file in the content-addressed store, so replay needs no download. Before a replay, the quotes are rebuilt into minute bars with the same function that built the dataset. If one bar differs, the replay is refused. On real EURUSD all 7,053 bars matched.
- **No intrabar guess.** The Phase 08 bar backtester must assume the stop came first when a bar touches both. Quote by quote, the order is known. A stop fills at the quote that crossed it, so a gap shows up as overshoot (median 0.65 points on the real run).
- **Reuse, not a second engine.** Signals, sizing and exits are the Phase 08 ones; the entry is Phase 13's `simulator.fill_quote`. The replay adds only the quote walk. The same rule also runs through the bar backtester, and the two are matched per trade: 57 of 65 matched, median entry difference 0 points.
- **The Infinity boundary held.** Infinity code may not import `research.trading` (a tested rule), so the replay lives in `research/trading` and the per-bar series in `research/discovery`. Strategy DNA reads both through the Phase 08 spec.
- **Order of refusals matters.** A replay on a Binance dataset first answered "unknown instrument" (404). The tick-provenance check now runs first, so it answers `not_tick_data` (409), which says what is wrong.
- **Costs measured where they can be.** Only Dukascopy tick datasets carry a spread. Measured costs on any other dataset are refused, not estimated. On H1 crypto bars Roll and Corwin–Schultz are not spreads (M23), so they are not used as costs. Latency drift is reported as what it is: mid movement during the latency, not broker slippage.
- **The M23 check, finished.** On five days of EURUSD minute bars Corwin–Schultz got the level of the spread right and Roll overstated it. Neither tracked how the spread changed between days. That is now in the record instead of the warning alone.
- **Context filters are hypotheses.** The Kyle result is contemporaneous. Filtering the next bar by this bar's flow is a new claim that the Phase 08 ladder must test. A filter also needs an `out_of_sample_supported` record on the same instrument and timeframe, and it cannot open the M9 gate.
- **Real DNA run not possible.** No real record passes the M15 gate, and the robust M9 findings are on datasets without a spread column. This is recorded as NOT RUN with the reason. It was not replaced by a synthetic run presented as real.
- **GitHub sources.** None were needed: the replay is built from the Phase 08 and Phase 13 code already here. backtesting.py (AGPL) and vectorbt (Commons Clause) were not used.

## 2026-12-11 — THANOS Infinity M23: liquidity, order flow and regimes (CP-036)

- **Flow first, because it was already stored.** M20 kept Binance's taker-buy volume, so Kyle's λ could be tested on real signed flow instead of an estimate. Bulk-volume classification is used only when flow is absent, and its output says it is an estimate.
- **Every estimator against a known answer.** A planted impact recovers λ, and the Newey–West errors widen when the residuals are autocorrelated. Roll and Corwin–Schultz recover a known bounce spread. VPIN is 1 for one-sided flow and 0 for balanced flow. PELT equals exhaustive optimal partitioning on random series. BOCPD is causal: no change it reports uses later bars.
- **The drift template had to reject what is not drift.**
  - On raw returns, volatility clustering looks like drift changes. Scaling by a causal EWMA volatility fixed that for GARCH.
  - A Gaussian AR(1) still gave a false positive in 1 of 2 seeds, so the returns are also prewhitened with an AR(1). After that, 0/20 for both.
  - Variance breaks are not claimed as a template: GARCH data have them by construction.
- **Question kinds.** `drift_regimes` costs a PELT run per null, so it belongs to its own `structural_break` kind. A cycle asked only for `template` never runs it, and the runtime refuses a template whose kind the request did not choose.
- **Holdouts on every new read path.** The two new routes are descriptive, but they would otherwise show holdout bars. `holdout_view.research_rows` cuts every request at the first active holdout. An omitted `start` reads the latest research rows the cap allows, not the oldest.
- **Pre-declared, per round.** A cycle asks questions about its first dataset only, so BTC and ETH were separate rounds, each with its own pre-declaration file written before its holdout was read.
  - Kyle's λ held on both forward holdouts. On ETH, with the research coefficients fixed, R² fell from 0.31 to 0.07: the sign and existence carried over, the size per unit of flow did not.
  - It is the contemporaneous price impact, a positive control, not a forecast. Drift regimes were rejected on both.
- **Dukascopy is slow.** One hourly tick file per request, with frequent HTTP 503s (13–90 s per file, sometimes far longer), made a five-day EURUSD range take hours. The tick dataset is descriptive only. The raw files it stores are what M24's tick replay reads.
- **GitHub sources.** ruptures (BSD-2) and changepy (MIT) for PELT; Adams and MacKay's BOCPD and its ports. Nothing was copied, and no dependency was added.

## 2026-12-11 — THANOS Infinity M22: symbolic regression and law validation (CP-035)

- **Why a second verifier.** M9 rebuilds an equation and refits it; a template's claim (multifractality, BDS dependence, an Omori decay, a tail exponent) is not one equation, so M9 cannot replay it. The template verifier reuses M9's step protocol, holdout registry, version substitution and report shape, so nothing is duplicated except the stages that have to differ.
- **The holdout test fixes everything first.** Thresholds, the level step, the side of H and the coefficients come from the research result. Only the statistic and its null are computed on the holdout. Otherwise the holdout would refit the claim, and a pass would mean little.
- **Honest ceiling.** There is no stress suite and no cost model for template records, so the best verdict is `out_of_sample_supported`, never `robust_under_stress`. The M15 gate stays closed to them.
- **Bug caught while testing reproduction.** A reproduced run gave `not_reproduced`, because the holdout stage of the second run was served from its access record and had another status string. The result hash now treats a served query as the original evaluation, as M9's `_hashable` already did.
- **Bug caught by the first real GP-2 run.** In `a + b·(c − logret)` the constant c is not identifiable: the intercept absorbs it. Levenberg–Marquardt moved c from −0.502 to −1988.9 for a training-MSE gain of 3e-19, and the score then preferred that member to the plain `logret`. A minimum relative gain of 1e-6 now applies to the front and to refinements. A test reproduces the drift (seed 6 is accepted without the threshold). The run was repeated, and the equation is now `logret`, rejected by its null as before.
- **Pre-declared, then read.** The four M21 physics records were listed with the verifier version and configuration before any holdout was read. All four held on 23 months of later data. They are known stylised facts, so they count as positive controls for the templates and the verifier, not as discoveries.
- **GitHub sources.** PySR and SymbolicRegression.jl (Apache-2.0) for the front and the score. Nothing was copied, and no dependency was added; the phone has numpy and no scipy.

## 2026-12-11 — THANOS Infinity M21: market physics (CP-034)

- **Estimators against known answers first.** Each estimator was run on a system whose answer is known before it was used on market data: the logistic map, the Hénon map, white noise, a random walk, fractional Gaussian noise and ARCH. The Lyapunov step reproduced ln 2 to three decimals. A white-noise check showed that Rosenstein's λ₁ is positive on noise too (0.52, more than Hénon's 0.41). So λ₁ became a necessary condition only, and the chaos test moved to D2 saturation and an IAAFT null.
- **Power measured, not assumed.** Ten seeds per scenario.
  - BDS on GARCH reached 7 of 10 at 1,000 returns, so the segment grew to 1,500 (10 of 10).
  - MF-DFA against IAAFT on 2,048 returns had power 0.6. The template now follows Kantelhardt et al.: shuffled and phase-randomised nulls, up to 16,384 returns, at least 10,000 bars. Power reached 0.8 at 20,000 bars.
  - That seed-dependent template is tested over ten seeds in its own test, not in the two-seed M14 sweep.
- **A data artifact caught by the first real run.** EURUSD M1 gave an MF-DFA width of 4.2 and no correlation dimension. The cause was 31.1% exactly-zero returns from Dukascopy's weekend filler bars. The templates now refuse such series with the share and the longest run as the reason. The real run was repeated in a fresh store, and the first pass is kept with the run's files. It also means the CP-026 EURUSD M1 template results were computed on those bars; that is recorded as a follow-up, not silently corrected.
- **Results read as they are.** Multifractality and nonlinear dependence on BTC and ETH H1 are known stylised facts. They count as positive controls on real data. Chaos and the entropy deficit were rejected, and that is reported as a rejection.
- **The profile is descriptive.** It reads research rows only, records nothing, and says that it is not a test. The pre-specified templates are the tests.
- **GitHub sources.** nolds (MIT) and statsmodels' `bds` (BSD-3) were read as algorithm references. Nothing was copied, and no dependency was added.

## 2026-12-11 — THANOS Infinity M20: universal data engine I and forward validation (CP-033)

- **Why this milestone first.** The user asked, in Sorani, for thirteen capabilities, a search of GitHub sources to make them simpler, and a release APK. The user approved a seven-milestone plan, M20–M26. M20 comes first because every later result (physics, laws, flow, strategies) needs data no run has read: the CP-021 holdout had been read by eight configurations per instrument.
- **GitHub sources.** These are algorithm references only: nolds, ruptures and changepy, BOCPD ports, PySR. The phone runtime has numpy 1.26 and no scipy, so nothing found becomes a dependency. AGPL and Commons Clause code is not used.
- **Extension instead of a new dataset.** A feed can continue a stored version, so a forward holdout sits on the same series as the research rows. The verifier's version-substitution rule then holds: the candidate's own version is a prefix.
  - Every snapshot is checked against its parent column by column, NaN for NaN.
  - A source that returns a row inside the base is refused (`snapshot_prefix_broken`) instead of silently changing history.
- **Holdouts can now be retired, on purpose and on the record.** Before M20, a holdout could only be invalidated (contaminated) or kept. Retirement keeps the access history and frees the rows for research.
  - The verifier now refuses a holdout when an earlier active one exists. The named holdout runs to the end of its version, so it would read the earlier one.
  - The first design trimmed fit rows instead. It was changed when that read was found during review.
- **Bug found in the real run.** The first verification pass rejected all 16 candidates with "data integrity failed: gaps". The holdout itself supported all 16.
  - The cause was the version-prefix check: the extension carries taker-buy volume (NaN on the base rows), and that column changed the prefix's content hash.
  - Gaps never fail the stage; the message listed flags, not the cause.
  - Fixed: the comparison uses the columns the candidate's version carried, the evidence records the added columns, and the reason names the cause. A regression test reproduces the case.
  - Pass 2 re-ran the identical pre-declared configurations. The registry served each holdout result from its record, so no new configuration was spent.
- **Results.** The 7 CP-021 findings that were `robust_under_stress` stayed so on 23 months no run had read: volatility clustering, range persistence and the range equations, on both coins. The 5 `supported_not_robust` stayed as they were. The transfer-entropy relations are magnitude-only and now read `rejected_directional`.

## 2026-12-11 — THANOS Infinity M19: live market data (CP-032)

- **Why this milestone.** The user made the agent responsible for closing THANOS's remaining gaps without asking for routine approvals ("Do not ask the user to approve routine engineering decisions. Do not stop after auditing or planning."). The largest data gap in the registry was "no bid/ask or tick source", and M19 had been planned as live data starting with Dukascopy ticks. The scope chosen was the smallest one that is real: closed bars from public sources, recorded as fetched, on the phone as well as on a server.
- **Reuse, not a second pipeline.** A feed is a cursor plus a ledger over the Phase 11 acquisition engine, not a new fetcher. Every byte still goes through the chunk ledger, the content-addressed raw store, the retries and the provider health record. The only change to acquisition is `register=False`, so a poll does not create a dataset version every minute; snapshots do that on their own schedule.
- **Closed bars only.** A range ends on the provider's boundary, no later than now minus a settle time: 60 s for Binance klines, one hour for Dukascopy tick files, because the file for an hour is complete only after it. Nothing faster than the provider publishes is called live, and there is no WebSocket: it would need a long-lived connection the phone cannot hold in the background, and would add a dependency.
- **Spread is measured, never derived.** Tick bars take the spread of each minute's first quote, the one a market order at the bar's open would meet. Candle providers still have no spread, and nothing converts candles to ticks.
- **Concurrency.** The Phase 10 scheduler does not prevent overlapping runs, so each poll takes a lease on the feed. A poll that dies keeps its lease for 300 s, so a crashing poll is not retried in a tight loop.
- **Bugs found in testing.**
  - A poll with a zero time budget still finished its segment, because the step deadline was floored at 1 s. It is now floored at 0, and a step still fetches at least one chunk.
  - The volume meaning of tick bars was reported as "unknown". It is now declared as the quote count.
- **The real run met a real failure.** Dukascopy's first chunk timed out four times. The feed answered `retry_later` without moving its cursor, and the next poll resumed the same acquisition, fetching only that chunk. That is the path the tests simulate, here exercised against the real host.

## 2026-12-11 — The phone APK on an emulator (CP-031)

- **Why.** The user asked for every problem and gap to be fixed. The largest gap was that the embedded APK had never run on Android. There is no phone here and no KVM, so an x86_64 emulator ran with software CPU emulation (`ANDROID_I_WANT_MY_TCG=yes`). That needed an x86_64 pydantic-core wheel (the same script, with an ABI argument) and an x86_64 APK (`-Pthanos.abis`).
- **What the run found.** `app.main` built an app at import time. On a server that is the app uvicorn serves; on the phone, which imports the module only for `create_app`, it was a second full backend built from empty settings, which doubled the start time and logged "no security database". It is now built lazily through module `__getattr__`. The emulator also reported an unclosed SQLite connection from the owner check, now closed.
- **What it showed working.** Chaquopy started Python 3.13; the settings, key ring and SQLite stores were created in the app's private directory; uvicorn listened on 127.0.0.1:8765; the worker started in direct mode; `/health` answered through `adb forward`; the setup screen showed the backend running and created the owner, and refused mismatched passwords.
- **What it did not show.** The emulator was stopped from outside the session before login was repeated (the first login attempt failed because the emulator dropped typed characters from the password, not because of the app). Login in the app, an Infinity cycle and the Live screen on Android are still not run. Timings under software emulation say nothing about a phone.

## 2026-12-11 — THANOS Infinity M18: THANOS on the phone alone

- **Why this milestone.** The user has no server and no Windows computer, only a phone and provider keys, and does not want Termux. Of the options offered (a thin client to a hosted backend, Termux, or everything in the APK), they chose everything in the APK, accepting a larger APK and that it cannot be run on a phone here.
- **Spike before the app.** The risk was pydantic-core, which has no Android wheel anywhere. It was cross-compiled with the NDK against Chaquopy's Python 3.13 (cargo with a PyO3 config file; maturin could not find `_sysconfigdata` in the target). A throwaway APK with every backend package built at 44 MB. Only then did the app change.
- **The phone's package versions were tested, not assumed.** Chaquopy has numpy 1.26.2 and cryptography 42.0.8. The backend suite ran with them: everything passed except the M13 test that expects a child process to fail in 128 MB. numpy 1.26 fits in 128 MB, and the phone has no child processes anyway, so isolation now reports itself unavailable on Android rather than failing job by job.
- **Nothing relaxed for convenience.** The embedded backend uses production settings, enforced auth and the same validator. Loopback is reachable by other apps on the phone, so a session is still required. The app can set provider keys and nothing else.
- **One process, threads.** uvicorn runs in a thread (it installs no signal handlers off the main thread); a failed bind raises `SystemExit` inside that thread, which is caught and reported as `failed` with the port, not left as a hung `starting`.
- **Flavors keep the old app intact.** `remote` is the previous app. Chaquopy lives in its own library module, so remote builds and the JVM-only CI job never build Python.
- **No binary in git.** The wheel is built by a script from a hash-pinned source release, in CI and locally.

## 2026-12-10 — THANOS Infinity M17: Live Cognition Observatory

- **Why this milestone.** After M16 the user asked for five capability areas to be assessed, then asked that what THANOS does be seen and monitored live on Android, and that the plan be started. The recommended order was the observatory first, because every later capability is easier to trust when its work can be watched, and then live market data (renumbered M19 after the user asked for everything on the phone, which became M18). The master plan's blocked row for the rest of section 12 lost the number M17. The user was told that `AGENTS.md` advises a new session.
- **Read what exists, write nothing.** Workflow events, transitions and knowledge records already record the work. The observatory reads them; there is no new table, no write path and no instrumentation of the engines. Record payloads are never sent, so the feed cannot leak a holdout value.
- **SSE, not WebSockets.** Data flows one way, SSE runs over the existing HTTP stack and auth middleware, and `Last-Event-ID` gives resume for free. Streams end after a bounded time, so a revoked token or a stuck proxy cannot hold one open.
- **Cursors had to be exact.**
  - The first backfill gave every item the head cursor, so resuming from an early item skipped the rest. A test now resumes from every item.
  - Sorting by id strings put `transition:10` before `transition:9`. Each source now keeps its database order, and the merge is a stable sort by time.
  - A 2 s settle window keeps a late-committing transaction from being skipped.
- **Honest liveness.** The Android screen shows `live` only while a stream is open and a frame arrived in the last 45 s. A stream that is open but silent, a retry, or a missing permission each has its own label, and sources the backend cannot read are named rather than shown as empty.
- **Bug found in testing.** Cancelling the stream closes the socket, and OkHttp reports that as an `IOException`. The repository mapped it to "offline", which would have made leaving the screen look like a failure and triggered a needless poll. It now checks for cancellation first.
- **Fixtures.** The fixtures were captured from the local backend. The demo run in them failed because Phase 14 governance refused its task, which has no declared policy. That is real behaviour, kept as it was.

## 2026-12-10 — THANOS Infinity M16: controlled self-improvement, proposals only

- **Section 6 text was not received.** M16 implements the master plan's line "Controlled self-improvement of code: proposals, sandbox, regression gate, human approval". The user asked for it after being told that `AGENTS.md` advises a new session and that an earlier instruction had excluded M16, and approved the plan.
- **Proposals, not self-modification.** The `AGENTS.md` rule asks for review, tests, a version and a rollback. The design gives each one an owner:
  - review is a person other than the proposer;
  - tests are the sandbox gate;
  - the version is the decision record;
  - the rollback is the reverse patch.
  The system writes nothing to the source tree, and a person runs `git apply`.
- **The allowlist is code, not a prompt.** `classify` refuses by path before anything else runs. Security, settings, trading, migrations, CI, the sandbox, the M9 gates, the holdout and M16 itself are named. Changing an existing test is refused, so a change cannot weaken the tests that judge it.
- **Only new constructs count.** The `ast` ban compares base and patched code, so a legacy `os` import in an allowed module does not block an unrelated edit, while a new `subprocess` import does.
- **Reuse.** The Phase 07 change sets, review, workspace manager, Docker runner and git helpers do the work. The gate runs base and patched in the same container settings and compares tests, ruff and a benchmark. A pytest plugin inside `improve.py` writes the per-test outcomes as JSON lines.
- **The benchmark had to be big enough.** At 1,500 rows and three seeds the planted-feature scenario failed now and then, which would make honest proposals fail. It is now five seeds at 3,000 rows with 49 permutations, about 1.8 s, and passes deterministically.
- **Blocked is not passed.** Without a Docker daemon the gate records `blocked` with the reason, and approval requires `passed`. Here every real gate was blocked, which the docs and the Android fixtures show as it is.
- **Bugs found in testing.**
  - Knowledge records use `record_id`, not `id`.
  - The API compares principal ids (`user:<id>`), so the self-approval test now proposes and decides through the API.
  - The new event type had to be registered.

## 2026-12-10 — THANOS Infinity M15: strategy invention with Strategy DNA

- **Section 10 text was not received.** M15 implements the master plan's line "Strategy invention with Strategy DNA, routed through the Phase 11–13 ladders", and the docs say so. The user asked for it in the M14 session after being told about the `AGENTS.md` rule.
- **Reuse, not a new engine.** The Strategy DNA is the Phase 08 JSON spec. A verified equation enters it as one new condition kind, so the backtester, the adversarial suite, negative knowledge, `ResearchStore` and the Phase 13 contract, paper engine and causality check all run on it unchanged.
- **The gate is the point.** Only an `equation` with a `next_ret` target and a latest M9 verdict of `robust_under_stress` can seed invention. Magnitude laws (range, |ret|) are the robust real findings so far, but they carry no direction, so they are refused with that reason rather than turned into a volatility-timing rule.
- **No intercept, frozen coefficients.** The intercept is the mean drift, and a rule built on it would be buy-and-hold. Refitting inside a backtest would leak, so the signal is the stored function, centred once on the training median.
- **The search is counted.** 36 trials are declared before any backtest. All of them enter the ledger, BH and the effective trial count, and failures go to negative knowledge.
- **Splits are not independence.** The Phase 08 splits sit inside the data the finding came from, so a survivor means "survives costs, exits and attacks", not "real". The package's provenance names the full dataset, so Phase 13 can only evaluate it on bars newer than everything M9 read.
- **Two bugs were found in testing.**
  - A refusal stored before verification blocked invention afterwards. Idempotency now includes the M9 report and the gate's reasons.
  - A refusal on synthetic data was labelled `historical`. The gate now carries the record's series.
- **Calibration and real data agree with the design.**
  - The planted edge survives at 5 bp and dies at 50 bp.
  - The random walk and the OU volatility law are refused.
  - On BTC, ETH and EURUSD no directional finding passed M9, so nothing was invented. That is the expected, honest outcome.

## 2026-12-10 — THANOS Infinity M14: cross-disciplinary model templates

- **Section 9 text was not received.** M14 implements the master plan's line "physics, control and game-theory models as hypothesis templates", and the docs say so. The user asked to start it in the M13 session after being told about the `AGENTS.md` rule.
- **A template is a confirmatory test, not a search.** The theory fixes the form and sign; the data refit coefficients only; a placebo runs in the same BH family. This keeps a family of borrowed models from becoming a fishing expedition.
- **Two designs were wrong at first, and calibration caught both.**
  - The OU template regressed Δlog range on log range, which "passes" on iid data (regression to the mean). It now tests persistence with 0 < φ < 1.
  - The tail template compared Pareto with an exponential after declustering and had no power (0 of 10 on Student t(3)), because declustering merged iid exceedances. It now keeps every exceedance and gates on a block Vuong test against a truncated Gaussian. Power is now 10 of 10, with 0 Gaussian false positives.
- **M9 must test the claim, not something nearby.** Running M9 on the PI template's equation returned `robust_under_stress` on a P-only series, because the proportional term carried the equation. PI's claim is that the integral adds skill, so it is now a `model_test` record and M9 refuses it. Only OU volatility and P feedback, whose claims are their equations, reach M9.
- **Refuse rather than fake.** No stored dataset has signed order flow or quoted spreads, so Kyle lambda and Glosten–Milgrom are refused with reasons. Glosten–Milgrom is calibrated on synthetic spreads only.
- **Real-data passes are stylised facts.** Volatility persistence, aftershock-like clustering and heavy tails passed on BTC, ETH and EURUSD. They are written up as positive controls. EURUSD's one-minute P feedback is flagged as probable bid-ask bounce.

## 2026-12-10 — THANOS Infinity M13: compute universe

- **Section 8 text was not received.** M13 implements the master plan's line "parallel jobs, quotas, isolation", and the docs say so.
- **Processes, not threads.** A thread can be neither limited nor killed. A child process gets rlimits, a stripped environment and its own session, so a timeout kills everything the job started. Python's `multiprocessing` was avoided: the bootstrap and the result format stay under our control.
- **The trust direction matters for pickle.** The parent writes the job; the child's result is loaded through an allowlist. A probe that returns an `os.system` payload is refused, and no file appears.
- **Parallel must equal serial.** The experiment step was split out as a pure function. The cycle merges results in question order and then runs the unchanged BH family, controls and replication, so isolation changes the speed, not the findings. Equality was checked in tests and on real data.
- **Quotas need no table.** The ledger is the cycle executions' own inputs (principal, charge, admission key). Charging the upper bound at admission is the only honest choice when a killed child reports nothing. The cost is that early finishers are over-charged, and this is documented.
- **A mistake caught before the write-up.** The first real-data comparison ran on empty stores created in the working directory, so no holdout was in force. It was discarded. The run was repeated on fresh stores with the M9 holdout registered first, and the checkpoint reports only that run.
- **Bandit** flagged the child's load of the parent's job. It is annotated `nosec B301` with the reason, not added to the baseline.

## 2026-12-10 — THANOS Infinity M12: Idea Lab, governed council, provider intelligence

- **Reuse over rebuild.** Ideas, proposals, council sessions and provider runs are records in the existing knowledge store (11 new kinds, no migration).
  - Reviews and benchmarks are Phase 10 workflows.
  - Approval launches the existing `infinity.cycle`, so M9 stays the only path to evidence.
  - The 22 roles are registered in the Phase 14 agent registry rather than in a parallel one.
  - The provider work extends `ai/providers`, `ai/routing` and `ai_gateway`.
- **Asking instead of guessing.**
  - The interpreter turns vague words into clarification questions.
  - Formalizing refuses unanswered questions.
  - A bug where "higher volume" read as an upward return direction was found by a test and fixed.
- **No fake capability.**
  - A price needs a source and a date. Capabilities are verified, declared or unknown.
  - A model that did not run is listed as not consulted.
  - A probe through a test double is stored as `mocked: true`, and the app labels it.
  - No provider credential exists here, so nothing was live-tested, and the docs say so.
- **A security guard held.** The Phase 14 test forbidding "live" in route paths rejected `/ai/intelligence/live-tests`. The route was renamed `/probes` rather than weakening the test.
- **Android.** A second graph-scoped ViewModel over a JVM-tested `IdeaLabController`.
  - Its DTO tests decode 19 unedited backend responses captured from the M12 API test chain.
  - Approvals and probes need a confirmation; nothing shows as done before the backend confirms it.

## 2026-12-10 — THANOS Infinity M11: Android command center

- **Audit first.**
  - I read the M9/M10 router, captured real responses from the M10 store with the FastAPI test client, and built DTOs from them, not from assumptions.
  - The audit found three defects:
    1. every existing Android API path was doubled (`/api/v1/api/v1/...`);
    2. M9's verification `controls` pointed at a path no router serves;
    3. M10's regime levels shared a hypothesis id, so a "high" finding linked to the "low" hypothesis. This shows in the real data.

  All three are fixed, with regression tests.
- **Architecture.**
  - The logic lives in a JVM `InfinityController` (domain), so loading, polling, duplicate guards and "no success before the backend" are unit-tested without Android.
  - The feature module only renders. The app hosts the controller in one ViewModel per nested graph.
- **Charts.**
  - Drawn on Canvas, from backend numbers only.
  - Where the backend has no data (regime timeline, anomaly events), the screen says so instead of drawing.
- **Tests.** UI tests run under Robolectric. In the sandbox, Maven Central returned 429 for Robolectric artifacts, so the run used Google's mirror through a local init script. Nothing ran on a device.

## 2026-12-10 — THANOS Infinity M10: cross-asset, regime and anomaly questions

Planned from the master plan at the user's request after M9 merged, and cut `claude/infinity-m10-1796880103` from `origin/main` (`3466995`).

The existing engines (`crossmarket.align`, `regimes.rule_states` and `GaussianHMM`, `amqi_x.anomalies`) were wrapped as derived features in `research/infinity/features.py`, not rebuilt. Candidates stay `information_relation` records with a `feature_spec`, so the M9 verifier, the graph and meta-research read one kind.

Design choices that differ from the plan are listed in `docs/INFINITY_EXECUTION_STATUS.md` (CP-022): a causal refit schedule for the HMM and the isolation forest, a two-part beyond-own gate (a near-copy common shock passed conditional MI alone), and a standardised per-level heterogeneity statistic (pooled MI made `regime_planted` power 0).

Defects found and fixed in the same change: the sensitivity grid's builder shadowed the variant functions; truncation probes on prefixes too short for a cross feature; an M10 field that would have changed every M9 holdout query hash; reverse cross-asset questions skipped as "already tested" because their wording has the same words; workflow inputs that were required.

Real data: BTC and ETH H1 carry no information about each other's next bar beyond their own state, despite r = 0.84 within the hour. Volatility clustering inside the high-volatility regime passed the holdout and the regime-specific gate on both and is held at `supported_not_robust` by sample adequacy. Nothing here is tradable.

Verified here: ruff clean; `518 passed, 1 skipped, 1 warning in 346.43s (0:05:46)` with PostgreSQL 16; module registry ok; secret scan clean. NOT RUN: Android Gradle (no Android change), Compose, a real-data cycle on PostgreSQL. CI pending at the time of writing.

## 2026-12-09 — THANOS Infinity M9: scientific validation

Cut `claude/infinity-m9-1796858330` from `origin/main` (`462377e`), because PR #31 had merged and force pushes are forbidden.

The audit found the validation pieces M9 needed already in the tree: `rigor.purged_kfold`, `bh_with_m`, `check_lookahead`, the AMQI holdout register, the trial ledger, and workflow `Pending`/poll with pause, resume and cancel. M9 composes them into a verifier instead of adding a second evidence system. Classifications go through the knowledge graph as new `validation_evidence` records, so contradictions keep both sides.

Defects found while testing and fixed in the same change:

- Reliability scored MI findings with Spearman. It now uses the finding's own effect (MI on fit-binned test data, or R² for equations).
- With a small stage budget, a resumed verification or calibration ran no stage and looped forever. Each call now runs at least one stage.
- A holdout query repeated from storage was treated as not evaluated, so `reproduce` reported `not_reproduced` on PostgreSQL. The verdict now uses the stored holdout result.
- Synthetic control timestamps were not hour-aligned and the dataset store refused them.
- An event payload key `passed` was refused as credential-like; it is now `outcome`.
- The candidate placebo control fired on a true planted finding in 1 of 20 seeds. The candidate checks now use α/3 (Bonferroni over three controls).
- **Real data exposed a gap.** The negative `logret` direction on BTC and ETH first graded robust: the autocovariance bounce test missed it. A sign-reversal test was added (lag-1 t ≈ −8.7), and gate `no_bounce_flag` keeps such relations at supported_not_robust.

Real data: BTCUSDT and ETHUSDT H1 to the end of 2024, with an untouched holdout from July 2024. Only magnitude findings (volatility clustering, range mean reversion) became robust. Every directional relation was flagged, inconclusive or rejected. Nothing here is tradable.

Verified here: ruff clean; `503 passed, 1 skipped, 1 warning in 242.17s (0:04:02)` with PostgreSQL 16; module registry ok; secret scan clean. NOT RUN: Android Gradle (no Android change), Compose, a full Infinity cycle on PostgreSQL. CI pending at the time of writing.

## 2026-12-09 — THANOS Infinity M1–M8

Continued on `ccr-f4dff11e-himdw7` after the Phase 14 commits. The THANOS ∞ directive arrived truncated in §12, after "LEVEL 2 — INITIAL EXPERIMENT". Only the received text was built; evidence levels stop at 2.

The audit of Phases 08–14 (`docs/INFINITY_MASTER_PLAN.md`) showed the AMQI knowledge store, dataset store, trial ledger and workflow engine could carry the new work, so Infinity reuses them instead of adding tables.

Built `research/infinity/` (information scans, equation lab, hypotheses, novelty, graph, meta-research, cycle engine), the runtime, a workflow and 11 routes.

Defects found while testing and fixed in the same change:

- Planted sparse and GP equations were missed and noise slipped through until the pipeline-level null and the tail refinement were added.
- A planted transfer entropy was missed until the shift null used the Gaussian-tail refinement.
- The workflow schema used FieldSpec keys that do not exist; validation moved into the runtime.
- The cycle event type was missing from `EVENT_TYPES`.

Real data: two cycles on Binance BTCUSDT and ETHUSDT H1, with replication on the other crypto pair and Dukascopy EURUSD M1. Volatility-clustering equations replicated across all three (a known effect, used as a positive control). Every next-return equation was rejected. No negative control passed. Nothing here is tradable.

Verified here: ruff clean; `460 passed, 1 skipped, 1 warning in 273.32s (0:04:33)` with PostgreSQL 16; module registry ok. NOT RUN: Android Gradle (no Android change), Compose, Infinity records in PostgreSQL.

## 2026-12-09 — Phase 14 security, governance and self-healing

Continued on `ccr-f4dff11e-himdw7` from `main` at `60252d5` (Phase 13 merged as PR #30). The audit before the work found:

- 270 routes, 125 of them mutations, and no authentication. Thirty mutations were limited by network address only; the rest had no check at all.
- A single shared MT5 HMAC secret with no key id, timestamp or nonce.
- Static agent permissions, with nothing re-checked at claim time.
- 11 Android OkHttp clients without an auth header.

The plan is in `docs/PHASE14_IMPLEMENTATION_PLAN.md`.

Built one security package and one migration, then bound every route to an explicit policy, with a test that fails on a missing one. The earlier phases' tests run with `THANOS_AUTH_MODE=disabled`: they check behaviour. The Phase 14 tests check access control in enforced mode on every route.

Defects found by the new tests and fixed in the same change:

- The MT5 bridge principal skipped the network check.
- One-time secrets were stored in plaintext in idempotency records. They are now withheld, and a replay of one answers 409.
- An unhandled handler error left its idempotency key held.
- A chunked oversize body answered 400 instead of 413.
- A tampered agent policy row fell back to the wider declared policy. It now fails closed.
- An unknown backup id answered 200 with `failed`. It now answers 404.

Two more gaps were found while writing the documentation:

- Production backups did not include the trading tables, which the backup docstring promised. They are now wired in, with a test.
- Workflow approvals still recorded the free-text name from the body under a signed-in user. They are now recorded under the authenticated identity, and so are discovery promotion and pattern review.

Verified here:

- the full backend suite with PostgreSQL 16;
- ruff, bandit (5 pre-existing sandbox findings, recorded in a baseline), pip-audit (no known vulnerabilities), the secret scan and the module registry;
- `docker compose config`;
- Gradle JVM tests and `:app:assembleDebug`.

Not verified:

- the release APK (offline cache);
- a device;
- a Docker image build;
- a real MT5 terminal;
- a real PostgreSQL restore drill;
- an external notifier.

Phase 15 was not started.

## 2026-12-09 — Phase 13 trading, MT5 bridge and paper trading

Continued on `ccr-f4dff11e-himdw7` from `0735e55` (0.12.1). PR #29 was squash-merged as `87090a6` before 0.12.1 was pushed, so 0.12.1 is not on main yet and goes into the same PR as Phase 13. The prompt text ends in §13 at "Keep external network access disabled unless a future se". Its context said Phase 12 has 21 AMQI routes; after 0.12.1 there are 24.

The audit found:

- Module 12 was DESIGNED, with no trading code;
- live trading was already hard-disabled at startup;
- datasets, the backtester, the adversarial battery, rigor helpers, workflows and the experiment ledger were all reusable.

Decisions:

- Paper only. No route, workflow permission or EA function can send an order. The ladder's top state is `human_review_required`.
- The MT5 bridge is push-only from a read-only EA, signed with HMAC, so the backend never holds terminal credentials or opens a connection to the terminal.
- Recovery is deterministic replay from the last saved state plus idempotent events.

Bugs found while building, before the commit:

- `trades_hash` included account ids, so two identical accounts hashed differently;
- the paper fill index ignored the latency;
- Holm used `(p or 1)`, so p = 0.0 counted as a failure;
- `new_version` never detected "no material change";
- a reconcile step after a crash duplicated open positions, so it was removed in favour of replay;
- holdout outcomes were not recorded, so a failed structure could be retried on the same holdout;
- the `review` route was shadowed by `{action}`.

Real data: four pre-declared rules on BTC and ETH H1 were all rejected at purged CV, and the holdouts stayed untouched. This is consistent with Phase 12 finding nothing statistically supported in the same data.

## 2026-12-09 — AMQI X validation gates and experiment registry (0.12.1)

The user asked for purged cross-validation, embargoed walk-forward testing, an untouched final holdout, and an experiment registry with reproducibility that records every experiment, including the failed ones. An audit of `b2b76c9` found:

- purged k-fold was computed but only reported, and never gated a grade;
- the Phase 09 walk-forward included the training region and had no embargo;
- the holdout was still read after its budget, and a non-confirming holdout did not lower `walk_forward_validated`;
- genome novelty read holdout bars;
- failed studies were kept only in the program JSON, and nothing could replay a run.

What was done:

- Each fix gates the grade it protects: purged CV gates `out_of_sample_validated`; walk-forward plus holdout confirmation gate `walk_forward_validated`. The holdout is refused, unread, for a new configuration past the budget.
- The positive control was re-measured after the gates, so that power was not lost silently.
- The registry reuses the Phase 08 `research_experiments` table instead of adding one.
- Reproduction replays a run on an in-memory snapshot of the knowledge state at its start. Without the snapshot, the trial ledger and holdout register would have grown since the run, and a replay would be graded against a larger family, so it would not be the same experiment.
- The real-data re-run changed no grade. Nothing on these datasets reached the levels the gates act on. 6 of 6 sampled reproductions matched.

## 2026-12-09 — Phase 12 AMQI X

Continued on `ccr-f4dff11e-himdw7` from `a2f46e8` (PR #28 squash merge). The prompt text ends at the heading "15.1 Negative Knowledge Engine". Sections 0–15 were built; nothing after that heading was.

The audit found:

- Module 11 was DESIGNED, with only `BOUNDARIES.md` in `research/amqi_x/`;
- the Phase 08 discovery engine, Phase 09 detectors and ladder, Phase 10 workflows and Phase 11 acquisition were all reusable.

AMQI X adds no store, backtester, detector set, queue or gateway of its own. What was built is in `docs/AMQI_X.md`.

Design choices:

- **The provider is optional everywhere.** The core imports neither a provider nor the gateway (enforced by an AST test). Narration goes through the Module 02 registry with a route check before and after the call, and its output is checked against the record's numbers.
- **One evaluator for every engine** (`study.evaluate`):
  - training-split discovery, then the Phase 09 ladder on validation and test;
  - a sealed, registered holdout;
  - a BH family that grows with the ledger, so repeating work can only make the correction stricter.
- **Calibration is a gate, not a claim.** Null scenarios must produce no out-of-sample finding, and an AR(1) positive control must be found.

Defects the null calibration found while building:

- Overlapping forward windows inflated p-values. Events are now thinned to one per horizon.
- An ATR-scaled magnitude target made any event after a wide bar look "quiet" on a random walk. It is now scaled by one training constant and centred on the volatility-state mean.
- A positive control of phi 0.15 was underpowered. It is now phi 0.3 at horizon 1.
- The anomaly scorer failed on a zero-MAD feature.
- A zero time budget made no progress.

The real-data run then found four more. Two came from Dukascopy's flat weekend candles:

- motif profiles over 8000 windows failed;
- Wilder's ATR decayed to ~1e-90, which gave a −6e88 signed edge and a division by zero in the Phase 08 backtester;
- grammar findings on EURUSD M1 reached `walk_forward_validated` with no adversarial challenge.

Excluding inactive bars removed those grades. A controlled re-run showed it was the flat bars, not session timing. Grammar and motif findings are now challenged before they are stored.

On the same three datasets the second program produced no finding at `statistically_supported` or above. The null calibration with that code still passed. The fixes came after seeing data, and `KNOWN_ISSUES.md` says so.

## 2026-12-09 — Phase 11 quantitative research lab

Continued on `ccr-f4dff11e-himdw7` from `df3c287` (PR #27 squash merge).

The audit found:

- no instrument registry;
- crypto symbols missing from the Phase 08 quality specs;
- a Phase 09 Binance acquisition that was an ad-hoc script;
- Dukascopy serving BID only.

What was built is in `docs/QUANT_LAB.md`. It reuses:

- the Phase 08 dataset store, quality gate, backtester, adversarial tests, statistics and research ledger;
- Phase 09 cross-market code;
- Phase 10 workflows.

There is no new queue, scheduler or worker.

Design choices:

- Quant tasks do work in time-budgeted batches inside a step call and return `Pending` between batches. Phase 10 re-polls pending steps only in reconcile, so a test worker uses a short reconcile interval. Each call processes at least one chunk or unit, so a zero budget still progresses.
- A partial acquisition is never registered. Resume retries only failed and rate-limited chunks.
- Experiment repeats are detected by config hash. The deflated Sharpe uses the number of distinct configs as trials.

Defects found while testing:

- A rate-limited stop recorded a second failure event, which turned the provider `unavailable` instead of `rate_limited`.
- Volume eligibility read a free-text note instead of a declared volume meaning.
- Synthetic series passed `candle_research` eligibility.
- A portfolio leg with no trades raised an IndexError.
- A zero time budget made no progress.

The real-data run then found one more: the workflow tasks emitted `quant.dataset.registered` and `quant.experiment.completed`, which the Phase 10 event bus did not know. The bus logged a warning and dropped them. Both are now typed events, and the API test asserts they are stored.

Real data, through the API and a worker:

- Binance BTCUSDT and ETHUSDT H1 for January–June 2024 (4368 bars each);
- Dukascopy EURUSD M1 for two days (2880 bars).

Both providers became `available` and `live_tested`. Dukascopy answered this time, after HTTP 429 in Phases 08 and 09.

The RSI band test strategy lost money on both crypto series. Every unit was labelled `exploratory`.

## 2026-12-09 — Phase 10 workflow and automation engine

Continued on `ccr-f4dff11e-himdw7` from `f9a2606` (PR #26 squash merge). Module 09 was DESIGNED with only a Redis service in Compose. The roadmap's phase table no longer matched the prompts, so it now records what each prompt delivered. Module numbers are unchanged.

Reused from earlier phases:

- settings and the error envelope (`AppError` gained optional `details`);
- the Phase 04 agent orchestrator;
- the Phase 05 web reader with its SSRF guard;
- Phase 04 memory;
- the Phase 07 engineering engine (read-only and preview paths only);
- the Phase 08 discovery loop and the Phase 09 research orchestrator, through adapters;
- the Android network module patterns.

Design choices:

- PostgreSQL is authoritative. A transactional outbox feeds Redis Streams. Workers fall back to claiming from the database when Redis is unavailable, so a Redis outage delays work but does not lose it.
- Optimistic concurrency on every row instead of row locks, so SQLite and PostgreSQL behave the same in tests.
- A non-idempotent task whose lease expired is not retried. It is marked `outcome_uncertain` and the run waits for an operator.

Defects found while testing:

- A malformed `$steps.a` reference crashed validation instead of being reported.
- Each step waited out the 2 s blocking read before the next was published. The worker now relays after finishing a step, and the API relays after a state change. A two-step run dropped from about 2.1 s to about 0.12 s.
- One scheduler test assumed `run_once` fires for times before the schedule existed. The engine is right; the test scenario was corrected.

Local results:

- pytest: 276 passed, 1 skipped, with real Redis 7.0.15 and PostgreSQL 16.15.
- Gradle: `:core:network:test` (18 tests, including 5 in `WorkflowApiTest`), `:domain:test` and `:app:assembleDebug` passed.
- Compose: NOT RUN (no Docker daemon).

## 2026-12-09 — Phase 09 chart intelligence and market learning

Continued from the Phase 08 work on `ccr-f4dff11e-himdw7`. PR #25 had been squash-merged as `5812ef5` before this phase. The Phase 09 commits were rebased onto it with identical trees.

Reused from Phase 08:

- the dataset store and quality gate;
- statistics and the causal layer;
- the research database (new tables, no second database);
- settings and the error envelope;
- the Dukascopy decoder;
- the Android network module.

What was built is in `docs/CHART_INTELLIGENCE.md`.

The truncated re-detection check found two lookahead bugs: range and liquidity acceptance read past the end of the data. It also found duplicate liquidity ids. All were fixed before the real-data run.

Real data:

- Dukascopy again answered HTTP 429 and dropped the tunnel.
- Binance's public kline archive answered. A year of BTCUSDT and ETHUSDT H1 was stored with hashed raw responses, then run through standard, deep and quick research and an autonomous scan.

That run exposed four defects, which the synthetic tests had not:

- a hypothesis accepted on holdout sign agreement alone;
- patterns validated the same way, including a "pattern" covering 93% of bars;
- a breakout environment label that called random walks "breakout" about half the time;
- reports with a null `code_version`.

The scan exposed a fifth: re-studied pairs counted more than once in rankings. Each was fixed with a regression test, and the run was repeated from an empty store. The surviving real-data findings are volatility-timing effects (London session, precursors of large absolute moves). No directional effect survived, and every challenged event family was `broken`.

Local results:

- pytest: 231 passed, 1 skipped.
- Gradle: `:core:network:test` (13 tests, including 3 in `IntelligenceApiTest`), `:domain:test` and `:app:assembleDebug` passed.
- Postgres: not contacted.
- MT5 EA, ONNX and Telegram do not exist in this repository, so nothing could break them.

## 2026-12-08 — Phase 08 discovery and intelligence engine

Continued from `ad3cd25` (PR #24) on `ccr-f4dff11e-himdw7`. Reused the existing settings, error envelope, Alembic chain and SQLAlchemy store pattern, the Dukascopy decoder format and the Android network module. No second backtester, database or HTTP stack was added. numpy is the only new dependency.

What the engine is:

- built in `research/discovery/`;
- every detector and strategy rule is written as a formula;
- every result carries its dataset version and series label.

Design choices made while building it:

- Patterns are measured from their confirmation bar against a random-subset null. The permutation p-value floor of 1/(n+1) made BH impossible to pass, so the analytic CLT form is used and the permutation is kept as a cross-check.
- The deflated Sharpe first rejected everything, for two reasons:
  - annualised and per-bar units were mixed;
  - near-duplicate genetic mutations were counted as independent trials.

  Both were fixed: units are now per-bar, and the effective trial count comes from the mean pairwise correlation of train returns. With the fix, a planted rule (three down bars, then +1.5σ) is discovered and survives adversarial testing. Five random-walk seeds produce no validated strategy.

Local results:

| Check | Result |
| --- | --- |
| pytest, Python 3.13.18 | 197 passed |
| Gradle JVM tests and `:app:assembleDebug` with Quant Lab | passed |
| Alembic upgrade and downgrade on SQLite | passed |

Dukascopy answered HTTP 429 to both probes, so no real-market discovery result exists. Postgres was not contacted. Phase 09 was not started.

## 2026-12-08 — Phase 07 software engineering engine

Continued from `2abb123` (PR #23 squash merge of `73f2045`) on `ccr-f4dff11e-himdw7`. Reused the Phase 03 gateway, the Phase 04 `ModelCaller` and tool registry, Phase 05 memory, and Phase 06 `lookup_repo`. No second gateway or orchestrator was added.

Built `ai/engineering/` and `/api/v1/engineering`. Indexing is Python `ast`; tree-sitter was evaluated and not installed (no pin, license not verified here). OpenHands-style runtimes were not installed because they bring their own model loop.

Verified locally with real Docker (image built from `python:3.12-slim` plus pinned pytest and ruff through `docker commit`, because `docker build` could not reach PyPI through the session proxy): a planted bug failed in the sandbox, a scripted wrong patch failed, self-repair produced the right patch, tests passed, review was clean, the checkpoint committed, an approved apply wrote the fix to the source without a commit, and an approved rollback reversed it.

A self-review found that code in the container could replace the workspace `.git` and plant a clean filter that a host `git add` would execute. The git directory now lives outside the mount and checkpoints stage only reviewed paths. A test plants the filter and checks it never runs.

Local pytest on Python 3.13.18: 156 passed. Gradle 8.14.3 with JDK 17: `:domain:test :core:network:test` and `:app:assembleDebug` passed after retries for proxy rate limits; one `hilt-core-2.52.jar` was fetched from Maven Central directly and checked against its published SHA-1. No live model provider was called. Phase 08 was not started.

## 2026-12-08 — Phase 06 web read path

Playwright, Browser Use, and Crawl4AI stayed uninstalled. Search without a Brave key returns `search_not_configured` and no hits. Public HTTP reads refuse redirects, private addresses, and robots disallow. Reports do not invent findings. Local pytest from `backend`: `89 passed, 2 warnings in 1.92s`. Gradle was not run. Phase 07 was not started.

## 2026-12-08 — Assemble recorded before Phase 06

https://github.com/hamahasan441-png/ThanosAi/actions/runs/48117730565 on `f9e5ad0` finished green. All five jobs passed, including `android-assemble`. Local pytest was still `80 passed`. Phase 06 was not started. The APK was not installed on a device.

## 2026-12-08 — Assemble fix before Phase 06

Run https://github.com/hamahasan441-png/ThanosAi/actions/runs/48116350607 on `5bf797c` passed `backend-tests`, `secret-scan`, `compose-config`, and `android-jvm`. `android-assemble` failed. The app module called `RetrofitAgentsApiFactory()` and `RetrofitMemoryApiFactory()`, whose constructors exposed `OkHttpClient`. `:core:network` does not re-export OkHttp. The three factories now construct the client inside `create()`. Local pytest stayed `80 passed`. This note does not claim the new assemble.

## 2026-12-08 — Audit before Phase 06

Corrected status text that still described Phase 01 or Phase 02 as current. Added `ai/web/boundary.py` and `GET /api/v1/web/health`. Both refuse to search or browse. Playwright was not installed. Phase 06 was not started.

## 2026-12-08 — Phase 05 memory

Continued from `f68f740` on `phase-04-agents`. Qdrant and Graphiti stayed uninstalled. Memory is SQL behind `THANOS_MEMORY_URL`. Unset URL returns `not_configured` and HTTP 409 on writes.

Keyword search, owner and project partitions, conflict rows, evidence-gated validation, working-memory expiry, chunk retention, and cosine over caller-supplied vectors are in `ai/memory/`. RAG wraps hits as untrusted and does not invent an answer when no provider is configured. Import cannot mark a fact validated. Sensitive memory is rejected.

Local, from `backend`, Python 3.10: `pytest -q` → `78 passed, 2 warnings in 1.65s`. Ruff on `ai` and `backend` was clean. Alembic head is `0002_memory`. The revision was not applied to Postgres. Gradle was not run. Phase 06 was not started.

## 2026-12-08 — Phase 04 multi-agent control plane

Continued from `14a9e76`. Phase 03.5 had selected LangGraph for later and installed nothing. This phase did not install it. MT5 orders were left as a denied prompt slot.

The orchestrator is `ai/agents/`. Plans are deterministic. Model steps use the existing gateway. With no provider, `POST /api/v1/agents/runs` returns status `failed`, `final` null, and error `provider_not_configured`. Quant and MT5 objectives do not call a model. Approval of `files.delete` does not delete anything. `consensus` is never `agreed`.

Android Agent Center calls `GET /api/v1/agents`, runs, approvals, and health, and can submit an objective. Gradle was not installed here, so the screen is not assembled.

Local, from `backend`, Python 3.10: `pytest -q` → `64 passed, 2 warnings in 0.96s`. Ruff on `ai/agents`, `backend/app`, and `backend/tests/test_phase04.py` → `All checks passed`.

Not run: live provider, Gradle, `assembleDebug`, Docker.

Phase 05 was not started.

## 2026-12-08 — Phase 01 foundation

Inspected `hamahasan441-png/ThanosAi`. The default branch contained only `README.md` (19 bytes): a title and the word Trading. There was no Android project, backend, workflow, or secret material.

The local workspace used to draft the change was not the GitHub tree and contained an unrelated web app template. None of that template was copied here.

Implemented the Phase 01 foundation described in `docs/PROJECT_AUDIT.md` and `docs/DEVELOPMENT_STATUS.md`.

Local commands, from the repository root, using a virtualenv:

- `ruff check backend ai scripts` → `All checks passed!`
- `cd backend && pytest -q` → `29 passed, 2 warnings in 0.72s`
- Direct ASGI call of `GET /api/v1/health` → `200 {'status': 'ok', 'service': 'thanos-ai', 'version': '0.1.0', 'environment': None}`
- Direct ASGI call of `GET /api/v1/ready` → `200 {'status': 'ready', 'checks': {'config': 'ok', 'database': 'not_configured'}}`

Not executed on the authoring machine, because the tools were absent: Android Gradle tests, `assembleDebug`, and `docker compose config`. GitHub Actions later ran them. See the entry below.

Warnings observed locally, both from dependencies:

- FastAPI imports deprecated `opentelemetry._logs`.
- Starlette's `TestClient` warns that `httpx` should be replaced by `httpx2`.

Assertions were not weakened to hide either warning.

The first Actions run failed only `android-assemble`, because `android-actions/setup-android@v3` requested the removed `tools` package. Commit `e3da94b` installs platform 35 with the runner SDK manager. Run https://github.com/hamahasan441-png/ThanosAi/actions/runs/48092009391 succeeded for `backend-tests`, `secret-scan`, `compose-config`, `android-jvm`, and `android-assemble`.

A repository ruleset named `main CI required` now requires those five checks on `main`, blocks deletion and force-push, and requires a pull request for actors who are not the owner. The owner can bypass.

Phase 02 was not started.

## 2026-12-08 — Phase 02 Android foundation

Owner sent PROMPT 02/15 and asked for MT5 plus Dukascopy live/chart/history data in the style of FixTrader.

Added `:feature:command` with honest pending screens, bottom navigation for five primary destinations, and a Dukascopy/MT5 contract that loads no bars. Design tokens stay graphite/brass. No Gradle run in this environment. Security module was not expanded.


## 2026-12-08 — Phase 03 AI core and Dukascopy history

Read Foxtrader's Dukascopy path and added a Python reader for the public `.bi5` archive only.

Pytest: 42 passed after the new tests. Ruff clean. A live archive GET for XAUUSD 2024-01-03 returned 1440 minute bars after an earlier HTTP 429. No bars were committed. No provider API key was used. Android catalog types were not assembled locally.

## 2026-12-08 — Dependabot failures

Phase 03 CI on `3779ed8` was green (run 48098927651). The open Dependabot PRs were still red because their branches used `android-actions/setup-android@v3`, which installs the removed `tools` package.

Applied the action bumps and Retrofit 3.0.0 on main. Left Kotlin 2.5, AGP 9.5.3, Hilt 2.61, and Navigation 2.10.2 unmerged and ignored them in Dependabot. Those four need Gradle or AGP versions this repository does not pin. No local Gradle run.



## 2026-12-08 — Dependabot red pulls closed

PRs 16, 17, and 18 failed on the current pins. PR 16 `checkDebugAarMetadata` requires AGP >= 9.1 for hilt-navigation-compose 1.4.0. PR 17's Hilt plugin 2.60.1 requires AGP >= 9.0. PR 18's serialization 1.13.0 brings Kotlin metadata 2.4.0. PR 19 (KSP 2.3.15) was already closed for the same class of mismatch. PR 15 (AGP 8.10.1) passed `backend-tests`, `secret-scan`, `compose-config`, `android-jvm`, and `android-assemble`. Ignores were narrowed to those proven cutoffs. Retrofit >= 3.0.0 is no longer ignored, because 3.0.0 is already the pin.

## 2026-12-08 — Phase 03.5 ecosystem audit

Read LICENSE files for the candidate set. Did not install any of them.

Local check of the new registry, outside CI: `pytest backend/tests/test_ecosystem_phase035.py` → `4 passed`. Ruff on `ai/ecosystem` and that test, with the repo `ruff.toml` rules, passed.

No service was started. VectorBT (Commons Clause), NautilusTrader (LGPL-3.0), and Phoenix (Elastic-2.0) are blocked. Phase 04 was not started.

Checkpoint before the branch: `bd307f04bf42a38c14a97df7abb0678f0c820be7`.

## 2026-12-08 — Review after Phase 06

Ran ruff and pytest, then probed the API with TestClient. Confirmed: the Docker image lacked `ai/` and `research/`; a stream with no provider answered 200 with an empty body; malformed URLs, an unreachable host, and an unlisted market symbol answered 500; `/web/github` with owner `..` reached the GitHub API root; the agent store refused every run after 30; a chunked memory could never be deleted, because its deleted chunks still blocked it; vector hits ignored project scope; reasoning, coding, and research routing had no way to find a model; Android read `liveSearchTested` under the wrong JSON key.

Fixed each and added `backend/tests/test_review_fixes.py`. Kept the documented rule that a parent with live chunks returns 409. Local pytest on Python 3.13.18: 113 passed. One live `fetch_page("https://example.com/")` through the pinned connection returned the page title. Gradle and Docker were not run locally. Phase 07 was not started.

## 2026-12-16 — Market science knowledge, fundamentals gate, reasoning engine (CP-056)

Read the repository at `main` `63db6bf` in a separate worktree (owner root worktree left unchanged) and wrote the evidence-based gap report `docs/MASTER_INTELLIGENCE_GAP_REPORT.md`. Much of the master-intelligence prompt already existed: market structure, price action, liquidity proxies and regimes in `research/intelligence`; backtest and discovery in `research/discovery`; walk-forward experiments and the test bench in `research/quant`; AMQI X knowledge store; Infinity cycles; paper trading and Phase 14 security.

Implemented the missing pieces as one increment: `research/knowledge/` (catalogue of 9 domains and 112 entries; append-only hash-chained knowledge documents with point-in-time reads, contradictions, outdated detection and search; fundamentals point-in-time gate; 11-section reasoning engine with observation-derived questions), causal MACD/Bollinger/ROC/OBV/VWAP indicators, the missing backtest metrics (annualised return, Calmar, consecutive wins, slippage cost), `/api/v1/knowledge/*` and `/api/v1/reasoning/analyze`, setting `THANOS_KNOWLEDGE_PATH`, 10 route-policy entries and the regenerated security matrix (436 entries). Added `backend/tests/test_knowledge_system.py` (15 tests) and updated two route-count assertions.

Limits kept explicit: no macro or behavioural data feed; the knowledge base is a local single-writer file not joined to AMQI X, Infinity memory or Android; reasoning is stateless; no new Android screens; Android, real phone, Docker, PostgreSQL, Redis and live providers NOT RUN. See CP-056.

## 2026-12-16 — Visual Universe: one theme, AI core, adaptive shell, command access (CP-057)

Worked in a separate worktree `.work/visual` on branch `visual-universe-cp057` from merged `main` `4ff67ac` (CP-056); the owner worktree was not edited. Installed JDK 17, Gradle 8.11.1 and Android SDK 35 under `/tmp`.

Audited the 30 requested screens against the code and wrote `docs/VISUAL_UNIVERSE_AUDIT.md`. Made `ThanosTheme` delegate to `InfinityTheme` so the dark Command Desk palette, typography, shapes and motion tokens apply to every screen; added `teal`, metric/data typography with tabular numerals, light default `LocalContentColor`, and updated shared panels, chips, cards, charts and shapes. Added `VisualUniverse.kt` with 14 AI core states, real-state mapping, the Canvas `ThanosCore`, `AiCoreBadge`, 25 line icons, `ScreenHeader` and `ActionTile`. The core animates only for an active state with lifecycle STARTED and reduced motion off; history returns Idle; determinate rings need a real progress value.

Added `AiChatApi` for the existing `POST /api/v1/ai/chat`, `CommandAccessSheet` (opens 17 real screens, sends free text with busy/cancel/error/read-only answer states, keeps input on error) and the adaptive shell in `ThanosApp.kt` (top bar, status row, alerts, onboarding, rail at 600 dp+, bottom bar below). Restyled Command Center hero/shortcuts, More, Lab, Improve, Pending destinations, Dashboard, Agent Center, Memory Center, Research Center, Workflows, Engineering Center and the Infinity shell header/rail.

Added 24 Android tests (including 5 Robolectric screenshot renders written to `docs/visual/`) and extended the contrast test. Local combined run with JDK 17, Gradle 8.11.1, SDK 35: 325 tests passed; `:app:assembleRemoteDebug` built (13,939,775 bytes). Not done: raw bodies of Market Intelligence, Quant Lab, Trading Center and Security Center; AI Reasoning Center, Knowledge documents, Risk Center, Walk-forward Lab, Experiment Archive, System Diagnostics, watchlist, instrument detail, full chart, Splash; light theme. NOT RUN: real phone/emulator, instrumented tests, `assembleEmbeddedDebug`, TalkBack/font scale, expanded layout view, backend/Docker/PostgreSQL/Redis/MT5/live providers, CI. See CP-057.

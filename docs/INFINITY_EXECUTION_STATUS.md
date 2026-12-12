# THANOS Infinity: execution status

## Checkpoint CP-042 (M28: signed release APK)

- **Branch.** `claude/m28-release-apk-17970905769183`, draft PR #51 (PR #50 was merged before this commit reached it).
- **Scope.** Release signing from the environment or an ignored properties file, versionCode 2 / 0.28.0, the manual `android-release` CI job, a fix found by the emulator smoke test, private delivery.
- **Tests executed.** See `CHECKPOINTS.md` CP-042.
- **NOT RUN.** The APK on a real phone; data acquisition, a cycle and the Live screen on Android.

## Checkpoint CP-041 (M27: research focus, Kraken and the cross-source check)

- **Branch.** `claude/m26-release-apk-179706155619771`, on top of the CP-040 commit, draft PR #50.
- **Scope.** The research focus (pair and timeframe chosen in the app) and its enforcement, Kraken as a second keyless source, ECB reference rates and the cross-source check, the Android target picker (`INFINITY_MASTER_PLAN.md`, "M27").
- **Real data.** Kraken EURUSD H1 (718 bars) against 21 ECB fixings: consistent. Dukascopy 30-day target acquisitions for EURUSD and USDJPY through the focus route. See `CHECKPOINTS.md` CP-041.
- **NOT RUN.** The target picker on a device; NZDUSD and the index CFDs (not added). CI is not counted until GitHub runs it.

## Checkpoint CP-040 (M26: market views and navigation on Android)

- **Branch.** `claude/m26-release-apk-179706155619771`, from main at `fc96a6a` (PR #49 merged), draft PR #50.
- **Scope.** Android only:
  - the Quant Lab Physics section;
  - the Live feed price line, with the regime band and physics gauges on request;
  - `quant/{section}` routes, home research links and the `infinity/programs` route (`INFINITY_MASTER_PLAN.md`, "M26").
- **Tests executed.** See `CHECKPOINTS.md` CP-040.
- **NOT RUN.** These screens on a device or emulator. CI is not counted until GitHub runs it.

## Checkpoint CP-039 (M25: autonomous research programmes)

- **Branch.** `claude/keyless-search-models-ratelimits-179705851421687`, on top of the CP-038 commit `0cacb22` (CI 7/7), while PR #49 is open.
- **Scope.** `research/infinity/program.py` (rounds, pre-registration, forward holdout, verification), the `infinity.program` workflow started by feed snapshots, seven `/infinity/programs` routes, the observatory `data` and `programs` lanes (`INFINITY_MASTER_PLAN.md`, "M25").
  - Android: the Research Programmes tab and the Live Data and Programmes lanes.
- **Beyond the master plan.** The sixth milestone of the approved plan for the user's thirteen-item request.
- **Real data.** A Binance BTCUSDT H1 programme in a fresh store, through the API and the worker. Candidates were pre-registered on the snapshot ending 2026-09-14 23:00 UTC; the later 2,119 bars (to 2026-12-12 07:00 UTC) were fetched only afterwards. Verdicts: 1 `robust_under_stress` (a bar-range equation: magnitude, not direction), 1 `rejected_directional`, 1 `rejected`.
- **Tests executed.** See `CHECKPOINTS.md` CP-039.
- **NOT RUN.** A programme on a phone; a second round (it needs a person to retire the holdout); the Live price, regime and physics charts (not built; M26); CI until GitHub runs it.

## Checkpoint CP-037 (M24: tick replay, measured costs and strategy conditions)

- **Branch.** `claude/m21-market-physics-179700660320631`, on top of the M23 commit `71bb9b3`, while PR #48 is open.
- **Scope.** `research/trading/replay.py` (tick replay, measured costs, replay store), `research/discovery/series.py` and the Phase 08 `series` condition, Strategy DNA 15.1 (measured costs and context filters) (`QUANT_LAB.md` §15; `INFINITY_STRATEGY_DNA.md`, "M24").
  - Five routes: `POST/GET /quant/replays`, `GET /quant/replays/{id}`, `GET /quant/replays/{id}/frames`, `POST /quant/costs`.
  - Android: the Quant Lab Replay player.
- **Beyond the master plan.** The fifth milestone of the approved plan for the user's thirteen-item request.
- **Real data.** EURUSD M1 ticks (5 days): the M23 spread estimators against the measured spread, a replay with an illustrative rule (not a finding), its latency sensitivity and the measured costs.
- **Tests executed.** See `CHECKPOINTS.md` CP-037.
- **NOT RUN.** Strategy DNA with measured costs or a context filter on real data (no real record passes the M15 gate); a replay on a phone; CI until GitHub runs it.

## Checkpoint CP-036 (M23: liquidity, order flow and regimes)

- **Branch.** `claude/m21-market-physics-179700660320631`, on top of the M22 commit `29b60b8`, while PR #48 is open.
- **Scope.** `research/quant/microstructure.py`, PELT, BOCPD and the regime timeline in `regimes.py`, the Kyle and drift-regime templates with their verifier tests, and the `structural_break` question kind (`INFINITY_TEMPLATES.md`, "M23"; `QUANT_LAB.md` §14).
  - Two compute routes: `POST /quant/microstructure` and `POST /intelligence/regimes/timeline`.
  - Android: Quant Lab Liquidity and Regimes sections.
- **Beyond the master plan.** The fourth milestone of the approved plan for the user's thirteen-item request.
- **Real data.** Fresh Binance BTC and ETH H1 with taker flow on every bar. Pre-declared per round: Kyle's λ `out_of_sample_supported` on both forward holdouts; drift regimes rejected on both research splits.
- **Tests executed.** See `CHECKPOINTS.md` CP-036.
- **NOT RUN.** The timeline, microstructure or a flow cycle on a phone; Glosten–Milgrom on a real tick dataset with a forward holdout; the spread estimators against the measured EURUSD spread (the Dukascopy acquisition had not finished; done in M24, CP-037). CI passed 7/7 on `71bb9b3`.

## Checkpoint CP-035 (M22: symbolic regression and law validation)

- **Branch.** `claude/m21-market-physics-179700660320631`, on top of the M21 commit `f53e0aa`, while PR #48 is open.
- **Scope.** GP-2 in `mathlab.py` (`INFINITY_DISCOVERY_ENGINE.md`, "GP-2") and the template verifier (`INFINITY_TEMPLATES.md`, "M22").
  - The verification routes accept `model_test` records; no new route.
  - Android: template verdicts and stages, a Template test section, and the Pareto front.
- **Beyond the master plan.** The third milestone of the approved plan for the user's thirteen-item request.
- **Real data.** The four M21 physics records, pre-declared, are `out_of_sample_supported` on the BTC and ETH H1 forward holdouts. GP-2 on BTC research rows found `next_range = a + b·(rv20 + absret)` again; `next_ret` rejected. A GP-2 bug found by this run (a non-identifiable constant moved for a floating-point gain) was fixed and the run repeated (CHECKPOINTS CP-035).
- **Tests executed.** See `CHECKPOINTS.md` CP-035.
- **NOT RUN.** A template verification or a GP-2 cycle on a phone; the non-physics template families on real holdouts (M23 ran the flow and breaks families). CI passed 7/7 on `29b60b8`.

## Checkpoint CP-034 (M21: market physics)

- **Branch.** `claude/m21-market-physics-179700660320631`, cut from main at `78c4060` (M20 squash-merged as PR #47).
- **Scope.** See `INFINITY_TEMPLATES.md` ("M21: market physics templates").
  - `research/infinity/physics.py` and four physics templates.
  - Calibration scenarios in `controls.py`.
  - `POST /infinity/physics/profile`.
  - Android profile DTOs and the API method.
- **Beyond the master plan.** The second milestone of the approved plan for the user's thirteen-item request.
- **Real data.** BTC and ETH H1 research regions: two templates statistically interesting and reproduced, two rejected; EURUSD M1 refused for flat bars (CHECKPOINTS CP-034).
- **Tests executed.** See `CHECKPOINTS.md` CP-034.
- **NOT RUN.** The profile on a phone. Forward-holdout verification of the physics records was done in CP-035. CI passed 7/7 on `f53e0aa`.

## Checkpoint CP-033 (M20: universal data engine I and forward validation)

- **Branch.** `claude/m20-forward-holdouts-1796978364`, cut from `origin/main` at `7b355b6` (CP-032, PR #46).
- **Scope.** See `QUANT_LAB.md` §13 and `INFINITY_VALIDATION_STANDARD.md` (holdout protocol).
  - Extension feeds, signed flow, the catalogue and resolver.
  - Holdout retirement and the verifier guard.
  - Three API routes and Alembic `0011_feed_extends`.
  - Android Quant Lab: Extends and Until, the catalogue and the resolve form.
- **Beyond the master plan.** The first milestone of the approved plan for the user's thirteen-item request.
- **Real data.** BTC and ETH H1 extended to 2026-11-30; forward holdouts from 2025-01-01; 16 pre-declared candidates verified (CHECKPOINTS CP-033).
- **Tests executed.** See `CHECKPOINTS.md` CP-033.
- **NOT RUN.** A feed or an extension on a phone. CI passed on `166c714` (seven checks).

## Checkpoint CP-032 (M19: live market data)

- **Branch.** `claude/m19-market-data-1796975530`, cut from `origin/main` at `29e17b7` (CP-031, PR #45).
- **Scope.** See `QUANT_LAB.md` §1 and §12.
  - Dukascopy tick bars with a measured spread.
  - Feeds that record closed bars, with checkpoints, a gap ledger and snapshots.
  - Seven API routes and Alembic `0010_quant_feeds`.
  - The Android Live section in the Quant Lab.
- **Beyond the master plan.** Started under the user's standing directive to close gaps without asking for routine approvals.
- **Real data.** Binance BTCUSDT M1 and Dukascopy EURUSD ticks on 2026-12-11. The Dukascopy feed met a real ConnectTimeout and resumed on its next poll.
- **Tests executed.** See `CHECKPOINTS.md` CP-032.
- **NOT RUN.** A feed on a phone; a feed for longer than two polls; CI until GitHub runs it.

## Checkpoint CP-030 (M18: THANOS on the phone alone)

- **Branch.** `claude/infinity-m18-1796940052`, cut from the M17 branch at `56c8c3f` (PR #42, open). Merge PR #42 first.
- **Scope.** See `INFINITY_PHONE.md`.
  - `backend/app/embedded.py`: the backend in one process with SQLite, for the app.
  - The `embedded` APK flavor with Chaquopy, and a pydantic-core wheel built from source.
  - The phone setup screen and Keystore-sealed provider keys.
- **Beyond the master plan.** The user has no server, no Windows computer and no Termux, and chose to embed all of THANOS in the APK.
- **Spike first.** pydantic-core was cross-compiled and a test APK with every backend package was built before any app change. The backend suite was then run with the phone's package versions.
- **Tests executed.** See `CHECKPOINTS.md` CP-030.
- **NOT RUN.** The APK on a phone or an arm64 emulator; Android lint; battery and memory on a phone.

## Checkpoint CP-029 (M17: Live Cognition Observatory)

- **Branch.** `claude/infinity-m17-1796936655`, cut from `origin/main` at `e4cf5e0` (M16, merged as PR #41).
- **Scope.** See `INFINITY_OBSERVATORY.md`.
  - A read-only feed of what THANOS records: workflow events, transitions and knowledge records in five lanes (work, agents, experiments, evidence, decisions).
  - `GET /observatory/snapshot`, `/feed` and `/stream` (Server-Sent Events). The policy has 382 entries.
  - The Android Live section.
  - No migration, no dependency, no new write path.
- **Beyond the master plan.** The user asked for it after M16 ("ئەمەوێت ئەوی سانۆس ئەیکات بە لایڤ ببینرێت و چاودێری بکرێت"). The user was told that `AGENTS.md` advises a new session.
- **Bugs found while building.**
  - Every backfill item carried the head cursor, so resuming from an early item skipped the rest. Each item now carries its own exact cursor.
  - Sorting by id strings put `transition:10` before `transition:9`. The feed now keeps each source's database order.
  - On Android, closing the socket on cancellation was reported as "offline" instead of leaving quietly.
- **Tests executed.** See `CHECKPOINTS.md` CP-029.
- **NOT RUN.**
  - The app on a device or emulator; Android lint.
  - The stream against a real worker under load, many clients, and several API replicas.

## Checkpoint CP-028 (M16: controlled self-improvement, proposals only)

- **Branch.** `claude/infinity-m16-1796933402`, cut from `origin/main` at `f2a42f2` (CI fixes, merged as PR #40).
- **Scope.** See `INFINITY_SELF_IMPROVEMENT.md`.
  - Proposals for `research/infinity/*.py` and new `test_infinity_*` files, with an allowlist and hard refusals in code (`improve.py`).
  - Static checks (Phase 07 review plus an `ast` ban).
  - A regression gate in the Phase 07 Docker sandbox, through the workflow `infinity.improvement`: the Infinity tests, ruff and a fixed-seed calibration benchmark, base against patched.
  - A human decision by someone other than the proposer, with versioned forward and reverse patches. The system applies nothing.
  - Six routes (the policy has 379 entries) and the Android Improvements tab.

  Milestones M1–M16 are done.
- **Directive.** The text of section 6 was not received. M16 implements the master plan's one-line definition within the plan the user approved.
- **Started in the M14/M15 session.** The user was told that `AGENTS.md` advises a new session and that an earlier instruction had excluded M16, and asked for it ("دواتر", "بەڵێ", "بەڵێ دەست پێ بکە").
- **Benchmark.** Five scenarios × five seeds at 3,000 rows, 49 permutations: all pass, about 1.8 s, identical across runs.
- **Tests executed.** See `CHECKPOINTS.md` CP-028.
- **NOT RUN.**
  - The real Docker gate: the daemon is unreachable here, so every gate was `blocked`. No proposal passed a real gate, was approved or was applied.
  - Building the research sandbox image.
  - The Android app on a device or emulator; Android lint.

## Checkpoint CP-027 (M15: strategy invention with Strategy DNA)

- **Branch.** `claude/infinity-m15-1796920689`, cut from `origin/main` at `e563804` (M14, merged as PR #38).
- **Scope.**
  - The `finding` condition in the Phase 08 spec (`signal.py`, `strategy.py`).
  - The M9 gate, a pre-declared grid of at most 36 trials through the Phase 08 ladder, and the `strategy_dna` record (`strategy_dna.py`).
  - A Phase 13 package returned for a human, not submitted.
  - Four synthetic controls; four routes; the workflow `infinity.strategy`.
  - The Android Invent panel and Strategy DNA tab.

  See `INFINITY_STRATEGY_DNA.md`. Milestones M1–M15 are done; M16 is not started.
- **Directive.** The text of section 10 was not received. M15 implements the master plan's one-line definition.
- **Started in the M14 session.** `AGENTS.md` says a later phase should not start in the session of the one before. The user was told this and asked for M15 anyway ("M15").
- **Calibration.** 10 seeds each: planted edge 10/10 survivor; the same edge at 50 bp 10/10 no_survivor; random walk 10/10 refused (M9 rejected); OU volatility 10/10 refused for direction.
- **Real data.** Fresh equation and template cycles on BTCUSDT H1, ETHUSDT H1 and EURUSD M1: 24 equation records, 15 with a magnitude target (refused for direction) and 9 with `next_ret`. M9 gave 8 `rejected` and 1 `supported_not_robust` (EURUSD P feedback). All 24 were refused; **no strategy was invented from real data and no package was built.** M9's holdout stage read the (already used) holdouts once per `next_ret` finding, giving 9 accesses in run-local stores.
- **Tests executed.** See `CHECKPOINTS.md` CP-027.
- **NOT RUN.**
  - Invention, the adversarial suite or a Phase 13 evaluation on real data: the gate refused every real finding.
  - M9 on the real magnitude findings of this run (they are refused for direction whatever M9 says).
  - The Android app on a device or emulator; Android lint.
  - The Compose worker (no Docker daemon).

## Checkpoint CP-026 (M14: cross-disciplinary model templates)

- **Branch.** `claude/infinity-m14-1796917361`, cut from `origin/main` at `74d3dc8` (M13, merged as PR #37).
- **Scope.**
  - Nine model templates (`templates.py`).
  - The `template` question kind, with placebos in the cycle-wide BH family.
  - The M9 bridge for linear-equation templates, and the `model_test` record kind.
  - `GET /infinity/templates` and the `templates` cycle field.
  - Ten calibration scenarios.
  - The Android template picker, tab and finding facts.

  See `INFINITY_TEMPLATES.md`. Milestones M1–M14 were done at this checkpoint; M15 and M16 were not started.
- **Directive.** The text of section 9 was not received. M14 implements the master plan's one-line definition.
- **Started in the M13 session.** `AGENTS.md` says a later phase should not start in the session of the one before. The user was told this and asked for M14 anyway ("start m14").
- **Real data.**
  - BTCUSDT H1 with ETHUSDT H1, before the 2024-07-01 holdout: OU volatility, Omori aftershocks and power-law tails reproduced; P feedback, PI feedback, anomalous diffusion and focal points rejected.
  - EURUSD M1, before a holdout on its last 20%: the same three, plus P feedback (statistically interesting, most likely bid-ask bounce); nothing to replicate on.
  - No placebo passed. No holdout was read, and no M9 verification was run on these findings.
- **Tests executed.** See `CHECKPOINTS.md` CP-026.
- **NOT RUN.**
  - Kyle lambda, and Glosten–Milgrom on real data: no stored dataset has the data either needs.
  - M9 verification of the real-data template findings.
  - The Android app on a device or emulator; Android lint.
  - The Compose worker (no Docker daemon).

## Checkpoint CP-025 (M13: compute universe)

- **Branch.** `claude/infinity-m13-1796901849`, cut from `origin/main` at `6d8c5f1` (M12, merged as PR #36).
- **Scope.** Isolated jobs, a parallel pool and per-principal quotas (`ai/compute`); discovery cycles with `isolation=process` and `parallelism`; `GET /infinity/compute`; and the Android execution choice and compute panel. See `INFINITY_COMPUTE.md`. Milestones M1–M13 are done; M14–M16 are not started.
- **Directive.** The text of section 8 was not received. M13 implements the master plan's one-line definition.
- **Real data.** BTCUSDT and ETHUSDT H1, using only bars before the registered 2024-07-01 holdout. The serial cycle took 25.9 s and the cycle with 4 parallel jobs took 16.0 s, with identical results (73 candidates).
- **Tests executed.** See `CHECKPOINTS.md` CP-025.
- **NOT RUN.**
  - Kernel-level isolation: none exists to test.
  - A GPU job: none is supported.
  - The Compose worker (no Docker daemon).
  - The Android app on a device or emulator; Android lint.

## Checkpoint CP-024 (M12: Idea Lab, governed council, provider intelligence)

- **Branch.** `claude/infinity-m12-1796887285`, cut from `origin/main` at `439bb1d` (M11, merged as PR #35).
- **Scope.** The Idea & Hypothesis Lab (`INFINITY_IDEA_LAB.md`), the 22-role governed council, and provider intelligence (`INFINITY_PROVIDER_INTELLIGENCE.md`). Android screens are in `docs/android/INFINITY_ANDROID.md`. Milestones M1–M12 are done; M13–M16 are not started.
- **Providers.**
  - Configured: none.
  - Called for real: none.
  - Mocked: Anthropic (adapter tests and the HTTP API tests), Gemini and OpenAI-compatible (adapter tests).
  - Live-test outcome: none run. The blocker is that no credential exists in the build environment. Status there is `not_configured`.
- **Defects found and fixed during M12.**
  - The interpreter read "higher volume …" as an upward return direction.
  - A proposal's stored `status: awaiting_approval` overrode its effective status after approval.
  - Related-record lookup read a `dataset` field that `graph.search` does not return. This also failed the review workflow.
- **Guard kept.** The Phase 14 test forbidding `live` in route paths rejected `/ai/intelligence/live-tests`; the route is `/probes`.
- **Tests executed.** See `CHECKPOINTS.md` CP-024.
- **NOT RUN.**
  - Any real provider call.
  - The Android app on a device or emulator, or against a live backend.
  - Android lint.
  - Docker Compose (no Docker daemon).

## Checkpoint CP-023 (M11: Android command center)

- **Branch.** `claude/infinity-m11-1796882839`, cut from `origin/main` at `2c7c548` (M10, merged as PR #34).
- **Scope.** The Android Infinity command center over the real API; see `docs/android/INFINITY_ANDROID.md`. Milestones M1–M11 are done. M12–M16 are not started.
- **Backend defects fixed.**
  - `_controls` now returns `/api/v1/workflow-runs/{id}/{action}`. M9 returned `/api/v1/workflows/executions/...`, which no router serves.
  - Regime-conditional hypotheses now include `condition` in their specification, so the levels of one relation get distinct ids. Stored records written before the fix keep their shared id; the Android finding page warns when a linked hypothesis names a different level.
- **Android defect fixed.** 67 Retrofit paths in six existing APIs carried a second `api/v1/` prefix on top of the base URL, so they resolved to `/api/v1/api/v1/...`. A reflection test now checks every interface.
- **Tests executed.** See `CHECKPOINTS.md` CP-023.
- **NOT RUN.**
  - Instrumented tests on a device or emulator: none is available.
  - Android lint.
  - Docker Compose: no Docker daemon.
  - Nothing was exercised against a live backend from the app. The DTO fixtures are real responses captured from the M10 store with the FastAPI test client.


## Checkpoint CP-022 (M10: cross-asset, regime and anomaly question kinds)

- **Branch.** `claude/infinity-m10-1796880103`, cut from `origin/main` at `3466995` (M9, merged as PR #33). Draft PR #34.
- **Scope.** Three new question kinds whose candidates go through the unchanged M9 stages. No engine was rebuilt: `crossmarket`, `regimes` and `amqi_x.anomalies` are imported as they are. No migration, no new route.
- **Milestones.** M1–M10 are done. M11–M16 are not started. M17 is blocked on the missing directive text.

### Capabilities added

| Capability | Code | Tests |
| --- | --- | --- |
| Derived features with JSON specs: `xa.<INST>.{logret,absret,rv20}`, `regime.{vol,trend,behavior,hmm}`, `anomaly.{abs_ret_z,range_z,volume_z,iforest}`; causal refit schedule for the HMM and the isolation forest (first fit at bar 1,000, refit every 2,000 on at most 2,000 earlier bars) | `research/infinity/features.py` | features |
| Alignment by shared open time, no forward fill, coarser partner refused, overlap ≥ 300; clock check for offset timestamps | `features.cross_values`, `clock_check` | features, calibration |
| Question kinds `cross_asset`, `regime` (label scan plus per-level relations with a heterogeneity test), `anomaly`; placebos `placebo_xa`, `placebo_regime`, `placebo_anomaly` in the cycle-wide BH family | `engine.py`, `hypothesis.py` | cycle |
| Verifier: partner loading cut at its own holdout, clock check in leakage, gates `cross_asset_beyond_own` and `regime_specific`, `regime_method` sensitivity variant, derived features in the truncation audit | `verification.py`, `sensitivity.py`, `temporal.py` | verifier |
| Joint holdout access for two-instrument findings | `HoldoutRegistry.evaluate_joint` | verifier |
| 8 calibration scenarios | `controls.generate_m10`, `run_m10_scenario` | calibration |
| `CycleIn.kinds`, `cross_sources` (≤ 4) through the `infinity.cycle` workflow | `backend/app/api/v1/infinity.py`, `infinity_runtime.py`, `ai/workflows/adapters.py` | api |

Test file: `backend/tests/test_infinity_m10.py` (15 tests, one on PostgreSQL).

### Tests executed

| Command | Result |
| --- | --- |
| `ruff check backend ai scripts research` | `All checks passed!` |
| `THANOS_TEST_POSTGRES_URL=postgresql+psycopg://thanos@127.0.0.1:55432/wftest pytest -q` (in `backend/`) | `518 passed, 1 skipped, 1 warning in 346.43s (0:05:46)` |
| `python scripts/check_module_registry.py` | `module registry ok: 15 modules` |
| `python scripts/check_secrets.py` | `secret scan clean` |
| Android Gradle | NOT RUN: no Android file changed |
| Docker Compose | NOT RUN: no Docker daemon |

### Deviations from the approved plan

- **Fit regions.** The plan fitted the HMM and the isolation forest on `[0, fit_end)` and refitted per fold. They use a causal refit schedule instead, and declare the whole fit window as lookback, so purged CV purges it. One rule serves the cycle, every verifier stage and the truncation audit.
- **Beyond-own gate.** Conditional MI given A's own variable alone let a near-copy common shock through in development. The gate also requires the block-bootstrap CI of MI(B; y) − MI(A; y) to lie above 0.
- **Regime heterogeneity** compares the level's MI with the mean per-level MI elsewhere, and standardises by rv20; pooling the other levels inflated their MI by mixing volatility states.
- **No `cross_lag` sensitivity dimension:** the existing `lag` dimension already shifts the cross source.
- **No new meta-research method:** M10 scans report to `information_scan`.
- **`regime_null`** is a Gaussian walk, not GARCH: a GARCH series has real regime-specific magnitude structure, which the gate correctly finds.

### Defects found and fixed in M10

- The sensitivity grid's `build` parameter shadowed the variant builders (caught by the M9 tests).
- The truncation audit failed on short prefixes a cross feature refuses; such cuts are now reported, not compared.
- An M10 holdout query field would have changed the hash of every M9 query (risking adaptive-reuse invalidation); it is now added only for M10 findings.
- Reverse cross-asset questions ("A about B" after "B about A") were skipped as already tested, because their text has the same words. Repeats of that kind are now judged by key.
- The new workflow inputs were required, which broke cycles without `kinds`.

### Real data (2026-12-10)

BTCUSDT and ETHUSDT H1 (CP-021 versions), discovery on the 13,127 rows before the registered 2024-07-01 holdouts.

| Cycle | Questions | Candidates | Statistically interesting | Controls (wrongly passed) | Seconds |
| --- | --- | --- | --- | --- | --- |
| BTC home, ETH cross, all three kinds | 12 | 252 | 49 | 60 (0) | 83.1 |
| ETH home, BTC cross, all three kinds | 8 (4 cross skipped: defect) | 204 | 46 | 48 (0) | 71.0 |
| ETH home, BTC cross, rerun after the fix | 4 | 48 | 0 | 12 (0) | 11.2 |

Cycle grades of the derived candidates:

| Family | BTCUSDT | ETHUSDT |
| --- | --- | --- |
| cross-asset | 32 inconclusive (failed beyond-own), 4 rejected | 29 inconclusive, 19 rejected (rerun) |
| regime label | 18 out_of_sample_validated, 6 rejected | 18, 6 |
| regime-conditional | 10 out_of_sample_validated, 66 inconclusive, 20 rejected | 11, 63, 22 |
| anomaly | 19 out_of_sample_validated, 2 statistically_supported, 3 inconclusive, 12 rejected | 17, 0, 1, 18 |

The cycle grades are discovery grades on replication only; none of them is a verification verdict.

**Cross-asset.** ETH and BTC move together within the hour (r = 0.84 at lag 0; |r| ≤ 0.03 at lags ±1, ±2; clock check not flagged). Neither carries information about the other's next bar beyond the instrument's own variable. No cross-asset candidate passed, so none was declared or verified, and no joint holdout read happened.

**Pre-declared verification.** Rule, fixed before the cycles: per instrument, the smallest-p cycle-passing cross-asset candidate and regime/anomaly candidate, placebos excluded. The first declaration read a missing key and picked nothing; it was corrected before any holdout read (sha256 of the final declaration `0e6be9b3…a8304`).

| Candidate | BTCUSDT | ETHUSDT |
| --- | --- | --- |
| MI `absret → next_absret` given `regime.vol = high` | supported_not_robust | supported_not_robust |
| holdout (4,416 rows) | supported, p ≤ 1e-6, 0.023 nats | supported, p ≤ 1e-6, 0.013 nats |
| regime_specific | passed, p = 0.01, +0.0097 nats | passed, p = 0.02, +0.0094 nats |
| sensitivity | stable (0.83) | stable (0.94) |
| purged CV | passed | passed |
| reliability | failed: 923 effective rows, 1,223 required | failed: 1,063 effective rows, 1,403 required |

Volatility clustering is stronger inside the high-volatility regime than outside it. It is a magnitude effect, it has no direction, and it is not tradable. Reproduce of the BTC verification: `reproduced`. The holdouts now have 3 configurations left each.

### Calibration (8 M10 scenarios × 10 seeds, α = 0.05, 99 permutations)

| Scenario | 6,000 rows | 3,000 rows |
| --- | --- | --- |
| xa_independent | 0 of 10 false positives (direction and magnitude) | 0 |
| xa_common_shock | 0 beyond-own, 0 direction | 0, 0 |
| xa_planted_lead | 10 of 10, no wrong sign | 9 of 10, no wrong sign |
| xa_timestamp_leak | flagged 10 of 10, 0 direction | 10 of 10, 0 |
| regime_planted | 8 of 10 (at the floor) | **7 of 10: below the floor** |
| regime_null | 0 | 0 |
| anomaly_planted | magnitude 10 of 10, direction 0 | **magnitude 7 of 10: below the floor**, direction 0 |
| anomaly_null | 0 | 0 |

Records: `kr_4a435aaf1d4b4b8b8489829e4051e` (6,000), `kr_77f3790779fe4ec1babdf9236cdb6` (3,000), in the session's calibration store.

### NOT RUN or blocked

- Android and Compose.
- A real-data cycle on PostgreSQL (the synthetic one in the test ran).
- CI on the M10 commit, until it finishes.

## Checkpoint CP-021 (M9: scientific validation and adversarial verification)

- **Branch.** `claude/infinity-m9-1796858330`, cut from `origin/main` at `462377e` (Infinity M1–M8, merged as PR #32). The M9 commit sits on top; its SHA is in `git log`.
- **Scope.** Verification of existing Infinity candidates. No candidate engine was rebuilt, no migration was added, and nothing touches `research/trading`.
- **Milestones (at CP-021).** M1–M9 were done; M10 is now done (CP-022 above).

### Capabilities added

| Capability | Code | Tests |
| --- | --- | --- |
| Candidate re-loading from stored records, chronological 60/20/20 cuts, fit-only bin edges | `research/infinity/finding.py` | all three M9 files |
| Direction: Spearman with block-bootstrap CI, hit rate, conditional MI given magnitude deciles, lag-1 autocorrelation, Roll bounce and sign-reversal tests, cross-asset and cross-timeframe sign consistency | `research/infinity/sign.py` | science, verification |
| Purged and embargoed CV with fold-only preprocessing; leakage audit (look-ahead, truncation, three planted leaks) | `research/infinity/temporal.py` | science |
| Pre-declared sensitivity grid (11 dimensions) and the five classes | `research/infinity/sensitivity.py` | science |
| Stationary block bootstrap, power and MDE, sample adequacy, evidence score without profit | `research/infinity/reliability.py` | science |
| Holdout registry: registration bound to version and content hash, access log, budget, repeat detection, contamination and invalidation | `research/infinity/holdout.py` | verification, api |
| Adversarial battery: 14 scenarios and the candidate-specific placebo, shuffled-label and time-shift checks | `research/infinity/controls.py`, `research/infinity/calibration.py` | science, verification, api |
| Verification orchestrator: 8 resumable stages, evidence package, verdict gates, reproduce | `research/infinity/verification.py` | verification, api |
| Meta-research verification survival per method | `research/infinity/meta.py` | verification |
| Workflows `infinity.verify` and `infinity.calibrate`, 9 routes, route policies | `backend/app/services/infinity_runtime.py`, `backend/app/api/v1/infinity.py`, `ai/workflows/adapters.py` | api |

Test files: `backend/tests/test_infinity_m9_science.py` (25 tests), `test_infinity_m9_verification.py` (14) and `test_infinity_m9_api.py` (4).

### Tests executed

| Command | Result |
| --- | --- |
| `ruff check backend ai scripts research` | `All checks passed!` |
| `THANOS_TEST_POSTGRES_URL=… pytest -q tests/test_infinity*.py` (in `backend/`) | `60 passed, 1 warning in 37.01s` |
| `THANOS_TEST_POSTGRES_URL=postgresql+psycopg://thanos@127.0.0.1:55432/wftest pytest -q` (in `backend/`) | `503 passed, 1 skipped, 1 warning in 242.17s (0:04:02)` |
| `python scripts/check_module_registry.py` | `module registry ok: 15 modules` |
| `python scripts/check_secrets.py` | `secret scan clean` |
| Android Gradle | NOT RUN: no Android file changed |
| Docker Compose | NOT RUN: no Docker daemon |

The PostgreSQL test writes verification records and the holdout register into a fresh schema on a real PostgreSQL 16 server. This closes the CP-020 gap "Infinity records written to PostgreSQL: NOT RUN".

### Real-data verification (2026-12-09)

**Data.** Binance BTCUSDT and ETHUSDT H1, 2023-01-01 to 2024-12-31, acquired again through `AcquisitionService` from `data-api.binance.vision`: 17,543 rows each, versions `6c553938382664886415` (BTC) and `d7ed9c6d23c83405187d` (ETH), one missing bar each, `accepted_with_warnings`. The CP-020 versions (13,127 rows) are exact prefixes of these, which the integrity stage checks.

**Holdouts.** One per instrument, starting 2024-07-01 00:00 UTC (4,416 rows each), budget 12 configurations:

| Instrument | Holdout record | Accesses | Distinct configurations | Budget left | Status |
| --- | --- | --- | --- | --- | --- |
| BTCUSDT | `kr_49c3a8e1ff6c46c088f8baa131821` | 9 | 8 | 4 | active |
| ETHUSDT | `kr_14d9225494fa4e299f757befb4f76` | 8 | 8 | 4 | active |

BTC shows one access more than its configurations because the reproduce run asked an identical query and was served the stored result.

The candidates were found by the CP-020 cycles on the data before the holdout, so the holdout was never read by discovery.

**Verdicts.** Eight CP-020 headline candidates per instrument:

| Candidate | BTCUSDT | ETHUSDT |
| --- | --- | --- |
| `dlog_range` sparse equation | robust_under_stress (holdout R² 0.225) | supported_not_robust: purged CV failed (holdout R² 0.259) |
| MI `logret → next_ret` | supported_not_robust: bounce flag | supported_not_robust: bounce flag |
| TE `logret → next_ret`, lag 1 | inconclusive: direction not established | inconclusive: direction not established; sensitivity parameter_dependent (0.67) |
| MI `logret → next_up` | supported_not_robust: bounce flag | supported_not_robust: bounce flag |
| TE `logret → next_up`, lag 1 | rejected on the holdout (p = 0.06); sensitivity parameter_dependent (0.44) | rejected: the base fails; sensitivity failed (0.17); holdout p = 0.23 |
| MI `absret → next_absret` | robust_under_stress | robust_under_stress |
| MI `rv20 → next_range` | robust_under_stress (holdout 0.081 nats) | robust_under_stress (0.080 nats) |
| `next_range = a + b·(absret + rv20)` | robust_under_stress (holdout R² 0.262) | robust_under_stress (holdout R² 0.285) |

**What this says.**

1. Every robust finding is a **magnitude** finding (volatility clustering and range mean reversion). Each carries `magnitude_only` and has no direction. None of them is a trading signal.
2. The `logret` direction is **negative**: Spearman ρ ≈ −0.071 (BTC) and −0.073 (ETH), with CIs that exclude 0, and hit rates of 0.535 and 0.533. The sign agrees on BTC, ETH and EURUSD M1. The sign of consecutive price changes reverses far more than chance (lag-1 t ≈ −8.7 on BTC and ETH, −4.4 on EURUSD). That is the signature of bid–ask bounce, so the gate `no_bounce_flag` keeps these relations at supported_not_robust. They are not evidence of a predictable move.
3. Transfer-entropy relations on direction were either inconclusive or rejected.
4. **Reproduce.** Re-running the BTC `dlog_range` verification gave the same `result_hash` (`8ab8d154…`): `reproduced`.
5. **Meta-research verification survival.**

   | Method | Verified | Robust | Posterior mean | 90% interval |
   | --- | --- | --- | --- | --- |
   | Information scan | 12 | 4 | 0.357 | 0.165–0.572 |
   | Sparse regression | 3 | 2 | 0.60 | 0.25–0.90 |
   | Genetic programming | 2 | 2 | 0.75 | 0.37–0.98 |

   The samples are far too small to prefer one method.

### Calibration (adversarial battery, 14 scenarios × 10 seeds, α = 0.05, 99 permutations)

| Rows per series | Result | Direction false positives (negative scenarios) | Magnitude false positives | Lowest power | Seconds |
| --- | --- | --- | --- | --- | --- |
| 3,000 | **failed** | 4 of 80 (random walk, GARCH, duplicates, nonstationary: 1 each) | 0 of 20 | coloured noise (+): 7 of 10, below the 0.8 floor | 10.1 |
| 6,000 | met | 0 of 80 | 0 of 20 | 10 of 10 everywhere | 12.1 |
| 10,000 | met | 1 of 80 (time-shifted) | 2 of 20 (random walk, white noise) | 10 of 10 everywhere | 15.4 |

GARCH volatility clustering was detected as magnitude (10 of 10 at 6,000 and 10,000 rows), never as a direction. Duplicated observations and missing intervals were flagged by integrity in every seed. Ten seeds give wide Wilson intervals; see `INFINITY_KNOWN_LIMITATIONS.md`.

### NOT RUN or blocked

- Evidence levels above 2: the directive text is truncated in §12.
- Android and Compose.
- CI on the M9 commit, until it finishes.
- A holdout for EURUSD M1: no newer Dukascopy bars were acquired in this session.

---

## Checkpoint CP-020 history note

CP-020 below was written on `ccr-f4dff11e-himdw7` while draft PR #31 carried it. PR #31 merged the Phase 14 commits first, so M1–M8 were merged separately as PR #32 (`462377e`). The text below is kept as written.

## Checkpoint CP-020 (first Infinity milestone)

- **Branch.** `ccr-f4dff11e-himdw7`. The base is `bacfbd8` (Phase 14, CP-019). The Infinity commit sits on top; its SHA is in `git log`. Draft PR #31 carries this branch.
- **Working tree.** Clean after the commit.
- **Directive.** "THANOS ∞", received truncated inside section 12. The rest has been requested from the user.

## Milestones

See `INFINITY_MASTER_PLAN.md`. M1–M8 are done. M9–M16 are not started. M17 is blocked on the missing text.

## Capabilities added

| Capability | Code | Tests |
| --- | --- | --- |
| The 18-field hypothesis contract, levels 0–2, classifications, priority, budgeted selection, Bayes bound | `research/infinity/hypothesis.py` | 3 |
| MI and transfer entropy with shift nulls, BH, a later-split re-test | `research/infinity/information.py` | 2 (planted lag-1 link found; noise rejected) |
| Dimensions, STLSQ, GP, pipeline null, stability, replication | `research/infinity/mathlab.py` | 4 (planted `0.8ab − 0.5c` found by both searches; noise rejected; dimension rules; replication on new data and on noise) |
| Novelty: syntax, structure, behaviour | `research/infinity/novelty.py` | 1 |
| Knowledge graph: epistemic status, contradictions, neighbourhood, search, as-of | `research/infinity/graph.py` | 2 |
| Meta-research: registry, performance, allocation, meta-experiments, rollback, protected parameters | `research/infinity/meta.py` | 3 |
| Bounded discovery cycle | `research/infinity/engine.py` | 2 (GARCH-like synthetic series with a planted volatility link; the second cycle does not repeat) |
| API (11 routes) and the worker task `infinity.cycle.run` | `backend/app/api/v1/infinity.py`, `backend/app/services/infinity_runtime.py`, `ai/workflows/adapters.py` | 2 (not configured; a cycle through the real worker, with trusted and untrusted callers) |

**Files changed:**

- `research/amqi_x/knowledge.py`: kinds and relations;
- `ai/workflows/events.py`: `infinity.cycle.finished`;
- `backend/app/security/route_policy.py`: 11 entries;
- settings (`THANOS_INFINITY_CYCLE_SECONDS`, `THANOS_INFINITY_MAX_ROWS`), `.env.example`, `main.py`, `router.py`, `workflow_runtime.py`;
- the docs listed in `INFINITY_CHANGELOG.md`.

## Tests executed

| Command | Result |
| --- | --- |
| `ruff check backend ai scripts research` | `All checks passed!` |
| `cd backend && pytest -q tests/test_infinity.py` | `19 passed` |
| `THANOS_TEST_POSTGRES_URL=postgresql+psycopg://thanos@127.0.0.1:55432/wftest pytest -q` (in `backend/`) | `460 passed, 1 skipped, 1 warning in 273.32s (0:04:33)` |
| `python scripts/check_module_registry.py` | `module registry ok: 15 modules` |
| Android Gradle | NOT RUN: no Android file changed |

## Real-data run (2026-12-09)

**Setup.** Two cycles, each `CycleConfig(max_seconds=1800, max_questions=12, permutations=199, gp_seconds=2.0, seed=0)`, on a fresh SQLite knowledge store with a Phase 08 negative-knowledge store. The datasets and their versions are in `INFINITY_DATA_PROVENANCE.md`.

| Home dataset | Replicated on | Questions | Candidates | Statistically interesting | Reproduced (same source) | Independently validated (Dukascopy) | Inconclusive | Rejected | Negative controls passing | Seconds |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| BTCUSDT H1 | ETHUSDT H1, EURUSD M1 | 8 | 103 | 60 | 54 | 57 | 11 | 32 | 0 of 12 | 120.8 |
| ETHUSDT H1 | BTCUSDT H1, EURUSD M1 | 8 | 103 | 58 | 57 | 54 | 12 | 33 | 0 of 12 | 114.4 |

**Graph after both cycles:** 697 records.

- **By kind:**
  - 16 questions;
  - 182 hypotheses;
  - 14 equations;
  - 168 relations;
  - 236 replications;
  - 24 rejected findings, which are negative controls and searches that found no model;
  - 33 contradictions;
  - 22 method runs;
  - 2 reports.
- **By epistemic status:** 434 observations, 141 hypotheses, 106 rejected claims, 16 unknown. None is `fact`.

### What the results say, and what they do not

1. **Magnitude is predictable; this is volatility clustering, which is well known.**
   - `next_range = a + b·(absret + rv20)`, found by GP on BTC, has a test R² of 0.313. With the structure fixed and only the coefficients refitted, it reached a test R² of 0.307 on ETH and 0.358 on EURUSD M1, each p ≤ 1e-6 against its fixed-structure null.
   - `next_absret = a + b·(absret + atr14/close)` has a test R² of 0.156 on BTC, 0.164 on ETH and 0.197 on EURUSD.
   - These are *positive controls on real data*: the engine finds a known effect and replicates it across assets and sources. They are not new science.
2. **The one-step change in range mean-reverts.**
   - `dlog_range = 0.384 − 0.642·range/atr14 + 0.241·volume/vol20` (sparse, BTC, test R² 0.211) replicated on ETH (0.240) and was **rejected** on EURUSD M1.
   - The engine recorded this as a contradiction across scopes and did not overwrite either claim.
3. **No linear return predictability was found.**
   - All four `next_ret` equations were rejected. Their test R² ranged from −0.028 to −0.0006.
4. **Direction has tiny, unsigned dependence.**
   - `logret_t` and `next_up` share about 0.003–0.004 nats of mutual information. That survived on BTC and on ETH and "replicated" on the other datasets.
   - MI and TE are *unsigned*, so a replication says only that the dependence exists, not that its sign is the same. On EURUSD M1, short-horizon returns are commonly negatively autocorrelated (bid–ask bounce), so the BTC/ETH and EURUSD effects may have opposite signs.
   - No sign test, cost model or backtest was applied. **Nothing here is tradable or economically relevant.**
5. **The `next_ret` relations measure magnitude.** Relations between `range_rel`, `atr_rel` or `rv20` and `next_ret` (MI ≈ 0.02–0.05 nats) mostly reflect dependence in the size of next-bar returns, as each record notes.
6. **Contradictions.** 33 were recorded:
   - 32 are across scopes, mostly H1 crypto against M1 FX;
   - 1 is within the same scope.

   All claims involved are kept.
7. **Meta-research, after 2 cycles.** Each figure is a reproduction-rate posterior mean, with its 90% interval:

   | Method | Reproduced / candidates | Posterior mean | 90% interval |
   | --- | --- | --- | --- |
   | Information scan | 109 / 192 | 0.567 | 0.509–0.625 |
   | Sparse | 4 / 8 | 0.50 | 0.25–0.75 |
   | GP | 4 / 6 | 0.625 | 0.34–0.87 |

   Two cycles are too few to prefer one method over another.

## Failures and blockers

- No test failed.
- **Blocked by the directive text:** levels above 2 and the rest of section 12.
- **Not run:**
  - Infinity on PostgreSQL. It uses the AMQI X tables from `0007_amqi`, but no Infinity record was written to PostgreSQL in this session.
  - Android.
  - Docker Compose.

## Next actions

See `INFINITY_NEXT_ACTIONS.md`.

## Resume instructions

1. Read `AGENTS.md`, `PROJECT_MEMORY.md` (the THANOS Infinity rules), `INFINITY_MASTER_PLAN.md` and this file.
2. To reproduce the real-data numbers:
   1. load the three dataset versions;
   2. run `research.infinity.engine.run_cycle` twice on an empty `KnowledgeStore`: BTC home with ETH and EURUSD, then ETH home with BTC and EURUSD;
   3. use the configuration above.

   GP is bounded by wall-clock time, so GP rows can differ on other hardware.
3. Continue with M9: the section-12 verification suite for Infinity candidates. Start with a sign test for unsigned relations, sensitivity to bins and lags, and purged CV.

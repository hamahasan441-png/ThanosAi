# THANOS Infinity: changelog

The repository-wide changelog is `CHANGELOG.md`. This file lists Infinity changes only.

## M28 — 2026-12-12 (CP-042)

- Signed release APK 0.28.0 (versionCode 2), smoke-tested on an emulator (backend, owner, sign-in, target picker, same-key update), sent to the owner only. Fix: a clean Quant Lab load clears an earlier load's error.

## Infinity M27 — 2026-12-12 (CP-041)

- **Research focus:** the owner picks up to three targets (pair and timeframe) in the app. Autonomous scans need it; with it set, cycles, programmes, AMQI X and multi-market work outside it are refused.
- **Sources:** Kraken (keyless, last 720 bars) for EURUSD, GBPUSD, USDCHF, AUDUSD, USDCAD; ECB fixings as a check; `POST /quant/crosscheck`.
- **Android:** the Research target picker, per-target sources, Acquire target and Cross-check.
- Migration `0012_quant_focus`. See CHECKPOINTS CP-041.

## Infinity M26 — 2026-12-12 (CP-040)

- **Android:**
  - a Quant Lab Physics section (one gauge per measurement, with its z against surrogates);
  - a Live feed market view: the newest snapshot's price line, with the regime band and physics gauges on request, each drawn only for its own dataset;
  - routes `quant/{section}` and `infinity/programs`, and research links on the home screen.
- No backend change. The release APK moved to M28.

## Infinity M25 — 2026-12-12 (CP-039)

- **Research programmes** (`research/infinity/program.py`, `infinity-program-1`): a programme bound to one live feed. On each new snapshot it runs a budgeted cycle (M13 quota), pre-registers the first *n* results, waits for the later bars, registers a forward holdout over them through `HoldoutRegistry` and verifies each candidate once (M9 or the M22 template verifier). Pause, resume, stop and `max_rounds`; the next round only after a person retires the holdout. Never promotes, never orders.
- **Workflow:** `infinity.program` (task `infinity.program.step`), started by a `quant.feed.snapshot` subscription; `infinity.program.round` events.
- **API:** `POST`/`GET /infinity/programs`, `GET /infinity/programs/{id}`, `pause`, `resume`, `stop`, `step` (409 policy entries).
- **Observatory:** lanes `data` and `programs`.
- **Android:** a Research Programmes tab and the Live Data and Programmes lanes.
- **Real data:** BTCUSDT H1, 3 candidates pre-registered and verified on 2,119 later bars: a bar-range equation `robust_under_stress` (holdout R² 0.23; volatility mean reversion, not direction), one information relation `rejected_directional`, one rejected. See CHECKPOINTS CP-039.

## Infinity M24 — 2026-12-11 (CP-037)

- **Tick replay** (`research/trading/replay.py`, `replay-1`): a Phase 08 rule replayed on the stored Dukascopy quotes, quote by quote, after a field-for-field rebuild check of the bars; a comparison with the bar backtester; paged frames; a deterministic result hash. Paper only.
- **Measured costs:** the quoted spread and the latency drift from stored quotes, or a bar dataset's spread column.
- **Strategy DNA 15.1:** `cost_source: "measured"` (each bar's observed spread, no commission, 95% coverage) and a `context` filter from a template record the M22 verifier supported out of sample, through the new Phase 08 `series` condition (`research/discovery/series.py`).
- **API:** `POST/GET /quant/replays`, `GET /quant/replays/{id}`, `GET /quant/replays/{id}/frames`, `POST /quant/costs` (400 policy entries).
- **Android:** a Quant Lab Replay player (play, pause, speed, scrub, bid/ask with fills).
- **Real data:** EURUSD (5 days, 358,169 quotes): the rebuild matched all 7,053 bars; Corwin–Schultz got the spread's level right, Roll overstated it, neither tracked its changes. Strategy DNA with measured costs was not run: no real record passes the M15 gate. See `QUANT_LAB.md` §15, `INFINITY_STRATEGY_DNA.md` ("M24") and CHECKPOINTS CP-037.

## Infinity M23 — 2026-12-11 (CP-036)

- **Microstructure** (`research/quant/microstructure.py`, `microstructure-1`): signed flow, Kyle's λ with Newey–West errors, Amihud, Roll and Corwin–Schultz validated against the measured Dukascopy spread, VPIN (taker flow, or a labelled bulk-volume estimate).
- **Change points** (`regimes.py` 9.3): PELT (mean and mean-variance costs), BOCPD with an absorbing run-length bin, and a timestamped regime timeline with causal and retrospective lanes marked.
- **Templates** (`infinity-templates-3`): `game_theory.kyle_lambda` is testable on taker flow; new `statistics.drift_regimes`, asked only by the new `structural_break` question kind. The template verifier tests both on a forward holdout.
- **API:** `POST /quant/microstructure` and `POST /intelligence/regimes/timeline` (395 policy entries); both read only research rows before an active holdout.
- **Android:** Quant Lab Liquidity and Regimes sections, with a VPIN chart and a regime band.
- **Real data:** fresh Binance BTCUSDT and ETHUSDT H1 with taker flow. Kyle's λ is `out_of_sample_supported` on both forward holdouts (a contemporaneous positive control); drift regimes are rejected on both. See `INFINITY_TEMPLATES.md` ("M23"), `QUANT_LAB.md` §14 and CHECKPOINTS CP-036.

## Infinity M22 — 2026-12-11 (CP-035)

- **GP-2** (`mathlab.py`, `infinity-gp-2`): the Pareto front in the record, PySR-score selection on the validation split, Levenberg–Marquardt constant refinement on the training split, `exp`, `square` and `abs`, and a 1e-6 minimum relative gain for front members and refinements.
- **Template verifier** (`template_verify.py`, `infinity-template-verify-1`): integrity, reproduction, placebo and a forward-holdout stage for `model_test` records; verdicts `out_of_sample_supported`, `rejected`, `inconclusive`; never `robust_under_stress`.
- **API:** the verification routes accept `model_test` records (no new route; 393 policy entries).
- **Android:** template verdicts and stages, a Template test section, the Pareto front with a chart.
- **Real data:** the four M21 physics records are `out_of_sample_supported` on the BTC and ETH H1 forward holdouts; GP-2 found `next_range = a + b·(rv20 + absret)` on BTC again. See `INFINITY_TEMPLATES.md`, `INFINITY_DISCOVERY_ENGINE.md` and CHECKPOINTS CP-035.

## Infinity M21 — 2026-12-11 (CP-034)

- **Market physics estimators** (`research/infinity/physics.py`): surrogates (shuffle, phase, IAAFT), DFA and MF-DFA, Lyapunov, correlation dimension with saturation, permutation and sample entropy, BDS, time reversal.
- **Templates** (`infinity-templates-2`): four physics templates, calibrated over ten seeds, refused on series with flat filler bars.
- **API and policy:** `POST /infinity/physics/profile` (393 policy entries).
- **Real data:** multifractality and nonlinear dependence on BTC and ETH H1, each reproduced on the other; chaos and the entropy deficit rejected; EURUSD M1 refused. See `INFINITY_TEMPLATES.md` and CHECKPOINTS CP-034.

## Infinity M20 — 2026-12-11 (CP-033)

- **Extension feeds and signed flow:** stored versions continued exactly, `until` bounds, taker-buy volume kept from Binance, an exact-prefix check on every snapshot.
- **Catalogue and resolver** over every source (`GET /quant/catalogue`, `GET /quant/resolve`).
- **Holdouts:** retirement with a recorded reason; the verifier never reads an earlier active holdout through a later one; version substitution compared on carried columns.
- **API and policy:** three routes (392 policy entries). Alembic `0011_feed_extends`.
- **Real data:** forward holdouts on 2025-01 to 2026-11 for BTC and ETH H1; 16 pre-declared candidates verified. See `INFINITY_VALIDATION_STANDARD.md` and CHECKPOINTS CP-033.

## Infinity M19 — 2026-12-11 (CP-032)

- **Tick bars with a measured spread:** the `dukascopy_ticks` provider builds M1 bars from Dukascopy's hourly tick files. Each bar keeps the spread of its minute's first quote.
- **Live feeds** (`research/quant/feeds.py`): closed bars recorded on a Phase 10 schedule. A feed has leases, a cursor checkpoint, a gap ledger that is never filled, snapshots as dataset versions, and pause, resume and stop. It places no orders.
- **API and policy:** seven `/quant/feeds` routes (389 policy entries). Alembic `0010_quant_feeds`.
- **Android:** the Quant Lab **Live** section.
- **Real data:** Binance BTCUSDT M1 and Dukascopy EURUSD ticks, including a real timeout and its resume. See `QUANT_LAB.md` §12.

## Infinity M18 — 2026-12-11 (CP-030)

- **Embedded runtime** (`backend/app/embedded.py`): API, worker and self-healing in one process on loopback, SQLite, no Redis, production settings, allowlisted provider keys, a JSON bridge.
- **APK:** the `embedded` flavor with Chaquopy (Python 3.13), pinned packages and a pydantic-core wheel built from source (`scripts/android`). The APK is about 59 MB, arm64 only.
- **Phone setup:** backend status, owner creation and Keystore-sealed provider keys (`android/feature/embedded`).
- **Isolation:** reports itself unavailable on Android.
- **Not run on a phone.** See `INFINITY_PHONE.md`.

## Infinity M17 — 2026-12-10 (CP-029)

- **Observatory** (`backend/app/services/observatory.py`): workflow events, transitions and knowledge records as one feed in five lanes.
  - Per-source cursors, decoded strictly; a 2 s settle window.
  - Event payloads redacted and withheld above 4 KB; transition reasons redacted and capped; record payloads never sent.
  - Worker liveness from heartbeats (30 s).
- **API:** `GET /observatory/snapshot`, `/feed`, `/stream` (`research:read`; workflow items need `workflow:read`).
  - The stream sends a hello, the backfill, snapshots, heartbeats and an end after `THANOS_OBSERVATORY_STREAM_SECONDS`, and resumes with `Last-Event-ID`.
  - Limits: 16 streams in total and 2 per principal (429 `stream_limit`).
  - The route policy has 382 entries.
- **Android:** the Live section, with a live mark only while a stream is open and speaking, workers, runs, knowledge activity, lane filters, pause, and backoff with a poll.
- **Tests:** `test_infinity_m17.py` (20); four new Android test classes.
- **NOT RUN:** a device, and load.

## Infinity M16 — 2026-12-10 (CP-028)

- **Proposals** (`improve.py`): whole-file `create`/`replace` change sets for `research/infinity/*.py` modules outside a protected list and for new `test_infinity_*` files.
  - Security, settings, trading, migrations, CI, `AGENTS.md`, the sandbox, the M9 gates, the holdout and M16 itself are refused by name.
  - Existing tests are never modified or deleted. Refused proposals are recorded with their reasons.
- **Static checks:** Phase 07 review plus an `ast` ban on process, network, dynamic-code, filesystem and cross-layer constructs (only constructs the change adds are counted).
- **Gate:** base and patched runs of the Infinity tests, ruff and a fixed-seed calibration benchmark in the Phase 07 Docker sandbox; `blocked` without Docker. Workflow `infinity.improvement`, event `infinity.improvement.finished`.
- **Decision:** `engineering:approve`, refused for the proposer and without a passed gate on the same diff; version `m16-<proposal>-<sha12>`; forward and reverse patches. The system applies nothing.
- **Records:** three knowledge kinds (`improvement_proposal`, `improvement_evaluation`, `improvement_decision`); no migration and no dependency.
- **API:** six routes under `/infinity/improvements`. The route policy has 379 entries.
- **Android:** an Improvements research tab with the diff, the gates, and approve or reject behind a reason and a confirmation. There is no apply button.
- **Sandbox image:** `infrastructure/docker/sandbox-research.Dockerfile` (not built).
- **Tests:** `test_infinity_m16.py` (50); 5 new Android tests.
- **NOT RUN:** the real Docker gate (no daemon).

## Infinity M15 — 2026-12-10 (CP-027)

- **Signal** (`signal.py`): a verified `next_ret` equation as a causal signal with frozen coefficients, centred on the training median, no intercept. It is a new `finding` condition in the Phase 08 spec (`research/discovery/strategy.py`), imported lazily; existing fingerprints are unchanged.
- **Invention** (`strategy_dna.py`):
  - the M9 gate (`equation`, `next_ret`, latest verdict `robust_under_stress`), with refusals recorded;
  - a pre-declared grid of at most 36 trials, counted in the trial ledger and checked against negative knowledge;
  - the Phase 08 ladder (backtest, validation with BH, adversarial suite), stopping at `adversarial_survived`;
  - the `strategy_dna` knowledge kind with lineage;
  - a Phase 13 package returned for a human, not submitted.
  See `INFINITY_STRATEGY_DNA.md`.
- **API:** `POST/GET /infinity/strategies`, `GET /infinity/strategies/{dna_id}`, `GET /infinity/strategies/{dna_id}/package`; workflow `infinity.strategy` with the event `infinity.strategy.finished`. The route policy has 373 entries. No migration and no dependency.
- **Calibration:** four `dna_*` scenarios, 10/10 each.
- **Android:** an Invent panel on equation findings and a Strategy DNA research tab.
- **Tests:** `test_infinity_m15.py` (10); 7 new Android tests.
- **Real data:** 24 equations on BTCUSDT H1, ETHUSDT H1 and EURUSD M1; all refused by the gate; nothing invented.

## Infinity M14 — 2026-12-10 (CP-026)

- **Templates** (`templates.py`): nine models from physics, control and game theory as pre-specified, falsifiable claims. Seven can run on stored OHLCV bars; Kyle lambda and Glosten–Milgrom are refused with reasons. See `INFINITY_TEMPLATES.md`.
- **Cycles:** the `template` question kind (off by default). Placebos join the cycle-wide BH family as negative controls; templates are replicated on the other datasets; refusals are reported in the cycle's `templates` summary. The meta-research method is `template_test`.
- **M9:** linear-equation templates (OU volatility, P feedback) become `equation` records with a `template` structure spec, which M9 rebuilds, purging by the template's lookback. PI feedback and the non-linear templates become `model_test` records, which M9 refuses.
- **API:** `GET /infinity/templates`; the `templates` field on `POST /infinity/cycles`. No migration and no dependency.
- **Calibration:** ten `tpl_*` scenarios: 0 false positives on random walks and Gaussian tails; power from 8 to 10 out of 10.
- **Android:** template kind and picker, Model templates tab, template facts on the finding page.
- **Tests:** `test_infinity_m14.py` (23); 7 new Android tests.
- **Real data:** BTCUSDT and ETHUSDT H1 before 2024-07-01; EURUSD M1 before its last 20%.

## Infinity M13 — 2026-12-10 (CP-025)

- **Compute layer** (`ai/compute`):
  - isolated jobs in child processes (address-space, CPU, file, open-file and wall limits; stripped environment; process-group kill; allowlisted result loader);
  - a parallel pool with a memory budget and deadlines;
  - per-principal admission quotas.
  See `INFINITY_COMPUTE.md`.
- **Cycles:** `isolation=process` runs a cycle's experiments as isolated parallel jobs (`CycleCompute`, job `infinity.experiment`), giving the same findings as a serial cycle. A failed job is reported, and its question stays open. Each report carries `compute`.
- **API:**
  - `POST /infinity/cycles` takes `parallelism` and `isolation`; quota refusals are 429 and unavailable isolation is 503;
  - Idea Lab approvals are admitted by the same quotas;
  - new `GET /infinity/compute` (authenticated, `research:read`).
- **Settings:** six `THANOS_INFINITY_*` compute variables. No migration and no dependency.
- **Android:** an execution choice and a compute panel in Discovery.
- **Tests:** `test_infinity_m13.py` (17); 5 new Android tests.
- **Real data:** BTCUSDT and ETHUSDT H1 before the 2024-07-01 holdout. Serial 25.9 s, parallel 16.0 s, identical results.

## Infinity M12 — 2026-12-10 (CP-024)

- **Idea & Hypothesis Lab** (`ideas.py`, `ideabuilder.py`): ideas, versions, decisions, interpretation with clarifications, 10 candidate categories, formal hypotheses and research proposals. Approval starts one `infinity.cycle`. See `INFINITY_IDEA_LAB.md`.
- **Council** (`agents.py`): 22 governed roles, 12 review dimensions, debate records, workflow `infinity.idea_review`.
- **Providers:** Anthropic and Gemini adapters, explained routing, governed executor, six modes and a benchmark. See `INFINITY_PROVIDER_INTELLIGENCE.md`.
- **Knowledge store:** 11 record kinds; no migration.
- **API:** 25 routes. **Android:** Idea Lab and Provider Intelligence sections.
- **Tests:** `test_infinity_m12_lab.py` (14, one on PostgreSQL), `test_infinity_m12_providers.py` (11) and `test_infinity_m12_api.py` (6); 43 new Android tests.
- **Live provider tests:** none (no credential); all mocked.

## Infinity M11 — 2026-12-10 (CP-023)

- **Android Infinity command center:**
  - Overview, Discovery, Research, Evidence, Knowledge Graph and Activity, plus finding and verification pages;
  - real API only, with typed DTOs, a controller with polling and duplicate guards, Canvas charts and 15 Compose UI tests.
- **Fixed:** verification `controls` links now point to `/api/v1/workflow-runs/{id}/{action}`.
- **Fixed:** regime-conditional hypotheses of different levels no longer share an id.
- **Fixed (Android, pre-existing):** a doubled `api/v1/` prefix in 67 Retrofit paths.

## Infinity M10 — 2026-12-10 (CP-022)

Cross-asset predictors and the regime and anomaly engines as Infinity question kinds. No migration, no new route, no new dependency.

- **New:** `research/infinity/features.py` (derived feature families with JSON specs; reuses `crossmarket`, `regimes`, `amqi_x.anomalies` unchanged).
- **Changed:** `engine.py` and `hypothesis.py` (kinds `cross_asset`, `regime`, `anomaly`; `run_cycle(cross=…)`; reverse cross questions are judged by key), `finding.py` (`feature_spec`, `condition`), `verification.py` (partner loading, clock check, gates `cross_asset_beyond_own` and `regime_specific`, joint holdout), `holdout.py` (`evaluate_joint`), `sensitivity.py` and `temporal.py` (`build=`), `controls.py` and `calibration.py` (8 scenarios).
- **API:** `POST /infinity/cycles` takes `kinds` and `cross_sources` (≤ 4); workflow `infinity.cycle` and task `infinity.cycle.run` take them as optional inputs.
- **Tests:** `test_infinity_m10.py` (15, one on PostgreSQL).
- **Real data:** BTC/ETH H1: no cross-asset predictor beyond own state; regime-conditional volatility clustering `supported_not_robust` on both.

## Infinity M9 — 2026-12-09 (CP-021)

Scientific validation, adversarial verification and evidence integrity. No migration: every new artefact is an append-only, hash-verified record in the AMQI X knowledge store.

- **`research/infinity/`:** `finding.py` (re-test any stored finding on given rows), `sign.py`, `sensitivity.py`, `temporal.py`, `holdout.py`, `controls.py`, `calibration.py`, `reliability.py`, `verification.py`.
- **Changed:** `engine.py` (`state(window=…)`, per-input lookback and horizon metadata; cycles stop at the earliest active holdout), `meta.py` (verification performance per method; verification runs are excluded from discovery performance), `research/amqi_x/knowledge.py` (seven record kinds).
- **`/api/v1/infinity`:** 9 routes (verifications, reproduce, calibrations, holdouts); policies and matrix rows.
- **Workflows:** `infinity.verify` and `infinity.calibrate` (tasks `infinity.verify.run`, `infinity.calibration.run`), resumable stage by stage; events `infinity.verification.finished` and `infinity.calibration.finished`.
- **Setting:** `THANOS_INFINITY_VERIFY_STAGE_SECONDS` (5–70, default 45).
- **Tests:** `test_infinity_m9_science.py` (25), `test_infinity_m9_verification.py` (14, one on PostgreSQL), `test_infinity_m9_api.py` (4).
- **Real data:** BTC and ETH H1 extended to 2024-12-31 from Binance; holdouts Jul–Dec 2024; 16 CP-020 candidates verified.

## Infinity M1–M8 — 2026-12-09 (CP-020)

### Added

- **`research/infinity/`:**
  - `hypothesis.py`
  - `information.py`
  - `mathlab.py`
  - `novelty.py`
  - `graph.py`
  - `meta.py`
  - `engine.py`
- **`/api/v1/infinity`:** 11 routes, all in the route policy.
- **Workflow and task:**
  - the workflow `infinity.cycle`;
  - the task `infinity.cycle.run` (capability `infinity`, permission `research_compute`, idempotent);
  - the event `infinity.cycle.finished`.
- **Settings:** `THANOS_INFINITY_CYCLE_SECONDS` (10–70, default 45) and `THANOS_INFINITY_MAX_ROWS` (1,000–200,000, default 20,000).
- **Knowledge store vocabulary:**
  - kinds: `research_question`, `equation`, `information_relation`, `method_run`, `contradiction`, `meta_experiment`;
  - relations: `contradicts`, `supports`, `replicates`, `similar_to`, `revises`.
- **Tests:** `backend/tests/test_infinity.py` (19 tests).
- **Docs:** `docs/INFINITY_*.md` (15 files).

### Changed

- `docs/PHASE14_API_SECURITY_MATRIX.md`: 333 policy entries.
- `docs/MODULE_REGISTRY.md` (Module 11), `docs/KNOWLEDGE_GRAPH.md` (pointer), and the recovery-set files.

### Not changed

- No migration and no new dependency.
- No Android change.
- Live trading stays hard-disabled.

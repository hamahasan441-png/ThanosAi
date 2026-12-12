# THANOS Infinity: master plan and audit

This plan follows the "THANOS ∞" directive. **The directive's text was cut off inside section 12, after "LEVEL 2 — INITIAL EXPERIMENT".** Sections 1–11 and the start of section 12 were received. Nothing after that point is planned here, and the user has been asked for the rest.

Status words follow the directive:

- IMPLEMENTED AND VERIFIED
- IMPLEMENTED BUT NOT VERIFIED
- PARTIALLY IMPLEMENTED
- MISSING
- BROKEN
- BLOCKED BY EXTERNAL DEPENDENCY

"VERIFIED" in this file means that the feature's automated tests ran and passed in a full suite: `460 passed, 1 skipped` at CP-020, and the CP-021 line in `CHECKPOINTS.md` for M9. Where a real-data run is recorded, the checkpoint is named. `docs/MODULE_REGISTRY.md` keeps its own, stricter vocabulary, and no module there is VERIFIED.

## Section 1: audit of Phases 08–14

### Phase 08: discovery and intelligence (`research/discovery`)

| Feature | Status | Evidence |
| --- | --- | --- |
| Versioned dataset store, quality reports, CSV and bi5 parsing | IMPLEMENTED AND VERIFIED | `test_phase08.py`; real datasets used in CP-016 to CP-020 |
| Feature library, chart detectors, backtester, adversarial suite, statistics (BH, Holm, deflated Sharpe, bootstrap) | IMPLEMENTED AND VERIFIED | `test_phase08.py` |
| Negative-knowledge store | IMPLEMENTED AND VERIFIED | `test_phase08.py`, `test_phase09.py`; Infinity mirrors its rejections there |
| Experiment registry with reproduction | IMPLEMENTED AND VERIFIED | `test_phase12.py` (CP-017) |
| Sentiment, news, calendar | MISSING | no data source exists; never fabricated |

### Phase 09: chart intelligence (`research/intelligence`)

| Feature | Status | Evidence |
| --- | --- | --- |
| Liquidity, zones, structure, MTF, regimes, sessions, patterns, profiles, cross-market | IMPLEMENTED AND VERIFIED | `test_phase09.py` |
| Hypotheses, challenge, ranking, reports, orchestrator, schedules | IMPLEMENTED AND VERIFIED | `test_phase09.py` |
| Android Research Center | IMPLEMENTED BUT NOT VERIFIED | Gradle JVM tests passed in earlier phases; not re-run in this session; no device test |

### Phase 10: workflows (`ai/workflows`)

| Feature | Status | Evidence |
| --- | --- | --- |
| Engine, state machine, retries, approvals, scheduler, events, dead letters | IMPLEMENTED AND VERIFIED | `test_phase10*.py`, including real PostgreSQL 16 in this run |
| Redis Streams queue and worker | IMPLEMENTED AND VERIFIED | `test_phase10_infra.py` (real Redis, earlier phase); tests in the suite |
| Compose deployment | IMPLEMENTED BUT NOT VERIFIED | `docker compose up` not run in this session |

### Phase 11: quant lab (`research/quant`)

| Feature | Status | Evidence |
| --- | --- | --- |
| Acquisition (Binance, Dukascopy), instruments, quality, experiments, comparisons | IMPLEMENTED AND VERIFIED | `test_phase11.py`; real acquisitions on 2026-12-09 (registry, Module 10) |
| Paid or credentialed data providers | BLOCKED BY EXTERNAL DEPENDENCY | no credentials configured |

### Phase 12: AMQI X (`research/amqi_x`)

| Feature | Status | Evidence |
| --- | --- | --- |
| Knowledge store, lineage, trials, holdout register, decisions, programs | IMPLEMENTED AND VERIFIED | `test_phase12.py`; real-data run CP-016 and CP-017 |
| Motif, grammar and genome engines, anomalies, hypothesis lab, causal ladder, evolution, time machine, synthetic universe | IMPLEMENTED AND VERIFIED | `test_phase12.py`; calibration with 992 tests and 0 false out-of-sample findings (CP-017) |
| Narration through a selected provider | IMPLEMENTED BUT NOT VERIFIED | refusal paths tested; no real provider call in this session |
| Sections after 15.1 of the Phase 12 prompt | MISSING | that prompt was truncated |

### Phase 13: trading and MT5 (`research/trading`)

| Feature | Status | Evidence |
| --- | --- | --- |
| Paper trading, risk engine, simulator, portfolio, kill switch, journal, eligibility ladder | IMPLEMENTED AND VERIFIED | `test_phase13.py`; four pre-declared rules rejected on real data (CP-018) |
| MQL5 bridge EA | BLOCKED BY EXTERNAL DEPENDENCY | never compiled; no MetaTrader 5 terminal available |
| Live order execution | MISSING (by policy) | refused at startup; no order path exists |

### Phase 14: security (`backend/app/security`)

| Feature | Status | Evidence |
| --- | --- | --- |
| Route policy for every route, sessions, MFA, RBAC and ABAC, service tokens, idempotency, rate limits | IMPLEMENTED AND VERIFIED | `test_phase14_*.py` (81 tests) |
| Audit chain (append-only on PostgreSQL), incidents, encrypted backups, recovery registry | IMPLEMENTED AND VERIFIED | `test_phase14_postgres.py`, `test_phase14_recovery.py` |
| Agent governance, provider guard, MT5 v2 signatures | IMPLEMENTED AND VERIFIED | `test_phase14_governance.py`, `test_phase14_adversarial.py` |
| External incident notifier, cross-process rate limits | MISSING | `KNOWN_ISSUES.md` |
| Real disaster-recovery restore into PostgreSQL | IMPLEMENTED BUT NOT VERIFIED | not run |
| Android Keystore and Security Center | IMPLEMENTED BUT NOT VERIFIED | JVM tests in Phase 14; no device |

Nothing was classified BROKEN: every test in the suite passed.

### Dependency graph

```mermaid
flowchart LR
  P08[08 Discovery<br/>datasets, stats, negative knowledge] --> P09[09 Intelligence]
  P08 --> P11[11 Quant lab<br/>acquisition]
  P11 --> P12[12 AMQI X<br/>knowledge store]
  P09 --> P12
  P10[10 Workflows<br/>worker, queue] --> P11
  P10 --> P12
  P10 --> P13[13 Trading<br/>paper only]
  P12 --> P13
  P14[14 Security<br/>policy, audit, governance] --> P10
  P14 --> P13
  P12 --> INF[THANOS Infinity<br/>research/infinity]
  P08 --> INF
  P10 --> INF
  P14 --> INF
```

## Milestones

| # | Milestone | Directive section | State |
| --- | --- | --- | --- |
| M1 | Hypothesis contract, levels 0–2, classifications, priority and budget, Bayes bound | 2, 3, 12 (start) | **done** |
| M2 | Information-theoretic discovery with nulls, FDR and replication | 2 | **done** |
| M3 | Mathematical lab: dimensions, STLSQ, GP, pipeline null, replication | 4 | **done** (no ODE/PDE identification, manifold learning or Bayesian model search) |
| M4 | Novelty and similarity | 2 | **done** (measured; not yet a search objective) |
| M5 | Knowledge graph: epistemic status, contradictions, lineage, search, as-of | 7 | **done** (lexical search; no papers or agents linked) |
| M6 | Meta-research: registry, performance, allocation, meta-experiments, rollback | 5 | **done** (no API for meta-experiments) |
| M7 | Bounded discovery cycle with controls and replication; API; worker task | 2, 3, 8 (partial), 12 (partial) | **done** |
| M8 | Real-data cycles on BTC, ETH and EURUSD | 1 | **done** (CP-020) |
| M9 | Scientific validation, adversarial verification and evidence integrity: sign, sensitivity, leakage, purged CV, holdout protocol, calibration, reliability, evidence packages, reproduction | 12 + the M9 directive | **done** (CP-021; see "M9" below) |
| M10 | Cross-asset predictors and the regime and anomaly engines as Infinity question kinds | 2 | **done** (CP-022; see "M10" below) |
| M11 | Android Infinity command center: six sections, finding and verification pages, real API only | 1 + the M11 directive | **done** (CP-023; see "M11" below; nothing run on a device) |
| M12 | Governed Infinity agents (22 roles) with debate records; extended by the M12 directive with the human Idea & Hypothesis Lab and multi-provider orchestration | 11 + the M12 directive | **done** (CP-024; see "M12" below; no provider live-tested) |
| M13 | Compute universe: parallel jobs, quotas, isolation | 8 | **done** (CP-025; see "M13" below; process containment, not a kernel sandbox; no GPU) |
| M14 | Cross-disciplinary adapter (physics, control and game-theory models as hypothesis templates) | 9 | **done** (CP-026; see "M14" below; nine templates, two untestable on stored data; only linear-equation templates reach M9) |
| M15 | Strategy invention with Strategy DNA, routed through the Phase 11–13 ladders | 10 | **done** (CP-027; see "M15" below; gated on M9 `robust_under_stress` + `next_ret`; nothing invented from real data, because no directional finding passed M9) |
| M16 | Controlled self-improvement of code: proposals, sandbox, regression gate, human approval | 6 | **done** (CP-028; see "M16" below; proposals only, never applied by the system; the real Docker gate was NOT RUN: no daemon) |
| M17 | Live Cognition Observatory: workflow work, agents, experiments, evidence and decisions on Android while they happen (read-only) | beyond the plan (user request after M16) | **done** (CP-029; see "M17" below; read-only SSE over existing tables; not run on a device) |
| M18 | THANOS on the phone alone: the backend and engines embedded in the APK (Chaquopy), with SQLite, in-app owner setup and provider keys | beyond the plan (user request after M17: no server, no PC, no Termux) | **done** (CP-030; see "M18" below; builds and tests here; NOT RUN on a phone) |
| M19 | Live market data, starting with Dukascopy tick bid/ask | beyond the plan (user request after M16) | **done** (CP-032; see "M19" below; closed bars only; not run on a phone) |
| M20 | Universal market data engine I and forward validation: extension feeds, signed flow, a catalogue and resolver, holdout retirement, a verifier guard, and a real forward holdout | beyond the plan (13-item request, 2026-12-11) | **done** (CP-033; see "M20" below; every CP-021 candidate re-verified on 2025-01 to 2026-11) |
| M21 | Market physics: surrogates, fractal scaling, chaos, entropy and nonlinearity estimators as templates and a descriptive profile | beyond the plan (13-item request, 2026-12-11) | **done** (CP-034; see "M21" below; calibrated over ten seeds; forward-holdout verification of physics records waits for M22) |
| M22 | Symbolic regression and law validation: GP-2 (Pareto front, PySR score, constant refinement, more operators) and a template verifier with a forward-holdout stage | beyond the plan (13-item request, 2026-12-11) | **done** (CP-035; see "M22" below; the four M21 physics records verified on the forward holdout: all `out_of_sample_supported`) |
| M23 | Liquidity, order flow and regimes: microstructure measures, PELT and BOCPD, the regime timeline, the Kyle and drift-regime templates and the `structural_break` question kind | beyond the plan (13-item request, 2026-12-11) | **done** (CP-036; Kyle's λ `out_of_sample_supported` on the BTC and ETH H1 forward holdouts; drift regimes rejected) |
| M24 | Tick replay, measured costs and strategy conditions: quote-by-quote replay of a Phase 08 rule on stored Dukascopy quotes, measured spread and latency drift, Strategy DNA measured costs and context filters | beyond the plan (13-item request, 2026-12-11) | **done** (CP-037; real EURUSD replay with a full rebuild match; DNA on real data not run: no record passes the M15 gate) |
| — | Keyless web search, changeable provider models and HTTP 429 handling | user request between M24 and M25 (2026-12-11) | **done** (CP-038; not an Infinity milestone; NOT RUN on a phone) |
| M25 | Autonomous research programmes: a programme bound to one live feed runs a budgeted cycle on each new snapshot, pre-registers its candidates, registers a forward holdout over the later bars and verifies them; observatory Data and Programmes lanes; Android Programmes tab | beyond the plan (13-item request, 2026-12-11) | **done** (CP-039; real BTCUSDT H1 programme: 3 candidates pre-registered, verified on 2,119 later bars: 1 `robust_under_stress`, 1 `rejected_directional`, 1 `rejected`; Live price, regime and physics charts not built; NOT RUN on a phone) |
| M26 | Android integration: Quant Lab Physics section, Live feed price line with regime band and physics gauges, section routes and home links | beyond the plan (13-item request, 2026-12-11) | **done** (CP-040; JVM and Robolectric tests; NOT RUN on a device) |
| M27 | Instrument universe (7 majors, gold, silver, 6 index CFDs), Kraken and ECB as further keyless sources, a cross-source check, and a research focus (pair and timeframe chosen in the app) | user request (2026-12-12) | **done in part** (CP-041: focus, Kraken, ECB, cross-check, Android picker; NZDUSD, Dukascopy mappings for the new pairs and the index CFDs NOT ADDED — Dukascopy probe throttled) |
| M28 | Signed release APK (former M26 release items), sent to the user only | beyond the plan (13-item request, 2026-12-11) | **done** (CP-042: signed 0.28.0, emulator smoke test, delivered privately; NOT RUN on a real phone) |
| — | The rest of section 12 and anything after it (was numbered M17 until CP-029) | 12+ | **blocked: text not received** |

## History of this plan

- CP-020: M1–M8 were built on branch `ccr-f4dff11e-himdw7`, opened as draft PR #31 together with Phase 14. Phase 14 merged first as PR #31 (`d8a7705`), so M1–M8 were re-sent as PR #32 and merged as `462377e`.
- CP-021: M9 was specified by a separate directive ("THANOS INFINITY — M9: Scientific Validation, Adversarial Verification & Evidence Integrity") and built on branch `claude/infinity-m9-1796858330` from `462377e`.
- CP-023: M11 was specified by a separate directive ("THANOS INFINITY — M11: The Ultimate Android Scientific Research Command Center") and built on branch `claude/infinity-m11-1796882839` from `2c7c548` (M10, PR #34).
- CP-024: M12 was specified by a separate directive ("THANOS INFINITY — M12: Human-Guided Idea & Hypothesis Lab + Governed Multi-Agent Intelligence + Real Multi-Provider Orchestration") and built on branch `claude/infinity-m12-1796887285` from `439bb1d` (M11, PR #35).
- CP-025: M13 was started at the user's request ("start m13") after M12 merged (PR #36, `6d8c5f1`). The text of directive section 8 was not received, so M13 implements the one-line definition in this table. Built on branch `claude/infinity-m13-1796901849`.
- CP-026: M14 was started at the user's request ("start m14") after M13 merged (PR #37, `74d3dc8`). The text of directive section 9 was not received, so M14 implements the one-line definition in this table. Built on branch `claude/infinity-m14-1796917361`.
- CP-027: M15 was started at the user's request ("M15") in the M14 session, after M14 merged (PR #38, `e563804`); the user was told that `AGENTS.md` advises a new session. The text of directive section 10 was not received, so M15 implements the one-line definition in this table. Built on branch `claude/infinity-m15-1796920689`.
- CP-028: M16 was started at the user's request ("دواتر", then "بەڵێ" and "بەڵێ دەست پێ بکە" to the plan) in the M14/M15 session, after the CI fixes merged (PR #40, `f2a42f2`); the user was told that `AGENTS.md` advises a new session and that an earlier instruction had excluded M16. The text of directive section 6 was not received, so M16 implements the one-line definition in this table within the approved plan: proposals only, a fixed allowlist, the Docker sandbox gate, and approval by someone other than the proposer. Built on branch `claude/infinity-m16-1796933402`.
- CP-029: M17 is not in the original plan. After M16 merged (PR #41, `e4cf5e0`) the user asked for five capability areas to be assessed, then asked that what THANOS does be seen and monitored live on Android and that the plan be started ("ئەمەوێت ئەوی سانۆس ئەیکات بە لایڤ ببینرێت و چاودێری بکرێت و دەست پێ بکە پلانەکانت"). The user was told that `AGENTS.md` advises a new session; continuing in the same session was the user's decision. The recommended order was the observatory (M17), then live market data from Dukascopy ticks (now M19; M18 became THANOS on the phone alone after the user said they have no server or PC). The blocked row for the rest of section 12 lost its number M17 to avoid two meanings. Built on branch `claude/infinity-m17-1796936655`.
- CP-030: M18 is not in the original plan. The user said they have no server and no Windows computer and want everything in the app ("من سێرڤەرم هەیە نە کۆمپیوتە ویندۆس هەموشتێکم لە ناو ئەم ئەپەیا دەوێت"), then "mobile only, no Termux, everything in the Android app", and chose embedding all of THANOS in the APK from the options offered, accepting a larger APK and no test on a phone here. Built on branch `claude/infinity-m18-1796940052` from the M17 branch (PR #42, not yet merged).
- CP-032: M19 was started under the user's standing directive to act as the autonomous engineering director, close the remaining gaps, and not ask for approval of routine engineering decisions. It replaces the earlier note that its scope would be confirmed first. The scope is closed bars from public sources only: tick bars with a measured spread, and feeds. Built on branch `claude/m19-market-data-1796975530` from `29e17b7`.
- CP-033: M20–M26 follow a request in Sorani for thirteen capabilities, a search of GitHub sources to make them simpler, and a release APK at the end. The user approved the plan and chose that the agent creates the signing key and that the APK goes to the user only. GitHub libraries are used as algorithm references and are not runtime dependencies: the phone has numpy 1.26 and no scipy. M20 continues the approved forward-holdout milestone. Built on branch `claude/m20-forward-holdouts-1796978364` from `7b355b6`.
- CP-034: M21 continues the approved plan on a new branch, `claude/m21-market-physics-179700660320631`, from main after the user squash-merged PR #47 (M20) as `78c4060`.
- CP-035: M22 is committed on the same branch while its PR (#48, M21) is still open.
- CP-036: M23 is committed on the same branch, after CI passed 7/7 on the M22 commit `29b60b8`.
- CP-037: M24 is committed on the same branch, after CI passed 7/7 on the M23 commit `71bb9b3`.
- CP-038: After CI passed 7/7 on the M24 commit `b5b3458`, the user squash-merged PR #48 (M21–M24) as `d69066d`. They then asked for keyless web search, changeable provider models and HTTP 429 fixes, which is not an Infinity milestone. That work comes first, on a new branch from main, as CP-038. M25 and M26 move to CP-039 and CP-040.
- CP-039: M25 is committed on the CP-038 branch while its PR (#49) is still open, after CI passed 7/7 on the CP-038 commit `0cacb22`.
- CP-040: The user squash-merged PR #49 as `fc96a6a`; CI then passed 7/7 on the M25 commit `2e3615b`. M26 starts on a new branch from main. During M26 the user asked (2026-12-12) for every major pair, gold, silver and indices from several free sources, with a target pair and timeframe chosen in the app. That becomes M27, and the release APK moves to M28, so that it carries M27.
- CP-041: M27 is committed on the M26 branch while PR #50 is open. The user first rejected a plan that made the target a list of pairs: the app should offer the pair and the timeframe, and the rest follows.
- CP-022: M10 was planned from this file at the user's request after M9 merged (PR #33, `3466995`), and built on branch `claude/infinity-m10-1796880103` (draft PR #34).

## M10 (CP-022)

| Item | Status | Where |
| --- | --- | --- |
| Derived feature families (cross-asset, regime, anomaly) with JSON specs, causal fits and truncation-audited | IMPLEMENTED AND VERIFIED | `research/infinity/features.py` |
| Question kinds `cross_asset`, `regime`, `anomaly` with placebos in the cycle-wide BH family | IMPLEMENTED AND VERIFIED | `engine.py`, `hypothesis.py` |
| Verifier support: partner loading, clock check, gates `cross_asset_beyond_own` and `regime_specific`, regime-method sensitivity, joint holdout | IMPLEMENTED AND VERIFIED | `verification.py`, `holdout.py`, `sensitivity.py`, `temporal.py` |
| 8 calibration scenarios | IMPLEMENTED AND VERIFIED at 6,000 rows; two power targets missed at 3,000 | `controls.py`; CP-022 |
| API: `kinds` and `cross_sources` on `POST /infinity/cycles` | IMPLEMENTED AND VERIFIED | no new route or policy |
| Real data: BTC/ETH H1 cycles and pre-declared verification | done | no cross-asset predictor beyond own state; regime-conditional volatility clustering `supported_not_robust` |
| Market-wide factors from several instruments, structural-break (CUSUM) questions | not built | `INFINITY_NEXT_ACTIONS.md` |

## M9 (CP-021)

| Directive section | Status | Where |
| --- | --- | --- |
| 1 Audit | IMPLEMENTED AND VERIFIED | this file; the gaps named in CP-020 (no sign test, no sensitivity, no purged CV, no holdout on Infinity candidates) are closed |
| 2 Directional sign verification | IMPLEMENTED AND VERIFIED | `research/infinity/sign.py`; `test_infinity_m9_science.py` |
| 3 Sensitivity | IMPLEMENTED AND VERIFIED | `research/infinity/sensitivity.py` |
| 4 Purged and embargoed CV, leakage | IMPLEMENTED AND VERIFIED | `research/infinity/temporal.py` (reuses `rigor.purged_kfold`, `data_quality.check_lookahead`, `check_split_leakage`) |
| 5 Holdout integrity | IMPLEMENTED AND VERIFIED | `research/infinity/holdout.py` (reuses the AMQI X holdout register); real holdouts on BTC and ETH H1, Jul–Dec 2024 |
| 6 Adversarial testing | IMPLEMENTED AND VERIFIED | `research/infinity/controls.py`, `calibration.py`; 14 scenarios × 10 seeds at three sample sizes |
| 7 Statistical reliability | IMPLEMENTED AND VERIFIED | `research/infinity/reliability.py` |
| 8 Evidence package | IMPLEMENTED AND VERIFIED | `research/infinity/verification.py` (`verification_report` records) |
| 9 Integration | IMPLEMENTED AND VERIFIED | knowledge graph claims and contradictions, meta-research verification performance, the evidence ladder, the Phase 08 experiment registry, cycles honouring holdouts; no path to Phase 13 eligibility |
| 10 API and workflow | IMPLEMENTED AND VERIFIED | 9 routes, workflows `infinity.verify` and `infinity.calibrate`, pause/resume/cancel through `/workflows` |
| 11 Performance | IMPLEMENTED AND VERIFIED, within limits | 200,000-row series bounded by `max_rows`; determinism and resumption tested; no multi-process parallelism |
| 12 Tests | IMPLEMENTED AND VERIFIED | `503 passed, 1 skipped` with PostgreSQL 16 (CP-021); Android NOT RUN (no Android change); CI pending at the time of writing |

## Completion

No completion percentage is given. The directive forbids invented percentages, and the milestones are not of equal size. The state of each milestone is in the table above and in `INFINITY_EXECUTION_STATUS.md`.

## M11 (CP-023)

The Android command center is documented in `docs/android/INFINITY_ANDROID.md`:
- screens, routes and the endpoint behind each;
- missing backend capabilities;
- the security review, accessibility and performance;
- the tests executed.

It reuses the app's networking, auth, Hilt and navigation, and adds no runtime dependency. Two backend defects found while wiring it were fixed in the same change:
1. the verification `controls` links pointed to a path no router serves;
2. regime-conditional relations of different levels shared one hypothesis id, so a "high" finding linked to the "low" hypothesis.


## M12 (CP-024)

| Directive part | Status | Where |
| --- | --- | --- |
| A. Idea Lab: drafts, versions, history, archive; origins kept apart; statuses; Hypothesis Builder with clarification instead of guessing; research proposals needing approval | IMPLEMENTED AND VERIFIED | `research/infinity/ideas.py`, `ideabuilder.py`; `INFINITY_IDEA_LAB.md` |
| B. 10 candidate categories; adversarial review over 12 dimensions; AI suggestions with origin, sources, reason, confidence label, unknowns and test | IMPLEMENTED AND VERIFIED | `ideabuilder.py`, `agents.py`; three categories are honestly "not testable now" |
| C. 22 governed roles; a Phase 14 check before every operation; debate records; majority is not proof | IMPLEMENTED AND VERIFIED | `research/infinity/agents.py`, `backend/app/security/agents.py` |
| D. Providers: native Anthropic and Gemini, OpenAI-compatible extended; verified/declared/unknown metadata; sourced prices; controlled discovery; explained routing; governed executor; six modes; versioned benchmark | IMPLEMENTED AND VERIFIED with mocked transports | `ai/providers`, `ai/routing`, `ai/benchmarks`; `INFINITY_PROVIDER_INTELLIGENCE.md` |
| D. Live provider tests | BLOCKED: no credential in the environment | every provider is `not_configured` here; nothing live is claimed |
| E. Workflow chain to `infinity.cycle` and M9; Phase 10 pause, resume, cancel | IMPLEMENTED AND VERIFIED | workflows `infinity.idea_review`, `infinity.provider_benchmark`; approval starts `infinity.cycle` |
| F. Schema and API | IMPLEMENTED AND VERIFIED | no migration (11 record kinds in the knowledge store); 25 authenticated routes with Phase 14 policies |
| G. Android | IMPLEMENTED AND VERIFIED on the JVM; not run on a device | `docs/android/INFINITY_ANDROID.md` |
| H. Tests | IMPLEMENTED AND VERIFIED | 31 backend tests in three files; 43 new Android tests |
| I. Docs | done | this file, CP-024 and the files it lists |

## M13 (CP-025)

| Item | Status | Where |
| --- | --- | --- |
| Isolated jobs: registered research functions in child processes with address-space, CPU, file and wall limits, a stripped environment, a process-group kill and an allowlisted result loader | IMPLEMENTED AND VERIFIED | `ai/compute/isolation.py`, `child.py`; `INFINITY_COMPUTE.md` |
| Parallel jobs under a slot and memory budget, with deadlines | IMPLEMENTED AND VERIFIED | `ai/compute/pool.py` |
| Discovery cycle experiments as isolated parallel jobs; the same findings as a serial cycle; failed jobs reported and their questions left open | IMPLEMENTED AND VERIFIED | `research/infinity/engine.py` (`CycleCompute`), `compute_jobs.py` |
| Per-principal admission quotas (active cycles, CPU seconds in 24 h), charged at the upper bound when a cycle is admitted | IMPLEMENTED AND VERIFIED | `ai/compute/quota.py`, `InfinityRuntime.admit_cycle`; no migration |
| `GET /infinity/compute` and the `parallelism` and `isolation` fields of `POST /infinity/cycles` | IMPLEMENTED AND VERIFIED | `backend/app/api/v1/infinity.py`; Phase 14 policy |
| Android: execution choice and compute panel | IMPLEMENTED AND VERIFIED on the JVM; not run on a device | `docs/android/INFINITY_ANDROID.md` |
| GPU jobs, kernel-level isolation (namespaces, cgroups, seccomp), a cross-worker scheduler | NOT BUILT | `INFINITY_COMPUTE.md` "Not built"; `INFINITY_KNOWN_LIMITATIONS.md` |
| Isolated verification and calibration stages | NOT BUILT | they still run in the worker |

## M14 (CP-026)

| Item | Status | Where |
| --- | --- | --- |
| Template registry: nine templates from physics, control and game theory, each with mapping, prediction, baseline, falsification, placebo, required data and limitations | IMPLEMENTED AND VERIFIED | `research/infinity/templates.py`; `INFINITY_TEMPLATES.md` |
| Template tests for the families linear, scaling, events, tail, levels and spread, each with a placebo | IMPLEMENTED AND VERIFIED (10-seed calibration, synthetic) | `templates.py`; `controls.py` `M14_SCENARIOS` |
| The `template` question kind in the discovery cycle: cycle-wide BH, placebos as negative controls, replication, refusals with reasons | IMPLEMENTED AND VERIFIED | `research/infinity/engine.py`, `hypothesis.py`, `meta.py` (`template_test`) |
| M9 bridge for templates whose claim is one linear equation (OU volatility, P feedback); `model_test` records for the rest, refused by M9 | IMPLEMENTED AND VERIFIED | `mathlab._design`, `finding.py`, `temporal.py` |
| `GET /infinity/templates`; the `templates` field of `POST /infinity/cycles` | IMPLEMENTED AND VERIFIED | `backend/app/api/v1/infinity.py`; Phase 14 policy |
| Android: the template kind and picker, a Model templates research tab, template facts on the finding page | IMPLEMENTED AND VERIFIED on the JVM; not run on a device | `docs/android/INFINITY_ANDROID.md` |
| Kyle lambda; Glosten–Milgrom on real data | NOT TESTABLE | no stored dataset has signed order flow or quoted spreads |
| M9 verification of non-linear templates | NOT BUILT | `INFINITY_KNOWN_LIMITATIONS.md` |

## M15 (CP-027)

| Item | Status | Where |
| --- | --- | --- |
| `finding` condition in the Phase 08 spec: a verified equation as a causal signal with frozen coefficients; existing fingerprints unchanged | IMPLEMENTED AND VERIFIED | `research/infinity/signal.py`, `research/discovery/strategy.py` |
| M9 gate: `equation`, target `next_ret`, latest verdict `robust_under_stress`; every refusal recorded with reasons | IMPLEMENTED AND VERIFIED | `research/infinity/strategy_dna.py` (`gate`) |
| Pre-declared grid of at most 36 trials through the Phase 08 ladder (backtest, validation with BH, adversarial suite), stopping at `adversarial_survived`; negative knowledge and the trial ledger | IMPLEMENTED AND VERIFIED (10-seed calibration, synthetic) | `strategy_dna.invent`; `controls.py` `M15_SCENARIOS` |
| Strategy DNA record (kind `strategy_dna`, no migration) with lineage | IMPLEMENTED AND VERIFIED | `research/amqi_x/knowledge.py`, `strategy_dna._save` |
| Phase 13 package built for a survivor and returned for a human; not registered or evaluated | IMPLEMENTED AND VERIFIED (a synthetic package is `data_rejected`) | `strategy_dna.package` |
| `POST/GET /infinity/strategies`, `GET /infinity/strategies/{dna_id}`, `GET …/package`; workflow `infinity.strategy` | IMPLEMENTED AND VERIFIED | `backend/app/api/v1/infinity.py`; Phase 14 policy (373 entries) |
| Android: Invent panel on equation findings, Strategy DNA research tab | IMPLEMENTED AND VERIFIED on the JVM; not run on a device | `docs/android/INFINITY_ANDROID.md` |
| A strategy invented from real data | NOT PRODUCED | no real `next_ret` finding reached `robust_under_stress` (CP-027) |
| Derived or cross-asset features in a signal; automatic Phase 13 registration; any promotion, paper or live action | NOT BUILT (the last two by design) | `INFINITY_STRATEGY_DNA.md` |

## M16 (CP-028)

| Item | Status | Where |
| --- | --- | --- |
| Allowlist in code: `research/infinity/*.py` except protected modules, new `test_infinity_*` files only; security, permissions, settings, trading, MT5, migrations, CI, AGENTS.md, the sandbox, the M9 gates, the holdout and M16 itself refused by name; no delete or move | IMPLEMENTED AND VERIFIED | `research/infinity/improve.py` (`classify`, `plan`) |
| Static checks: Phase 07 `review()` plus an `ast` ban on process, network, dynamic-code, filesystem and cross-layer imports and calls | IMPLEMENTED AND VERIFIED | `improve.static_checks`, `improve.forbidden` |
| Proposal, evaluation and decision records (three kinds, no migration), refused proposals recorded with reasons | IMPLEMENTED AND VERIFIED | `research/amqi_x/knowledge.py`, `improve.propose/evaluate/decide` |
| Regression gate in the Phase 07 Docker sandbox: Infinity tests, ruff and a fixed-seed benchmark on base and patched commits; blocked without Docker | IMPLEMENTED; comparison logic VERIFIED with a scripted runner; **the real Docker run NOT RUN** (no daemon here) | `improve.run_gate`; workflow `infinity.improvement`; `infrastructure/docker/sandbox-research.Dockerfile` (not built) |
| Human decision: `engineering:approve`, admin with Idempotency-Key, refused for the proposer and without a passed gate; versioned forward and reverse patches; nothing applied | IMPLEMENTED AND VERIFIED (enforced-auth API tests) | `backend/app/api/v1/improvements.py`; Phase 14 policy (379 entries) |
| Android Improvements tab: diff, gates, approve and reject behind a reason and a confirmation; no apply button | IMPLEMENTED AND VERIFIED on the JVM; not run on a device | `docs/android/INFINITY_ANDROID.md` |
| Agent-drafted proposals (needs a configured provider) | NOT BUILT; agent principals are refused | `INFINITY_SELF_IMPROVEMENT.md` |
| A proposal that passed a real sandbox gate, or an applied patch | NOT PRODUCED | CP-028 |

## M27 (CP-041)

| Item | Status | Where |
| --- | --- | --- |
| Research focus: up to 3 targets (instrument, timeframe), options from the timeframes the sources serve, append-only history, audited `PUT` | IMPLEMENTED AND VERIFIED (unit and enforced-route tests; real run) | `research/quant/focus.py`, `store.py` (`quant_focus`), migration `0012_quant_focus` |
| Enforcement: autonomous scan and schedules need a focus; cycles, programmes, AMQI X and multi-market refused outside it while it is set | IMPLEMENTED AND VERIFIED (API test of every enforced route; real refusals captured) | `focus_guard.py`, `intelligence.py`, `infinity.py`, `amqi.py`, `quant.py`, `orchestrator.py` |
| Acquire a target (history and optional feed; never research) | IMPLEMENTED AND VERIFIED (real Dukascopy acquisitions through it) | `POST /quant/focus/{symbol}/acquire` |
| Kraken provider (keyless, trades, last 720 bars, error mapping) | IMPLEMENTED AND VERIFIED (captured bodies; real 718-bar EURUSD H1 window) | `research/quant/providers.py` |
| ECB reference and cross-source check | IMPLEMENTED AND VERIFIED (hand-built and real series) | `reference.py`, `crosscheck.py`, `POST /quant/crosscheck` |
| Android target picker, per-target sources, Acquire target, Cross-check | IMPLEMENTED AND VERIFIED on the JVM and Robolectric (real bodies); not run on a device | `QuantApi.kt`, `QuantLabScreen.kt`, `QuantLabViewModel.kt` |
| NZDUSD, Dukascopy history for USDCHF/AUDUSD/USDCAD, six index CFDs and the `index_cfd` session | NOT ADDED (probe throttled; nothing added unverified) | KNOWN_ISSUES CP-041 |

## M26 (CP-040)

| Item | Status | Where |
| --- | --- | --- |
| Quant Lab Physics section: the profile of one stored dataset version, one gauge per measurement (z against surrogates; no marker when undefined; grey and stated when unreliable) | IMPLEMENTED AND VERIFIED on the JVM and Robolectric (unedited M21 captures) | `MarketView.kt`, `QuantLabScreen.kt` (`PhysicsGauges`) |
| Live feed market view: the newest snapshot's last 500 closes (bars-only chart request); the regime band and physics gauges on request, drawn only for the dataset they were computed for | IMPLEMENTED AND VERIFIED on the JVM and Robolectric (captured feed and chart bodies) | `latestSnapshot`, `snapshotChartRequest`, `priceLine`, `LiveMarketView` |
| `quant/{section}` route, home "Market research" links, `infinity/programs` route | IMPLEMENTED AND VERIFIED on the JVM (`ResearchLinkRouteTest`); compiled in both debug APKs | `ThanosApp.kt`, `DashboardScreen.kt`, `InfinityNavigation.kt` |
| A continuously updating price stream | NOT BUILT (the view redraws when the feed is opened) | KNOWN_ISSUES CP-040 |
| These screens on a device | NOT RUN | CP-040 |

## M25 (CP-039)

| Item | Status | Where |
| --- | --- | --- |
| Programme rounds: research on the newest feed snapshot (M13 quota), pre-registration of the first *n* results with the research end and the holdout start, a wait for the later bars, a forward holdout registered through `HoldoutRegistry` with a budget of one read per candidate, then one verification per candidate (M9 or the M22 template verifier) | IMPLEMENTED AND VERIFIED (round-protocol tests with planted data: contaminated holdout refused, other active holdouts block research, quota refusal writes nothing, verifier refusal recorded; real BTCUSDT H1) | `research/infinity/program.py` (`infinity-program-1`) |
| Pause, resume and stop (stop is final); `max_rounds`; one step at a time per programme; every event an idempotent append-only record; the next round only after a person retires the holdout | IMPLEMENTED AND VERIFIED | `Programs.set_status`, `Programs.step` |
| Workflow `infinity.program` (task `infinity.program.step`, `research_compute`) started by a `quant.feed.snapshot` subscription; `infinity.program.round` events; cycles charged to the owner's M13 ledger | IMPLEMENTED AND VERIFIED (worker API test; real run) | `ai/workflows/adapters.py`, `infinity_runtime.py` |
| Routes: `POST`/`GET /infinity/programs`, `GET /{id}`, `pause`, `resume`, `stop`, `step`, all `research:read` or `research:write` (409 policy entries) | IMPLEMENTED AND VERIFIED (enforced-auth test: observer 403) | `backend/app/api/v1/infinity.py`, `route_policy.py` |
| Observatory lanes `data` (feed and dataset events) and `programs` (programme records and events) | IMPLEMENTED AND VERIFIED (real capture has both) | `backend/app/services/observatory.py` |
| Android: Programmes tab (rounds, pre-registered candidates, verdicts with reasons, step, pause, resume, stop behind a confirmation, a new-programme form); Live lanes Data and Programmes | IMPLEMENTED AND VERIFIED on the JVM (real bodies); not run on a device | `ProgramsTab.kt`, `ProgramModels.kt`, `ProgramMapping.kt`, `LiveScreen.kt` |
| Live price stream from feed snapshots, the regime band and physics gauges on the Live screen | NOT BUILT in M25. **Later:** M26 draws the newest snapshot's price line, regime band and physics gauges in Quant Lab's Live feed view | M26 (CP-040) |
| A programme on a phone, or over several rounds with a retired holdout | NOT RUN | CP-039 |

## M24 (CP-037)

| Item | Status | Where |
| --- | --- | --- |
| Quotes from the stored raw `.bi5` objects through the acquisition ledger and the content-addressed store (SHA-256 checked), with a field-for-field rebuild check of the bars | IMPLEMENTED AND VERIFIED (synthetic quotes; real EURUSD: 358,169 quotes, all 7,053 bars rebuilt) | `research/trading/replay.py`, `research/quant/acquisition.py` (`raw`) |
| Quote-by-quote replay of a Phase 08 rule: entry by `simulator.fill_quote` after a latency, stops at the crossing quote, targets as limits, time exits; a comparison with the bar backtester; deterministic result hash | IMPLEMENTED AND VERIFIED (hand-built quotes for every exit kind, gaps, slippage and latency; real EURUSD replay with an illustrative rule) | `replay.run`, `replay._compare` |
| Paged frames for a player; replay store | IMPLEMENTED AND VERIFIED | `replay.frames`, `ReplayStore`, `GET /quant/replays/{id}/frames` |
| Measured costs: quoted spread and latency drift from quotes; a bar dataset's spread column | IMPLEMENTED AND VERIFIED (synthetic; real EURUSD) | `replay.measured_costs`, `replay.bar_costs`, `POST /quant/costs` |
| Phase 08 `series` condition (flow imbalance, rolling permutation entropy, rolling DFA exponent), causal by truncation | IMPLEMENTED AND VERIFIED | `research/discovery/series.py`, `research/discovery/strategy.py` |
| Strategy DNA 15.1: measured costs (observed spread, 95% coverage) and a context filter from a template record `out_of_sample_supported` | IMPLEMENTED AND VERIFIED (synthetic invention with measured costs; each refusal) | `research/infinity/strategy_dna.py` |
| Android Quant Lab Replay player | IMPLEMENTED AND VERIFIED on the JVM (real bodies); not run on a device | `Replay.kt`, `QuantLabScreen.kt`, `QuantLabViewModel.kt` |
| Strategy DNA with measured costs or a context filter on real data | NOT RUN (no real record passes the M15 gate; the robust M9 findings are on datasets without a spread column) | CP-037 |
| Order book, queue position, partial fills, broker rejections, commission and swap in the replay | NOT BUILT (not in the stored data) | `QUANT_LAB.md` §15 |

## M23 (CP-036)

| Item | Status | Where |
| --- | --- | --- |
| Microstructure: signed flow, Kyle's λ with HAC errors, Amihud, Roll and Corwin–Schultz against the measured spread, VPIN with taker flow or a labelled bulk-volume estimate | IMPLEMENTED AND VERIFIED (known answers: λ 0.00202 against 0.002, Roll and Corwin–Schultz against a planted 0.001 spread, VPIN 1.0 and 0.0; real BTC and ETH H1). The check against a real measured spread (EURUSD ticks) ran in CP-037: Corwin–Schultz median ratio 0.98, Roll 1.35, both negatively correlated with the measured spread over four windows | `research/quant/microstructure.py`, `POST /quant/microstructure` |
| PELT (mean, mean-variance) and BOCPD (absorbing bin, posterior-median run length, confirmed changes with their detection bar) | IMPLEMENTED AND VERIFIED (PELT equals exhaustive optimal partitioning on 9 cases; BOCPD causal by prefix; timeline false changes 1 in 90,000 bars over ten seeds) | `research/intelligence/regimes.py` 9.3 |
| Regime timeline with causal and retrospective lanes, cut at the active holdout | IMPLEMENTED AND VERIFIED (planted-regime test; real BTC and ETH H1 research rows; real API capture) | `POST /intelligence/regimes/timeline` |
| `game_theory.kyle_lambda` on taker flow; `statistics.drift_regimes` and the `structural_break` question kind; their holdout tests | IMPLEMENTED AND VERIFIED (20-seed calibration: power 20/20 each; false positives 1/20, 0/20, 0/20); real data: Kyle `out_of_sample_supported` on BTC and ETH, drift rejected | `research/infinity/templates.py` (`infinity-templates-3`), `template_verify.py` |
| Android: Quant Lab Liquidity and Regimes sections with a VPIN chart and a regime band | IMPLEMENTED AND VERIFIED on the JVM (real bodies); not run on a device | `Microstructure.kt`, `QuantLabScreen.kt`, `QuantLabViewModel.kt` |
| Glosten–Milgrom on a real tick dataset with a forward holdout | NOT RUN | `INFINITY_NEXT_ACTIONS.md` item 16 |

## M22 (CP-035)

| Item | Status | Where |
| --- | --- | --- |
| GP-2: Pareto front, PySR-score selection, Levenberg–Marquardt constant refinement with a minimum gain, `exp`/`square`/`abs` with dimension rules | IMPLEMENTED AND VERIFIED (tests: a planted square law, the front, the score, a refined exponent, a non-identifiable constant refused; real BTC H1 research rows) | `research/infinity/mathlab.py` (`infinity-gp-2`) |
| Template verifier: integrity, reproduction, placebo and a forward-holdout stage; verdicts `out_of_sample_supported`, `rejected`, `inconclusive`; never `robust_under_stress` | IMPLEMENTED AND VERIFIED (tests: persistent and flipped fGn, no holdout, a substituted dataset, an earlier holdout, refusals; worker API test; real BTC and ETH H1) | `research/infinity/template_verify.py` |
| API: `model_test` accepted by the existing verification routes; no new route (393 policy entries) | IMPLEMENTED AND VERIFIED (API test through the worker; real API capture) | `backend/app/api/v1/infinity.py`, `infinity_runtime.py` |
| Android: template verdicts and stages, a Template test section, the Pareto front with a chart, Verify for verifiable template records | IMPLEMENTED AND VERIFIED on the JVM (real bodies); not run on a device | `InfinityApi.kt`, `FindingSections.kt`, `InfinityMapping.kt`, `EvidenceScreen.kt` |
| Stress suite and cost model for template records (`robust_under_stress`) | NOT BUILT (by design: the verifier never assigns it) | `INFINITY_TEMPLATES.md` |

## M21 (CP-034)

| Item | Status | Where |
| --- | --- | --- |
| Surrogates (shuffle, phase, IAAFT), DFA and MF-DFA, Lyapunov, correlation dimension with saturation, permutation and sample entropy, BDS, time reversal | IMPLEMENTED AND VERIFIED (known systems: logistic λ₁ = ln 2, Hénon D2 = 1.25, noise and fGn exponents; IAAFT null size on 40 AR(1) series) | `research/infinity/physics.py` |
| Four physics templates with IAAFT placebos and a flat-bar refusal | IMPLEMENTED AND VERIFIED (ten-seed calibration: power 0.8–1.0, 0 false positives on AR(1) and a random walk; real BTC and ETH H1) | `research/infinity/templates.py`, `controls.py` |
| Descriptive profile on research rows only | IMPLEMENTED AND VERIFIED (tests; real API capture) | `POST /infinity/physics/profile` (393 policy entries) |
| Forward-holdout verification of physics `model_test` records | IMPLEMENTED AND VERIFIED in M22 (CP-035): the four records are `out_of_sample_supported` | `INFINITY_TEMPLATES.md` |
| Android profile DTOs and API method | IMPLEMENTED AND VERIFIED on the JVM (real bodies); the screen came in M26 (Quant Lab Physics section, CP-040) | `InfinityApi.kt` |

## M20 (CP-033)

| Item | Status | Where |
| --- | --- | --- |
| Extension feeds: `extends` a stored version exactly, `until` records history once and stops; exact-prefix check on every snapshot; Dukascopy candles usable with `until` | IMPLEMENTED AND VERIFIED (tests; real BTC and ETH H1 to 2026-12-01; real API capture) | `research/quant/feeds.py`, Alembic `0011_feed_extends`, SQLite column upgrade in `store.py` |
| Signed order flow: Binance taker-buy volume in `Bars.buy_volume`, quality rules, `order_flow_research` eligibility | IMPLEMENTED AND VERIFIED (tests; 16,776 real bars each for BTC and ETH, all observed) | `research/discovery/bars.py`, `research/quant/providers.py`, `quality.py` |
| Catalogue and resolver over every source, version and feed | IMPLEMENTED AND VERIFIED (tests; real API bodies) | `research/quant/engine.py`, `GET /quant/catalogue`, `GET /quant/resolve` |
| Holdout retirement; verifier guard against reading an earlier active holdout; version substitution on carried columns | IMPLEMENTED AND VERIFIED (tests; real run) | `research/infinity/holdout.py`, `verification.py`, `POST /infinity/holdouts/{id}/retire` (392 policy entries) |
| Forward holdout: CP-021 holdouts retired with a reason; 16 pre-declared candidates verified on 2025-01-01 to 2026-11-30 | DONE (real data; see CHECKPOINTS CP-033) | evidence `m20_evidence.json` (scratchpad; summarised in CP-033) |
| Android: Extends and Until, base detail, Data catalogue and resolve | IMPLEMENTED AND VERIFIED on the JVM (real bodies); not run on a device | `QuantApi.kt`, `QuantLabScreen.kt`, `QuantLabViewModel.kt` |

## M19 (CP-032)

| Item | Status | Where |
| --- | --- | --- |
| `dukascopy_ticks`: hourly tick files to M1 bid bars with a measured spread per bar and quote-count volume; impossible records dropped and counted | IMPLEMENTED AND VERIFIED (tests; real EURUSD files on 2026-12-11) | `research/market_data/dukascopy.py`, `research/quant/providers.py` |
| Feeds: closed bars on a Phase 10 schedule, leases, cursor checkpoints, resume after failure, gap ledger, snapshots with provenance, pause, resume and stop | IMPLEMENTED AND VERIFIED (tests on SQLite and PostgreSQL 16; real Binance and Dukascopy run) | `research/quant/feeds.py`, Alembic `0010_quant_feeds` |
| `/quant/feeds` API, 7 routes, `data:acquire` for changes | IMPLEMENTED AND VERIFIED (enforced-auth API test) | `backend/app/api/v1/quant.py`; policy 389 entries |
| Android Quant Lab Live section | IMPLEMENTED AND VERIFIED on the JVM (real response bodies); not run on a device | `QuantLabScreen.kt`, `QuantApi.kt` |
| A feed on a phone, or for days | NOT RUN | `QUANT_LAB.md` §12 |

## M18 (CP-030)

| Item | Status | Where |
| --- | --- | --- |
| The backend in one process: API on loopback, worker and self-healing as threads, SQLite stores, no Redis, production settings, generated AES keys, provider keys from an allowlist only | IMPLEMENTED AND VERIFIED (real start, login and stop on loopback in tests) | `backend/app/embedded.py` |
| pydantic-core for Android arm64 from its pinned source release | IMPLEMENTED AND VERIFIED (built here twice) | `scripts/android/build_pydantic_core_wheel.sh` |
| The `embedded` APK with Python 3.13, the pinned packages and THANOS's own packages | BUILT (58.9 MB debug APK) | `android/embedded`, `android/app` (flavor `embedded`) |
| Setup screen, controller and Keystore-sealed provider keys | IMPLEMENTED AND VERIFIED on the JVM and Robolectric | `android/feature/embedded` |
| The APK on a phone | NOT RUN (no phone, no arm64 emulator here) | `INFINITY_PHONE.md` |

## M17 (CP-029)

| Item | Status | Where |
| --- | --- | --- |
| Observatory service: workflow events, transitions and knowledge records as one ordered feed in five lanes, per-source cursors, a 2 s settle window, redacted details, record payloads never sent | IMPLEMENTED AND VERIFIED (SQLite and PostgreSQL 16) | `backend/app/services/observatory.py` |
| `GET /observatory/snapshot`, `/feed`, `/stream` (SSE, bounded duration, `Last-Event-ID` resume, stream limits); `research:read`, workflow items only with `workflow:read` | IMPLEMENTED AND VERIFIED (enforced-auth API tests) | `backend/app/api/v1/observatory.py`; Phase 14 policy (382 entries) |
| Android Live section: honest connection state, workers, active runs, knowledge activity, lane filters, pause, reconnect with backoff | IMPLEMENTED AND VERIFIED on the JVM and Robolectric; not run on a device | `feature/infinity/LiveScreen.kt`, `ObservatoryController`; `docs/android/INFINITY_ANDROID.md` |
| The stream against a real worker under load, many clients, several API replicas | NOT RUN | `INFINITY_OBSERVATORY.md` |


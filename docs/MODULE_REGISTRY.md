# Module registry

Permanent registry for THANOS AI. Status values are only:

`PLANNED`, `DESIGNED`, `SCAFFOLDED`, `IMPLEMENTED`, `TESTED`, `VERIFIED`, `BLOCKED`.

`VERIFIED` is reserved for a module whose behavior was executed and recorded with a `Validation:` line in that module's section. No module is `VERIFIED` in Phase 01. Contract tests for the AI interfaces do not make Module 02 verified: provider adapters are not built.

Phase means the development phase that is expected to implement the module body. Phase 01 only scaffolds or designs.

## MODULE 01 — Android Application

CP-024 (Infinity M12) added the Idea Lab (My ideas, AI suggestions, Hypothesis Studio, Agent council, Debate room, Research proposals, Idea history) and Provider Intelligence to `:feature:infinity`, with `IdeaLabApi`, `IdeaLabController` and `IdeaLabRemoteRepository`. They passed JVM and Robolectric tests and `:app:assembleDebug`; nothing ran on a device. CP-023 (Infinity M11) added `:feature:infinity`, the THANOS Infinity command center over the real API (`docs/android/INFINITY_ANDROID.md`). It passed JVM and Robolectric UI tests and a local `:app:assembleDebug`, and has not been run on a device. Phase 02 added `:feature:command`, bottom navigation, and pending screens. Agent and Memory screens are wired. (Phase 02 note, superseded: assemble had failed on `5bf797c`; it has been green in CI on every merge since, and CP-043 adds `scripts/verify_apk.py` to the Remote and Embedded assembles.) Later milestones added prices, live feeds, the Embedded flavour (M18) and the signed release build (M28); see `docs/DEVELOPMENT_STATUS.md`. Nothing has run on a real phone.


Status: SCAFFOLDED

Purpose: Native client for the dashboard, conversation, research, files, workflows, memory, plugins, trading research, monitoring, notifications, settings, authentication, and session sync.

Depends on: Module 02 for model selection, the backend HTTP API, Module 13 for credential storage rules.

Phase: 02 deepens the foundation created in Phase 01. Later phases attach feature screens.

Phase 01 scope that exists: Gradle modules (`app`, `domain`, `data`, `core:network`, `core:design`, `feature:dashboard`), Compose Material 3 theme, Navigation host with one dashboard route, Hilt module, Retrofit client factory that refuses non-local HTTP and credentialed URLs, and an unprobed status repository. The dashboard does not claim the backend is healthy.

Not built: streaming chat, auth, Room, WorkManager, voice, file pickers, instrumented UI tests.

## MODULE 02 — AI Core

Status: IMPLEMENTED

Purpose: Provider-independent completion and streaming contracts, model registry, strategy router, OpenAI-compatible adapter, and chat APIs that return an error when no provider is configured.

Depends on: Module 13 for secret storage, Module 14 for usage and cost telemetry.

Phase: 03

Phase 03 code: `OpenAICompatibleProvider`, `StrategyRouter`, `complete_with_fallback`, `POST /api/v1/ai/chat`, `POST /api/v1/ai/chat/stream`, `GET /api/v1/ai/models`, `GET /api/v1/ai/providers`.

Live provider calls are not marked verified. `live_tested` is false. Prices stay unknown unless `price_source` is set. Adaptive scoring is not implemented.

Infinity M12 (CP-024) extends this module without a second provider layer. It adds:
- native Anthropic and Gemini adapters over `httpx`, with no SDK;
- `Retry-After`, billing mapping and model listing for the OpenAI-compatible adapter;
- registry metadata marked verified, declared or unknown, and prices only with a source and a date;
- controlled discovery and explained routing (`ai/routing/explain.py`);
- a governed executor (`ai/routing/executor.py`) with retries, backoff with jitter, cooldown, circuit breaker, timeout, cancellation, idempotency and budget; a pinned model never switches silently;
- six multi-provider modes (`ai/routing/multi.py`);
- a versioned benchmark (`ai/benchmarks/`) that never ranks from one run;
- 8 routes under `/api/v1/ai/intelligence`.

Every provider test is mocked. No provider was live-tested, because the build environment holds no credential. See `docs/INFINITY_PROVIDER_INTELLIGENCE.md`.

CP-038 adds:
- the owner's model choice per provider (`backend/app/services/model_selection.py`, `GET`/`PUT /api/v1/ai/models/selection`), which replaces `THANOS_*_MODELS`;
- discovery with only a key;
- every provider wait hint: `Retry-After` as seconds or a date, `retry-after-ms`, `x-ratelimit-reset-*`, `anthropic-ratelimit-*-reset`, and Gemini's `RetryInfo`;
- `insufficient_quota` treated as billing;
- no call to a provider before its wait ends; chat answers 429 with `Retry-After`.

These are tested with mocked providers only.

Phase 01 code remains: `AIProvider`, `ModelRegistry`, `AIRequest`, `AIResponse`, `InMemoryModelRegistry`, `CapabilityModelRouter`.


## MODULE 03 — Multi-Agent Intelligence

Status: TESTED

Purpose: Supervisor, planner, research, coding, review, testing, security, data-analysis, and trading-research agents, with delegation, shared context, debate, consensus, verification, human approval, and execution history.

Depends on: Module 02, Module 04, Module 07, Module 13.

Phase: 04

Phase 04 code: `ai/agents/` and `GET/POST /api/v1/agents`. Definitions are not processes. The planner is deterministic. Model steps use the Phase 03 gateway and fail with `provider_not_configured` when no model is configured. `consensus` is never `agreed`. LangGraph is not imported. MT5 orders stay denied. File deletion stays unimplemented after approval.

Backend tests: `backend/tests/test_phase04.py` inside the Phase 04 pytest run. Android Agent Center compiled in the debug APK on `f9e5ad0` (Actions run 48117730565). That is not a device test. This module is not `VERIFIED`.

## MODULE 04 — Memory and Knowledge Engine

Status: TESTED

Purpose: Short-term, long-term, episodic, semantic, and procedural memory, vector search, RAG, knowledge graph, provenance, versioning, export, and deletion.

Depends on: PostgreSQL, the planned Qdrant collection, object storage, Module 13 for deletion rights.

Phase: 05

Phase 05 store is SQL via `THANOS_MEMORY_URL`. Tests used SQLite. Alembic `0002_memory` was not applied to Postgres. Qdrant and Graphiti are not installed. Embeddings are not generated. Keyword search and caller-supplied cosine search are tested. `owner_id` is not authentication. Backend tests are in `backend/tests/test_phase05.py`. The Memory screen is in the same debug APK as the agents screen (`f9e5ad0`, run 48117730565) and was not run on a device. The module is not `VERIFIED`.

## MODULE 05 — Web Intelligence

Status: TESTED

Purpose: Search, crawl, extraction, Playwright browser automation, citations, and research reports.

Depends on: Module 03, Module 07, Module 13 (SSRF and browser isolation).

Phase: 06

HTTP read, robots checks, SSRF refusal, and a Brave adapter tested with a mock are in `ai/web/`. CP-038 adds keyless search: DuckDuckGo Lite, Wikipedia and OpenAlex, behind a fallback router with per-provider cooldowns.
- They are tested with mocked transports.
- Live outcomes from the cloud container varied, and are recorded in `docs/WEB_INTELLIGENCE.md`.
- The phone turns all three on.
- With no Brave key and no keyless provider, search returns no hits. Playwright, Browser Use, and Crawl4AI are not installed. Click, type, and submit are not executed. Backend tests are in `backend/tests/test_phase06.py`. The module is not `VERIFIED`. No live search call is recorded.

## MODULE 06 — Autonomous Software Engineering

Status: TESTED

Purpose: Repository inspection, code edits, review, tests, git operations, checkpoints, and rollback.

Depends on: Module 03, Module 07, Module 13, Module 15.

Phase: 07

`ai/engineering/` holds the project registry, repository intelligence, a Python `ast` index, the deterministic planner, workflows A–J, 20 agent roles, validated patches, a Docker sandbox, test evidence, failure parsing, static review, dependency inventory and OSV lookup, and safe git. Runs work in private clones; the source changes only after an approved `apply_to_source`, which never commits or pushes. Backend tests: `backend/tests/test_phase07.py`, including one that runs real Docker when available. No live model provider was called; model steps were exercised with a scripted caller. Other languages are not indexed. tree-sitter and OpenHands are not installed. Approvals are not authenticated. The module is not `VERIFIED`. See `docs/SOFTWARE_ENGINEERING_ENGINE.md` and `docs/CODING_SANDBOX.md`.

## MODULE 07 — Tools and Plugins

Status: DESIGNED

Purpose: Tool and plugin registries, schemas, permissions, MCP, sandboxed execution, and health checks.

Depends on: Module 13.

Phase: 08

No general tool executor is implemented. Phase 07 listed `repo.read`, `code.patch`, `code.exec`, and `git.apply_source` in the Phase 04 registry with `implemented=False`; they run only inside the engineering engine (Module 06), not from a Phase 04 run. The Docker sandbox in `ai/engineering/sandbox.py` is the only execution path.

## MODULE 08 — Multimodal Intelligence

Status: DESIGNED

Purpose: Images, OCR, office documents, audio, speech, video, and multimodal routing.

Depends on: Module 02, object storage.

Phase: 09

No media parser is implemented.

## MODULE 09 — Workflow and Automation Engine

Status: IMPLEMENTED

Purpose: Workflows, schedules, workers, an event bus, retries, timeouts, and human approval gates.

Depends on: PostgreSQL (authoritative), Redis Streams (optional queue), Modules 03–06 and 10 through task adapters, Module 13 for authentication.

Phase: 10

Phase 10 implements it in `ai/workflows/` (see `docs/WORKFLOW_ENGINE.md`):

- versioned, hashed definitions with eight step types and DAG validation;
- a task registry whose adapters call the existing engines, with forbidden permissions refused;
- a transactional outbox, Redis Streams with a consumer group, and a database fallback;
- `python -m app.workers.main` workers with lease, heartbeat, retry, dead letter and reconcile;
- persisted state transitions, and uncertain outcomes that wait for an operator;
- cron, interval and once schedules (DST-aware, no duplicates);
- a typed event bus with loop prevention;
- approvals bound to an action hash;
- 29 routes under `/api/v1`;
- Alembic `0005_workflows` (17 tables);
- the Android Workflows screen.

Validation: `cd backend && pytest -q` with `THANOS_TEST_POSTGRES_URL` set → `276 passed, 1 skipped` (the skip is the Phase 07 Docker test). The Phase 10 tests cover a real Redis server and real PostgreSQL 16 (`0005_workflows` upgrade/downgrade and concurrent claims). Status stays IMPLEMENTED, not VERIFIED:

- No authentication. Approvals accept an unauthenticated name, from trusted networks only.
- Compose was not run, because no Docker daemon was available.
- No device test was run.
- A task's Python thread cannot be killed on timeout.

## MODULE 10 — Quantitative Research Lab

Status: IMPLEMENTED

Purpose: Market data interfaces, indicators, backtesting, walk-forward, Monte Carlo, and research reports. Every result must name its source, timeframe, assumptions, and limitations.

Depends on: Module 09 (workflows run acquisitions and experiments), Module 11, Module 12 research boundary, stored market data that this phase does not vendor.

Phase: 11

Phase 03 adds a historical Dukascopy `.bi5` reader for an allowlisted set of symbols (`research/market_data/dukascopy.py`, `GET /api/v1/market/candles`). One archive read on 2026-12-08 returned 1440 minute bars for XAUUSD on 2024-01-03. The host also returned HTTP 429 on an earlier attempt, so this is not a guaranteed feed. No bars are committed. No MT5 bridge, no orders, no backtest engine.

Phase 08 adds `research/discovery/` (see `docs/DISCOVERY_ENGINE.md`):
- versioned datasets with a quality gate;
- a candle-by-candle backtester with a visual payload checked against its trade records;
- walk-forward, Monte Carlo and adversarial testing;
- strategy generators, strategy DNA, negative knowledge, portfolio research;
- the sixteen-step discovery loop under `/api/v1/discovery`.

Tested on planted and random-walk synthetic series (`backend/tests/test_phase08.py`). Not VERIFIED: no real-market run was recorded because the Dukascopy archive returned HTTP 429 during Phase 08, and the Postgres migration was not applied. Still no MT5 bridge and no orders.

Phase 09 adds `research/intelligence/` (see `docs/CHART_INTELLIGENCE.md`):
- point-in-time chart events with a truncated re-detection check;
- regimes (rules, HMM, CUSUM) and closed-bar multi-timeframe context;
- pattern discovery and a nine-level evidence ladder;
- market behaviour profiles and cross-market studies;
- hypotheses with negative knowledge;
- adversarial tests, lineage, rankings and hashed reports;
- an advisory interface that refuses live execution;
- a research orchestrator with jobs, schedules, checkpoints, recovery and limits, under `/api/v1/intelligence`.

Tested in `backend/tests/test_phase09.py`. One real-data run is recorded: BTCUSDT and ETHUSDT H1 from Binance's public kline archive, 2024-12-01 to 2025-12-01. Status stays IMPLEMENTED, not VERIFIED, because:
- no FX or XAUUSD run exists (Dukascopy HTTP 429);
- the run used a single source;
- `0004_intelligence` has not been applied to Postgres.

Phase 11 adds the research lab layer (`research/quant/`, `/api/v1/quant`, `docs/QUANT_LAB.md`):
- an instrument registry with versioned metadata;
- provider declarations whose state comes from recorded events;
- chunked, resumable, idempotent acquisition through Phase 10 workflows, with content-addressed raw storage;
- seven-dimension quality with research eligibility gates;
- immutable provenance;
- nine experiment kinds with config hashes, repeat detection, multiple-testing correction, evidence labels and reproducibility;
- multi-market analytics, comparisons and full reports;
- Alembic `0006_quant` (12 tables);
- Android Quant Lab sections A–E.

Real acquisitions were run on 2026-12-09: Binance BTCUSDT/ETHUSDT H1 and Dukascopy EURUSD M1.

THANOS Infinity M19 (CP-032) adds live market data to this module (`docs/QUANT_LAB.md` §12):
- the `dukascopy_ticks` provider: M1 bid bars built from Dukascopy's hourly tick files, with a measured spread per bar;
- feeds (`research/quant/feeds.py`) that record closed bars from Binance or Dukascopy ticks on a Phase 10 schedule, with leases, cursor checkpoints, a gap ledger, and snapshots as dataset versions;
- seven `/api/v1/quant/feeds` routes and Alembic `0010_quant_feeds` (4 tables);
- the Android Quant Lab Live section.

Real feeds ran on 2026-12-11.

THANOS Infinity M20 (CP-033) adds to this module (`docs/QUANT_LAB.md` §13):
- extension feeds (`extends`, `until`) with an exact-prefix check on every snapshot, and Dukascopy candles for bounded extensions;
- Binance taker-buy volume as optional signed flow, with quality rules and `order_flow_research` eligibility;
- a read-only catalogue and resolver (`research/quant/engine.py`, `GET /quant/catalogue`, `GET /quant/resolve`);
- Alembic `0011_feed_extends` and an additive SQLite column upgrade.

THANOS Infinity M27 (CP-041) adds to this module (`docs/QUANT_LAB.md` §16):
- a research focus (`research/quant/focus.py`, table `quant_focus`, Alembic `0012_quant_focus`): up to three targets (instrument, timeframe) chosen in the app; the autonomous scan needs it, and with it set, work outside it is refused (`backend/app/services/focus_guard.py`);
- `KrakenProvider` (keyless, trades, last 720 bars) for EURUSD, GBPUSD, USDCHF, AUDUSD and USDCAD;
- ECB reference rates as a check (`research/quant/reference.py`) and a cross-source check (`research/quant/crosscheck.py`, `POST /quant/crosscheck`) that never blends sources;
- five routes: `/quant/focus/options`, `/quant/focus` (GET, PUT), `/quant/focus/{symbol}/acquire`, `/quant/crosscheck`.

Status stays IMPLEMENTED, not VERIFIED:
- authentication exists since Phase 14, but no deployment has been tested;
- bid/ask comes only from Dukascopy tick files (FX and metals); crypto has no spread, and no dataset supports tick execution research;
- the MT5 export import was tested only on fixture files;
- no device test was run, and no feed has run on a phone;
- `0006_quant` and `0010_quant_feeds` ran on a local PostgreSQL 16, not on a deployment.


## MODULE 11 — AMQI X

Status: IMPLEMENTED

Purpose: an offline market scientist. It includes:

- a deterministic research director;
- motif, grammar and genome engines, and anomaly classification;
- a hypothesis lab with a recorded lifecycle;
- a causal ladder, cross-market and MTF studies;
- multi-objective strategy discovery (candidates only);
- adversarial tests, a historical time machine and a synthetic universe;
- an immutable knowledge library with provenance;
- purged CV, embargoed walk-forward and an untouched-holdout gate on grades;
- every study run (failed ones included) in the Phase 08 experiment registry, with reproduction.

Research needs no model provider; a model may only narrate. See `docs/AMQI_X.md` and `research/amqi_x/BOUNDARIES.md`.

Depends on: Module 10 (datasets and acquisition), Module 09 (programs run as workflows), Module 02 (narration only). There is no sentiment, calendar or news source.

Phase: 12

Phase 08 implements the chart detectors as written, tested rules in `research/discovery/chart.py`: sweeps, BOS/CHoCH, divergence, order blocks, FVG, volume profile, Wyckoff spring and upthrust, and multi-timeframe alignment. Each reports measured evidence. No sentiment series, calendar, broker dataset or signal score exists. Historical sentiment and prices must not be fabricated. Phase 09 adds the liquidity, zone, structure and multi-timeframe intelligence those detectors feed (`research/intelligence/`). There is still no sentiment, calendar or signal score.

Phase 12 builds the research core on those engines (`research/amqi_x/`, `/api/v1/amqi`, Alembic `0007_amqi`, and the Android Quant Lab section F). It was run on real Binance BTCUSDT/ETHUSDT H1 and Dukascopy EURUSD M1 bars (CHECKPOINTS CP-016). Status is IMPLEMENTED, not VERIFIED:

- no authentication;
- no sentiment, news or calendar data;
- direction-free (magnitude) findings are not adversarially challenged;
- the prompt was truncated at 15.1, so its later sections were not built;
- no device test was run.

THANOS Infinity extends this module (`research/infinity/`, `/api/v1/infinity`, workflow `infinity.cycle`; see `docs/INFINITY_ARCHITECTURE.md`). It adds:

- hypotheses with 18 required fields and evidence levels 0–2;
- information-theoretic discovery (MI and transfer entropy with shift nulls and FDR);
- a mathematical lab (dimension-checked sparse regression and GP, a pipeline-level null, and fixed-structure replication);
- novelty assessment;
- a knowledge graph with epistemic statuses and contradiction records;
- meta-research with protected validation parameters.

It writes to the same knowledge store, and no migration was added. Real-data cycles on BTCUSDT and ETHUSDT H1, replicated on EURUSD M1, are recorded in CHECKPOINTS CP-020.

Infinity M9 (CHECKPOINTS CP-021) adds a verification suite for those candidates: sign and bid–ask bounce tests, a sensitivity grid, purged and embargoed CV with a leakage audit, a hash-bound holdout registry, an adversarial calibration battery, block-bootstrap reliability, and an evidence package per finding (workflows `infinity.verify` and `infinity.calibrate`). It was run on real BTCUSDT and ETHUSDT H1 data with an untouched second-half-2024 holdout. Infinity M10 (CP-022) adds cross-asset, regime and anomaly question kinds (`research/infinity/features.py`), verified by the same stages plus the gates `cross_asset_beyond_own` and `regime_specific`. Infinity M20 (CP-033) adds holdout retirement with a recorded reason (`POST /infinity/holdouts/{id}/retire`), a guard that never reads an earlier active holdout through a later one, and a real forward holdout: the CP-021 holdouts were retired, BTCUSDT and ETHUSDT H1 were extended to 2026-11-30, and every CP-021 candidate was verified once on 2025-01-01 to 2026-11-30. The module remains IMPLEMENTED, not VERIFIED:

- the directive was truncated in section 12, so evidence levels stop at 2;
- calibration uses 10 seeds per scenario, so its error rates have wide intervals;
- the Android client (M11, M12) has not run on a device;
- no provider was live-tested;
- THANOS on the phone alone (M18, CP-030; `backend/app/embedded.py`, `android/embedded`, `android/feature/embedded`, `docs/INFINITY_PHONE.md`): the backend in the APK's own process, production settings, SQLite, loopback only; built and tested here, not run on a phone; CP-044 (Pillar 1) adds resume after Android kills the process, a sticky service with Stop, encrypted export and import, and measured resources, tested on the JVM and in the backend suite, not run on a phone;
- the live observatory (M17, CP-029; `backend/app/services/observatory.py`, `docs/INFINITY_OBSERVATORY.md`) is read-only: it shows recorded workflow events, transitions and knowledge records (never record payloads) as a feed and an SSE stream; it has not run on a device or under load;
- code self-improvement (M16, CP-028; `research/infinity/improve.py`, `docs/INFINITY_SELF_IMPROVEMENT.md`) produces proposals only: an allowlist and refusals in code, static checks, a Docker sandbox regression gate that has not run here (no daemon), and approval by someone other than the proposer; the system never applies a patch; strategy invention (M15, CP-027; `research/infinity/strategy_dna.py`, `docs/INFINITY_STRATEGY_DNA.md`) is gated on an M9 `robust_under_stress` `next_ret` finding, stops at Phase 08 `adversarial_survived`, and has produced nothing from real data, because no real directional finding passed M9; the compute universe (M13, CP-025) isolates and parallelises discovery experiments only, with process limits and no kernel sandbox or GPU;
- the cross-disciplinary templates (M14, CP-026; `research/infinity/templates.py`, `docs/INFINITY_TEMPLATES.md`) are nine pre-specified model tests. Two cannot run on stored data, and only the two linear-equation templates reach M9.
- market physics (M21, CP-034; `research/infinity/physics.py`) adds four more templates (multifractality, nonlinear dependence, entropy deficit, low-dimensional chaos) and the descriptive `POST /infinity/physics/profile`.
  - Each is tested against surrogate data and calibrated over ten seeds.
  - On real BTC and ETH H1 they confirmed known stylised facts and rejected chaos.
  - Their four statistically interesting records were verified on the forward holdout in M22 (CP-035): all `out_of_sample_supported`.
- symbolic regression and law validation (M22, CP-035): GP-2 in `research/infinity/mathlab.py` (Pareto front, PySR-score selection, constant refinement, `exp`/`square`/`abs`) and the template verifier `research/infinity/template_verify.py`.
  - The verifier tests `model_test` records with integrity, reproduction, placebo and a forward-holdout stage, through the existing verification routes.
  - Its best verdict is `out_of_sample_supported`; it never assigns `robust_under_stress`, so template records cannot reach M15.
- liquidity, order flow and regimes (M23, CP-036): `research/quant/microstructure.py` (signed flow, Kyle λ, Amihud, Roll and Corwin–Schultz, VPIN), PELT, BOCPD and the regime timeline in `research/intelligence/regimes.py`, the Kyle and drift-regime templates and the `structural_break` question kind.
  - `POST /quant/microstructure` and `POST /intelligence/regimes/timeline` are descriptive, authenticated compute routes. They read only the research rows before a dataset's first active holdout (`backend/app/services/holdout_view.py`).
  - Kyle's λ held on the BTC and ETH forward holdouts; it is contemporaneous impact, not a forecast.
- tick replay, measured costs and strategy conditions (M24, CP-037): `research/trading/replay.py` replays a Phase 08 rule quote by quote on the stored raw Dukascopy files after a field-for-field rebuild check (paper only, `simulator.fill_quote`), compares it with the bar backtester, pages frames for a player and measures the spread and latency drift; `research/discovery/series.py` adds the Phase 08 `series` condition.
  - Strategy DNA 15.1 takes measured costs (observed spread, Dukascopy tick datasets only) and a context filter from an `out_of_sample_supported` template record; the M9 gate is unchanged.
  - Five authenticated routes under `/quant/replays` and `/quant/costs`, cut at the first active holdout; the Android Quant Lab Replay player.
- autonomous research programmes (M25, CP-039): `research/infinity/program.py` binds a programme to one live feed. Each round researches a new snapshot within the M13 quota, pre-registers its candidates, registers a forward holdout over the later bars through `HoldoutRegistry` and verifies each candidate once.
  - Workflow `infinity.program`, started by a `quant.feed.snapshot` subscription; seven routes under `/infinity/programs` (`research:read`/`research:write`); observatory lanes `data` and `programs`; the Android Programmes tab.
  - Real BTCUSDT H1 run: 3 candidates verified on 2,119 later bars (one bar-range equation `robust_under_stress`, two rejected). Never promotes and never orders; the next round waits for a person to retire the holdout.

Infinity M12 (CP-024) adds the Idea & Hypothesis Lab and a governed council (`research/infinity/ideas.py`, `ideabuilder.py`, `agents.py`; `docs/INFINITY_IDEA_LAB.md`):
- human, AI-suggested and imported ideas with versions and decisions;
- interpretation that asks clarification questions instead of guessing;
- 10 candidate categories and formal hypotheses that keep the user's wording;
- research proposals that run only after human approval, as one `infinity.cycle` that M9 still verifies;
- 22 role contracts checked by the Phase 14 agent registry before every operation, with debate records;
- workflows `infinity.idea_review` and `infinity.provider_benchmark`, and 17 routes.

No migration: 11 new record kinds in the knowledge store.

## MODULE 12 — Trading and MT5

Status: IMPLEMENTED

Purpose: paper trading only. Strategy packages with a validation ladder; a read-only MT5 bridge; paper trading on simulated fills; risk controls, portfolio exposure, a kill switch and an append-only journal. A live execution adapter stays out of the build until authorization, risk limits and independent validation exist.

Depends on: Module 10 (datasets, backtests), Module 11 (rigor helpers), Module 09 (paper accounts run as workflows), Module 13.

Phase: 13

Phase 01 hard-disables `THANOS_LIVE_TRADING_ENABLED`. The process refuses to start if it is true. There is no order path. Phase 09's `research_context` is advisory only: `consume(..., mode="live")` raises `LivePromotionRefused`, and `production_eligible` needs a named human approval plus non-synthetic data. That approval permits only an integration review.

Phase 13 builds, as described in `docs/TRADING.md`:

- `research/trading/`;
- the read-only MQL5 EA `research/trading/mql5/ThanosBridge.mq5` (no order calls) with `docs/MT5_BRIDGE_PROTOCOL.md`;
- `/api/v1/trading` (46 routes);
- Alembic `0008_trading`;
- the workflow task `trading.paper.run` with the new `paper_trading` permission;
- the Android Trading Center (sections A–S).

The eligibility ladder ends at `human_review_required`, and no state permits live orders. Real Binance H1 data: four pre-declared rules were all rejected at purged CV (CHECKPOINTS CP-018).

Status is IMPLEMENTED, not VERIFIED:

- the EA was never compiled, and no real MT5 terminal has connected;
- authentication arrived in Phase 14 (Module 13); before it, only trusted networks were checked;
- no device test was run;
- the prompt was truncated in §13.

No ONNX model or Telegram bot exists in this repository.

## MODULE 13 — Security

Status: IMPLEMENTED

Purpose: Authentication, authorization, RBAC, sessions, secret management, encryption, API-key isolation, audit logs, input validation, rate limiting, SSRF protection, prompt-injection defense, browser isolation, tool permissions, sandboxing, network restrictions, and recovery.

Depends on: the backend configuration boundary, PostgreSQL (the identity, audit and incident store), Module 09 (workers run the automatic recovery actions), and Module 12 (trading governance and the MT5 bridge).

Phase: 01 laid the policy and the fail-closed controls. Phase 14 (0.14.0) implements the rest. See `docs/PHASE14_SECURITY_ARCHITECTURE.md`.

Present now (`backend/app/security/`, migration `0009_security`):

- **Requests:**
  - a route policy for every route, enforced by default; a route without a policy is refused;
  - bearer sessions with TTL and idle timeout, revocation, lockout, TOTP MFA with recovery codes, and scoped service tokens;
  - RBAC with five roles plus ABAC escalation rules;
  - idempotency keys;
  - size limits, security headers and an exact-origin CORS allowlist;
  - in-process rate limits.
- **Records:** a hash-chained audit trail, with append-only triggers on PostgreSQL. Events, detectors and incidents.
- **Encryption:** an AES-256-GCM SecretBox with key rotation and rewrap.
- **Agents and models:**
  - an agent registry with policies that can only be narrowed, human-only expiring grants, kill switches and budgets, checked at every model call and workflow claim;
  - a provider guard with outbound redaction, circuit breakers and tool-proposal validation.
- **Trading:** the trading governance engine, and MT5 bridge signature v2 with per-terminal keys.
- **Recovery:** the recovery registry and encrypted backups with restore tests.
- **Android:** a Keystore token store and the Security Center.
- **From earlier phases:** SSRF filters (Phase 06) and the no-network Docker sandbox (Phase 07).

Status is IMPLEMENTED, not VERIFIED:

- rate limits and breakers are per process;
- incidents only reach the log, with no external notifier;
- no real disaster-recovery restore into PostgreSQL;
- no device test;
- the release APK was not assembled offline;
- no real MT5 terminal;
- encryption at rest of the database itself is left to PostgreSQL and the platform.

## MODULE 14 — Observability

Status: SCAFFOLDED

Purpose: Structured logs, metrics, traces, health of API, agents, models, queues, and databases, plus cost, token, error, and performance views.

Depends on: backend process output. Collectors are not deployed.

Phase: 15 for the full stack. Phase 01 has JSON logs, `/api/v1/health`, and `/api/v1/ready`.

There is no metrics endpoint and no tracer. Readiness does not report a database as healthy unless `SELECT 1` succeeds. Phase 14 adds security events, incidents, worker heartbeats, provider breaker state and recovery health (`/api/v1/security/*`, `/api/v1/recovery/health`). Metrics and traces are still absent, so the status stays SCAFFOLDED.

## MODULE 15 — Self-Improvement

Status: DESIGNED

Purpose: Evaluation of agents, models, and prompts, skill versioning, benchmarks, failure analysis, and reversible proposals.

Depends on: Module 03, Module 06, Module 13, human approval.

Phase: 15

The system must not rewrite its own production code or security policy. No self-modification loop exists.


## Master Plan v1 (CP-055) — module notes

- **Module 01 (Android):** the Command five-tab shell, Settings, report charts and share PNG, embedded local-session token source and SecureHttp retry are in source; Android compile/JVM tests were NOT RUN in the authoring container (no SDK/Gradle/JDK), so Module 01 stays SCAFFOLDED/IMPLEMENTED as before and nothing moves to VERIFIED.
- **Quant Lab (Module 10 / research/quant):** adds the source ranker (WP1), test bench (`testbench.py`), immutable report builder (`report.py`) and strategy reference resolver (`strategy_ref.py`), reusing the existing acquisition, dataset, quality, Phase 08 backtester, trading risk and Phase 13 ladder code. Status: IMPLEMENTED, backend tests passed on SQLite; no VERIFIED status (Android, Docker, PostgreSQL, Redis and CI not run).
- **THANOS Command surface:** knowledge kind `test_report`, filtered graph export and improve-loop summary extend the existing Infinity modules; migration `0013_test_reports` is the single Alembic head.

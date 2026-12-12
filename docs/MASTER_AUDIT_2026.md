# THANOS AI — Master audit 2026 (CP-043)

- **Date:** 2026-12-12. **Auditor:** coding agent, MASTER PROMPT 29.
- **Starting commit:** `652ead05798217e94db10576148f649baec0434f` on `main` (CP-042, PR #51). The prompt named `08733e07` / CP-041 as the baseline; the tree was one merged pull request ahead of that, and the tree is what this audit describes.
- **Method:** read the recovery set (`AGENTS.md`, `PROJECT_MEMORY.md`, `NEXT_ACTIONS.md`, `docs/MODULE_REGISTRY.md`, `docs/DEVELOPMENT_STATUS.md`, `CHECKPOINTS.md`, `KNOWN_ISSUES.md`); listed branches, the last 12 CI runs and the last 8 pull requests through the GitHub API; ran lint, every repository check, bandit, pip-audit (system and isolated), the full backend suite with and without PostgreSQL 16; compared the Alembic head schema with every ORM model; inspected route policies, manifests, the embedded runtime, providers, the risk engine and the strategy ladders in source.
- **What this audit is not:** no real phone, no MT5 terminal, no live AI provider call and no Docker daemon were available. Nothing below is marked `VERIFIED_IN_REAL_ENVIRONMENT` without a recorded real run, and unit tests are never counted as real-world verification.

## Status vocabulary

The prompt's statuses are used here. `docs/MODULE_REGISTRY.md` keeps its own fixed vocabulary (`PLANNED` … `VERIFIED`, enforced by `scripts/check_module_registry.py`); the two are not merged.

| Status | Meaning in this audit |
| --- | --- |
| `IMPLEMENTED` | Code exists; no automated test exercises it end to end. |
| `IMPLEMENTED_AND_TESTED` | Code exists and automated tests (pytest, JVM, Robolectric) pass in CI. Says nothing about real-world use. |
| `PARTIALLY_IMPLEMENTED` | Part of the requested behaviour exists; the gaps are named. |
| `MOCK_ONLY` | Only a fake or fixture stands where the real thing should be. |
| `NOT_IMPLEMENTED` | Requested and absent. |
| `BLOCKED` | Cannot proceed here without credentials, hardware, paid services or infrastructure; the blocker is named. |
| `VERIFIED_IN_REAL_ENVIRONMENT` | A recorded run against the real external system (network source, emulator, CI runner) with its checkpoint named. |

## Repository state at the start

| Item | Observed |
| --- | --- |
| Branches | `main`, the session branch. Every feature branch through PR #51 is merged; no open pull request. |
| CI | 11 of the last 12 runs `success` (7/7 jobs where PR-triggered). The push run for `652ead0` on `main` was `in_progress` when inspected. |
| Backend suite (no PostgreSQL) | `829 passed, 13 skipped in 624.17s` on Python 3.13.18. The 13 skips: 12 need `THANOS_TEST_POSTGRES_URL`, 1 needs a Docker daemon. |
| PostgreSQL-only tests | `12 passed, 167 deselected in 13.86s` against a local PostgreSQL 16 on loopback. |
| Lint and checks | `ruff check backend ai scripts research`: clean. Security matrix, secret scan, module registry: clean. bandit with the baseline: no new medium/high finding. |
| Dependencies | `pip-audit` in this container's global Python flagged setuptools 68.1.2, wheel 0.42.0 and soupsieve 2.9.2, which are **system packages of the container, not backend dependencies**. In an isolated venv with only `backend[dev]`: `No known vulnerabilities found`. |
| Routes | 414 policy entries: 407 `authenticated`, 6 `public` (health, readiness, login, docs outside production), 1 `bridge` (MT5 HMAC). |
| Migrations | 12 revisions, single head `0012_quant_focus`. |
| Versions | Android 0.28.0 (versionCode 2); backend `APP_VERSION` 0.14.0 (the phone's `/health` reports 0.14.0, recorded in CP-042). |
| Android | 10 Gradle modules, 42 test files, 271 `@Test` methods. |

## Highest-risk defects found, in the order fixed

| # | Defect | Risk | Evidence | Fix in CP-043 |
| --- | --- | --- | --- | --- |
| D1 | Six of seven SQLite stores (security, discovery and chart intelligence, AMQI X, trading, workflows, memory) build their schema with `create_all`, which never adds a column to an existing table. The first app update that adds a nullable column to any of them would break the phone's existing database on its first query. Only `QuantStore` had an additive upgrade, and it had **no test**. | High (Embedded mode, data loss on update) | `test_store_opens_a_database_from_an_earlier_release[trading]` fails on the original `research/trading/store.py` and passes after the fix (run in this session). | `ai/core/schema_upgrade.py` (`create_and_upgrade`, `add_missing_columns`): additive, nullable columns only; anything else refused naming the table and column; PostgreSQL untouched. Wired into all seven stores; `research/quant/store.add_missing_columns` keeps its name and `QuantStoreError`. 10 tests. |
| D2 | No test compared the Alembic head with the ORM models, although servers build their schema from migrations and the phone from the models. | High (silent schema divergence between Remote and Embedded) | Measured in this session: no table, column or nullability difference today; only String/Text and unique-index/unique-constraint differences. | `test_alembic_head_matches_every_orm_model` fails on any table, column or nullability difference, and on a table owned by two ORM bases. |
| D3 | The status documents named a stale migration head (`0009_security`) and a stale current line (Phase 14, 0.14.0). The README still said "Phase 01 is the foundation only" and claimed no Android build result. Module 01 said an assemble "is not green yet" (it has been green for months). | Medium (misleads the next agent and the owner) | `scripts/check_docs_consistency.py` reported both head claims on the original tree. | Documents corrected; `scripts/check_docs_consistency.py` in CI (`secret-scan` job) fails on a stale head claim, an unrecorded newest checkpoint, a missing app version, a malformed execution journal or a missing release document. 4 tests. |
| D4 | CI kept the phone APK as an artifact without checking it, and the release job checked only the signature. | Medium (a broken or debuggable artifact could be handed out) | `.github/workflows/ci.yml` at `652ead0`. | `scripts/verify_apk.py`: ZIP CRC, required entries, v2/v3 signing block or v1 signature, the embedded Python runtime per ABI; with `aapt2`: package, debuggable flag, cleartext for release. Added after `assembleRemoteDebug`, before the phone-APK upload, and in `android-release`. 5 tests. |
| D6 | Three Redis Streams workflow tests (worker, reclaim and dead-letter, outage fallback) were skipped in every CI run because `ubuntu-latest` has no `redis-server`; the log did not say why. | Medium (recovery path untested in CI) | CI run 49016112179: `857 passed, 4 skipped` against `860 passed, 1 skipped` locally | `backend-tests` installs `redis-server`; pytest runs with `-rs`. |
| D5 | The README quickstart started uvicorn on `0.0.0.0`. | Low (dev only, auth is enforced by default) | README line 83 at `652ead0`. | Loopback by default, with a note on binding another interface. |

No critical or high security vulnerability was found in source. Every finding the prompt listed as a possible weakness was checked: see "Security and privacy".

## Subsystems

Each entry: implementation, sources, tests, real-world evidence, missing functionality, known bugs, dependencies, risk, recommended action.

### 1. Backend platform and API

- **Status:** `IMPLEMENTED_AND_TESTED`.
- **Implementation:** FastAPI app (`backend/app/main.py`), Pydantic settings with the `THANOS_` prefix and no dotenv read, JSON logs, error envelope, readiness that reports `not_configured` without a database.
- **Tests:** `test_health.py`, `test_config.py`, `test_errors.py`, `test_logging.py`, and every API test file.
- **Real-world:** the backend started inside the release APK on an emulator and answered `/api/v1/health` (CP-042); CI imports the app inside the Docker image (`compose-config`).
- **Missing:** `APP_VERSION` (0.14.0) is not tied to the app version (0.28.0).
- **Risk:** low. **Action:** decide one version source before the first public release.

### 2. Security and governance (Module 13)

- **Status:** `IMPLEMENTED_AND_TESTED`.
- **Sources:** `backend/app/security/` (route policy, enforcement, identity with sessions, MFA, lockout, service tokens; RBAC/ABAC; hash-chained audit; incidents; backups; recovery registry), `ai/core/governance.py`.
- **Tests:** 81 tests in `test_phase14_*.py` including Hypothesis fuzzing; `test_route_inventory_equals_the_policy_table`; the security matrix is generated from `route_policy.py` and checked in CI (`generate_security_matrix.py --check`).
- **Real-world:** sign-in and owner creation on the emulator (CP-042). No external notifier, multi-replica limiter or real disaster-recovery restore.
- **Risk:** low in code; operational items unverified. **Action:** a real restore drill on PostgreSQL.

### 3. Persistence, migrations and recovery

- **Status:** `IMPLEMENTED_AND_TESTED` (after D1 and D2).
- **Sources:** `backend/migrations/versions/0001…0012`, `ai/core/schema_upgrade.py`, the seven stores, `backend/app/security/backup.py`.
- **Tests:** `test_migrations.py` (single head), upgrade/downgrade on PostgreSQL in `test_phase10_infra.py`, `test_phase11.py`, `test_phase12.py`, `test_phase13.py`, `test_phase14_postgres.py`, `test_quant_m19_feeds.py`, `test_infinity_m20.py`; `test_schema_integrity.py` (new).
- **Real-world:** PostgreSQL 16 migrations ran in CI and locally in this session. A phone database written by one release and opened by the next has run only as a same-version reinstall (CP-042).
- **Missing:** SQLite stores carry no schema version stamp; a non-additive change has no phone path (it is refused, not silently applied). No user-visible export of the phone database (`allowBackup=false`).
- **Risk:** medium. **Action:** add an export/import of the phone's data directory before the first non-additive change.

### 4. AI core and providers (Module 02)

- **Status:** `IMPLEMENTED_AND_TESTED`; live calls `BLOCKED` (no credential).
- **Sources:** `ai/providers/`, `ai/routing/` (explain, executor with retries, backoff, circuit breaker, budget; six multi-provider modes), `backend/app/services/model_selection.py`.
- **Tests:** `test_phase03.py`, `test_infinity_m12_providers.py`, `test_model_selection.py`, `test_rate_limits.py`, all against mocked transports.
- **Real-world:** none. No provider has been called for real.
- **Risk:** medium (behaviour against real rate limits unknown). **Action:** one key, one discovery, one chat, recorded as live only on success.

### 5. Multi-agent, memory, web research, software engineering (Modules 03–06)

- **Status:** `IMPLEMENTED_AND_TESTED`. LangGraph, Qdrant, Graphiti and Playwright are deliberately not installed.
- **Real-world:** keyless web search answered from the container with varying success (CP-038); the Docker sandbox test passed where a daemon existed (Phase 07) and is skipped here.
- **Risk:** low. **Action:** none for release.

### 6. Workflow engine (Module 09)

- **Status:** `IMPLEMENTED_AND_TESTED` (SQLite, real Redis and PostgreSQL 16 in earlier phases).
- **Recovery:** outbox, leases, idempotent handlers, `recovery_required` for an uncertain non-idempotent outcome; schedules with DST rules.
- **Missing:** Compose worker not run (no Docker daemon).
- **Risk:** low.

### 7. Quant data infrastructure (Module 10, M19–M20, M27)

- **Status:** `IMPLEMENTED_AND_TESTED`; Dukascopy, Binance and Kraken `VERIFIED_IN_REAL_ENVIRONMENT` (container network, CP-019, CP-032, CP-033, CP-041).
- **Sources:** `research/quant/providers.py` (Dukascopy bars, Dukascopy ticks with measured spread, Binance, Kraken, MT5 export), `reference.py` (ECB fixings), `acquisition.py` (chunks, checkpoints, retries with backoff, `Retry-After`, `rate_limit_exhausted`), `quality.py`, `feeds.py` (leases, cursors, gap ledger, snapshots), `crosscheck.py`, `focus.py`.
- **Present per provider:** provenance and raw-file hashes, UTC normalisation, missing-bar and duplicate detection, anomaly reporting (never deletion), retry with exponential backoff, rate-limit handling, persistent acquisition checkpoints and resume, source-specific errors, provider health from recorded events (a provider is `live_tested` only after a real success, never because of an HTTP 200 alone).
- **Cross-source:** `POST /quant/crosscheck` compares sources against ECB fixings; instruments with one source say so.
- **Instrument universe:** EURUSD, GBPUSD, USDJPY, XAUUSD, XAGUSD (Dukascopy); USDCHF, AUDUSD, USDCAD (Kraken); BTCUSDT, ETHUSDT (Binance). User-chosen research focus of at most three targets (pair and timeframe); autonomous scans refuse to run without one.
- **Missing:** Coinbase, Bitstamp and Stooq `NOT_IMPLEMENTED`; NZDUSD, crosses and index CFDs not added (Dukascopy probe throttled, nothing added unverified); Kraken serves only the last 720 bars; USDJPY has no second source; crypto has no second source.
- **Risk:** medium (single-source instruments). **Action:** a second keyless crypto source with historical paging (Bitstamp or Coinbase) mapped as USD, never merged with USDT data without an explicit normalisation.

### 8. Research engines (Modules 08, 11; Infinity M1–M25)

- **Status:** `IMPLEMENTED_AND_TESTED`; real-data runs recorded (BTC/ETH H1, EURUSD M1).
- **Present:** discovery engine with candle-by-candle backtest; chart intelligence with point-in-time events; AMQI X with purged k-fold, embargoed walk-forward and an untouched holdout with a read budget; BH multiple-testing correction with effective trials; deflated Sharpe; causal ladder stopping at `causal_candidate`; information theory, entropy and mutual information scans; symbolic regression (GP-2, Pareto front); market physics (DFA, MF-DFA, Lyapunov, BDS, surrogates); liquidity and order flow (Kyle λ, Amihud, Roll, Corwin–Schultz, VPIN); regimes (PELT, BOCPD); tick replay; negative knowledge; adversarial challenge; research programmes with pre-registration and forward holdouts; calibration scenarios with null and positive controls.
- **Evidence discipline:** every study run is a registered experiment with a bar digest and result hash, reproducible by `director.reproduce`; records are append-only and hashed.
- **Real-world results:** known stylised facts replicated (volatility clustering, multifractality, contemporaneous Kyle λ); every next-return equation rejected except one bar-range equation `robust_under_stress` on BTCUSDT H1 (CP-039). **Nothing is tradable.**
- **Missing:** portfolio optimisation exists only as a descriptive portfolio module (`research/discovery/portfolio.py`, `research/trading/portfolio.py`), not as an allocator.
- **Risk:** low in method; findings are scarce, which is the honest outcome. **Action:** none to the gates. Do not lower thresholds.

### 9. Strategy DNA and the strategy lifecycle

- **Status:** `IMPLEMENTED_AND_TESTED`. Not run to completion on real data: no real finding passes the M15 gate.
- **Present:** fingerprinting (`research/discovery/strategy.fingerprint`), lineage with parents and relations, mutation and crossover (`research/discovery/generation.py`), duplicate and near-duplicate rejection (`research/amqi_x/evolution.py`), similarity (`research/amqi_x/genome.similar`), versioning (a change is a new version, each graded once), negative knowledge on failure, measured costs from tick data, context filters.
- **The requested lifecycle already exists.** It is the Phase 13 eligibility ladder in `research/trading/validation.py`, and the project rules forbid a second ladder. Mapping:

| Requested state | Existing state and gate |
| --- | --- |
| DISCOVERED | Strategy DNA `draft` / Phase 08 strategy version |
| HYPOTHESIS_REGISTERED | Infinity/AMQI X pre-registration; M25 programme pre-registers before the holdout exists |
| BACKTESTED | Strategy DNA `backtested` (Phase 08 backtester, fills at next open or later, stop first) |
| STATISTICALLY_VALIDATED | `reproduced`, `purged_cv_validated` (BH family, effective trials) |
| ADVERSARIALLY_TESTED | `adversarial_validated` (Phase 09 battery) |
| WALK_FORWARD_VALIDATED | `embargoed_walk_forward_validated` |
| OUT_OF_SAMPLE_VALIDATED | `untouched_holdout_validated` (5-read budget, access log) and `cost_robust_validated` |
| PAPER_ELIGIBLE | `paper_eligible` |
| PAPER_TESTING | `paper_testing`, then `paper_validated` |
| APPROVED_FOR_MANUAL_REVIEW | `human_review_required` (top state; `live` raises `LivePromotionRefused`) |

- **Missing:** retirement is explicit for holdouts, not for strategy versions (a version is superseded, not retired with a reason); degradation detection on paper results is not automatic.
- **Risk:** low. **Action:** a `retired` event with reason for strategy versions, written append-only, when the first strategy reaches paper testing.

### 10. Controlled self-improvement (M16, Module 15)

- **Status:** `IMPLEMENTED_AND_TESTED`; the real Docker gate `BLOCKED` (no daemon).
- **Present:** proposals only; allowlist and hard refusals (security, settings, trading, migrations, CI, validation gates, holdout, M16 itself); static checks; a sandbox regression gate comparing base and patched; approval by someone other than the proposer; versioned forward and reverse patches. The system applies nothing. Each proposal carries the problem, evidence, change, expected benefit, risk, tests and rollback that the prompt asks for.
- **Risk:** low (fails closed). **Action:** build `thanos-sandbox-research:0.16` where Docker runs and gate one harmless proposal.

### 11. Portfolio and risk engine

- **Status:** `PARTIALLY_IMPLEMENTED`.
- **Present:** `research/trading/risk.py`: 16 required limits that fail closed (risk per trade, open risk, daily and weekly loss, drawdown, per-instrument exposure, correlation-aware exposure with unknown correlation counted as full, positions, leverage, consecutive losses, execution failures, price and account age, spread multiple); immutable profile versions written only through the trusted API with a reason. `research/trading/` imports no model provider, so no AI output can override a limit.
- **Missing:** Monte Carlo of portfolio paths, scenario and stress analysis, regime-dependent limits and risk-based allocation are `NOT_IMPLEMENTED` in the trading engine (bootstrap exists in the research statistics only).
- **Risk:** medium before paper trading at scale. **Action:** a stress module that reads the same immutable profile and reports, never relaxes.

### 12. Paper trading and MT5 (Module 12)

- **Status:** paper engine and bridge `IMPLEMENTED_AND_TESTED`; MT5 demo connectivity `BLOCKED` (no terminal or account here); live orders `NOT_IMPLEMENTED` by design.
- **Present:** deterministic, causal paper engine with a look-ahead guard; trade lifecycle state machine where `submitted_to_simulator` is reachable only through `risk_approved`; recovery by replay, never by invented positions; read-only EA `research/trading/mql5/ThanosBridge.mq5` with HMAC signature v2, per-terminal keys, nonce and time window; symbol and timeframe mapping; per-field quality; `THANOS_LIVE_TRADING_ENABLED=true` stops startup.
- **Real-world:** none. The EA has never been compiled; no terminal has connected.
- **Risk:** low (no order path). **Action:** compile the EA in MetaEditor and connect a demo terminal read-only.

### 13. Android — Remote flavour

- **Status:** `IMPLEMENTED_AND_TESTED` (JVM, Robolectric, `assembleRemoteDebug` in CI).
- **Present:** Compose Material 3, Hilt, Retrofit; Keystore token storage; one authenticated client; HTTP refused except HTTPS or loopback/emulator hosts without userinfo; cleartext only in the debug manifest; `allowBackup=false`; only the launcher activity exported.
- **Real-world:** none on a device.
- **Risk:** low.

### 14. Android — Embedded flavour

- **Status:** `IMPLEMENTED_AND_TESTED`; release build `VERIFIED_IN_REAL_ENVIRONMENT` **on an x86_64 emulator only** (CP-031, CP-042).
- **Present:** the backend, worker and self-healing loop as threads in the app process (`backend/app/embedded.py`, Chaquopy, Python 3.13); SQLite; loopback only (any other host refused in code); production settings with enforced auth; per-install secret key file (`0600`); Keystore-sealed provider keys; reduced concurrency; the M18 setup screen.
- **Recovery:** feeds and acquisitions resume from checkpoints; workflows recover from leases; a same-key update kept the data on the emulator (CP-042).
- **Missing:** no measurement of memory, CPU, battery or background limits; process-death behaviour of a long research job on Android not observed; no foreground service for long jobs; no data export.
- **Real-world:** never run on a real phone.
- **Risk:** high until a real device run. **Action:** install the signed APK on the owner's phone, set a target, acquire, run one cycle, kill the app mid-cycle, reopen, and record what resumed.

### 15. Observability (Module 14)

- **Status:** `PARTIALLY_IMPLEMENTED`: JSON logs and the Live Cognition Observatory (M17); no tracer or metrics store.

### 16. CI/CD and release

- **Status:** `IMPLEMENTED_AND_TESTED` for the 7 PR jobs; `android-release` `BLOCKED` on repository secrets and a manual dispatch.
- **Jobs:** backend-tests (with PostgreSQL 16, lint, security matrix), security-scan (bandit with a reviewed baseline, pip-audit), secret-scan (secrets, registry, and now docs consistency), compose-config (render, build image, import app), android-jvm, android-assemble (remote debug, Robolectric UI tests, now APK verification), android-embedded (pydantic-core for Android from source, embedded debug, now APK verification, artifact).
- **No swallowed failures found:** each step runs with the default `bash -e` or `set -euo pipefail`; the only `|| true` is the SDK licence prompt, whose failure is caught by the following `sdkmanager` call.
- **Skips:** 12 PostgreSQL tests run in CI (the job has a PostgreSQL service); the Docker sandbox test is skipped with a stated reason (no sandbox image on the runner). **D6, found by this PR's first CI run:** the three Redis Streams workflow tests skipped silently on the runner (no `redis-server` binary) while passing locally; the job now installs `redis-server` and runs `pytest -q -rs` so every skip names its reason.

## Security and privacy

| Concern | Finding |
| --- | --- |
| Authentication and authorisation | Enforced by default; 407 of 414 routes authenticated; production refuses `THANOS_AUTH_MODE=disabled`; route inventory must equal the policy table. |
| Secrets | `scripts/check_secrets.py` clean; signing key and `keystore.properties` git-ignored; settings take `SecretStr`; no secret in `BuildConfig`. |
| Android Keystore | Tokens and provider keys sealed with the Keystore. |
| Binding | Embedded server refuses any host but `127.0.0.1`/`::1`; README quickstart now loopback. |
| SQL injection | ORM queries; the two f-string DDL statements take names and types from ORM metadata only (`# nosec B608` with that reason). |
| Path traversal and file access | Raw files are write-once under configured roots; imports read from `THANOS_QUANT_IMPORT_PATH`. Not re-fuzzed in this audit. |
| Unsafe deserialisation | No `pickle` of external input found by bandit; compute jobs use an allowlisted result loader. |
| Rate limiting | API limiter with `Retry-After`; login lockout (15 min). |
| Debug in release | `isMinifyEnabled=false` (R8 off, documented); release manifest has `usesCleartextTraffic=false`; debuggable is now checked by `verify_apk.py --release`. |
| Logging | Passwords, tokens, keys and recovery codes are never logged (Phase 14 rule, tested). |
| Dependencies | Isolated `pip-audit`: no known vulnerabilities. Android dependencies are not audited by a tool (no OWASP plugin) — recorded in KNOWN_ISSUES. |

## Documentation consistency

Corrected in CP-043: README current state, `docs/DEVELOPMENT_STATUS.md` (now the single authoritative status), `PROJECT_MEMORY.md` migration head, `docs/MODULE_REGISTRY.md` Module 01, `NEXT_ACTIONS.md` pointer, `KNOWN_ISSUES.md`, `CHANGELOG.md`, `DEVELOPMENT_JOURNAL.md`, `CHECKPOINTS.md` CP-043. Historical checkpoint records and test counts were not rewritten. `scripts/check_docs_consistency.py` keeps the checkable facts honest from now on.

## Verdict

**PARTIALLY VERIFIED.** Not a verified release candidate: acceptance criteria 9 (paper trading independently validated), 11 (Android beyond an emulator), 14 (release artefacts integrity-checked in CI with the real key) and the real-device parts of 10 are open. See `docs/RELEASE_READINESS.md`.

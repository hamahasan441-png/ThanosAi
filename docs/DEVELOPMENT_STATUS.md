0.14.0 adds Phase 14 (Module 13): zero-trust authentication and authorization on every route, the hash-chained audit trail, agent and trading governance, MT5 bridge signature v2 with per-terminal keys, incidents, the recovery registry, encrypted backups with restore tests, and the Android Security & Governance Center (A–P). Live trading stays hard-disabled. Local pytest: 440 passed, 1 skipped, with PostgreSQL 16. Local Gradle JVM tests and `:app:assembleDebug` passed; `:app:assembleRelease` NOT RUN (offline cache). Compose config rendered; image build NOT RUN (no Docker daemon). Device UI and a real MT5 terminal NOT RUN. Phase 15 was not started.
0.13.0 adds Phase 13 (Module 12): paper trading, risk, the eligibility ladder and the read-only MT5 bridge. Live trading stays hard-disabled. Local pytest: 360 passed, 1 skipped, with PostgreSQL 16. Local Gradle JVM tests and `:app:assembleDebug` passed with the Trading Center. Four pre-declared rules on real BTC/ETH H1 were all rejected at purged CV. MQL5 compile and a real terminal NOT RUN. Compose NOT RUN. Phase 14 was not started.
0.12.1 adds the AMQI X validation gates (purged CV, embargoed walk-forward, untouched-holdout confirmation and budget) and an experiment registry that records every study run, failed ones included, with reproduction. Local pytest: 333 passed, 1 skipped, with PostgreSQL 16. Android unchanged; Gradle not re-run. Compose NOT RUN.
Phase 12 adds AMQI X (Module 11). Local pytest: 327 passed, 1 skipped, with PostgreSQL 16. Local Gradle JVM tests and `:app:assembleDebug` passed with Quant Lab section F. Real-data programs on Binance BTCUSDT/ETHUSDT H1 and Dukascopy EURUSD M1 recorded; no real-data finding reached `statistically_supported`. Narration against a live provider NOT RUN. Compose NOT RUN. Phase 13 was not started.
Phase 11 adds the quantitative research lab (Module 10). Local pytest: 296 passed, 1 skipped, with PostgreSQL 16. Local Gradle JVM tests and `:app:assembleDebug` passed with the Quant Lab sections. Real acquisitions from Binance and Dukascopy recorded. Compose NOT RUN. Phase 12 was not started.
Phase 10 adds the workflow engine (Module 09). Local pytest: 276 passed, 1 skipped, with real Redis and PostgreSQL 16. Local Gradle JVM tests and `:app:assembleDebug` passed with the Workflows screen. Compose NOT RUN (no Docker daemon). Phase 11 was not started.
Phase 09 adds chart intelligence and market learning. Local pytest: 231 passed. Local Gradle JVM tests and `:app:assembleDebug` passed with Market Intelligence. One real-data run: BTCUSDT/ETHUSDT H1 from Binance's public archive; XAUUSD/FX NOT RUN (Dukascopy HTTP 429). Postgres not contacted. Phase 10 was not started.
Phase 08 adds the offline discovery and intelligence engine. Local pytest: 197 passed. Local Gradle JVM tests and `:app:assembleDebug` passed with Quant Lab. Real-market data NOT RUN (Dukascopy HTTP 429). Postgres not contacted. Phase 09 was not started.
Phase 07 adds the software engineering engine. Code runs only in Docker with no network. Local pytest: 156 passed, including a real Docker isolation test. Local Gradle: JVM tests and `:app:assembleDebug` passed. No live model call. Phase 08 was not started.
Review after Phase 06 fixed the defects listed in CHANGELOG 0.6.1. Local pytest: 113 passed. Docker and Gradle were not run locally. Phase 07 was not started.
Phase 06 reads public pages and refuses unconfigured search. Playwright is not installed. Local pytest: 89 passed. Gradle was not run for this phase. Phase 07 was not started.
Phase 05 adds a SQL memory store, keyword retrieval, and caller-supplied vectors. Qdrant is not installed. Local pytest: 78 passed. Postgres upgrade and Gradle were not run. Phase 06 was not started.
Phase 04 adds the in-process agent control plane. LangGraph is not installed. Model steps fail closed without a provider. Local backend pytest: 64 passed. Gradle was not run. Phase 05 was not started.
Phase 03.5 records open-source decisions only. No candidate was installed. No module is VERIFIED.
Dependabot: AGP 8.10.1 CI is green. Hilt 2.60.1, hilt-navigation-compose 1.4.0, and serialization 1.13.0 failed compile and stay off main. Phase 04 was not started.
Follow-up after Phase 03: GitHub Action majors and Retrofit 3.0.0 are pinned. Kotlin 2.5, AGP 9.5, Hilt 2.61, and Navigation 2.10 are not. Gradle was not run for this follow-up.
Phase 03 adds the AI gateway and a historical Dukascopy reader. Live provider calls are not verified. Gradle was not run in the authoring environment for this commit.
Phase 02 Android foundation added. Gradle was not run in the authoring environment. CI on the previous commit remains the last green assemble.

# Development status

Current line: Phase 14 security and governance (0.14.0). Module 13 is IMPLEMENTED. No module is VERIFIED.

| Area | Status | Evidence |
| --- | --- | --- |
| Backend tests | 440 passed, 1 skipped on Python 3.13 after Phase 14, with `THANOS_TEST_POSTGRES_URL` set | `cd backend && pytest -q` |
| Security (Phase 14) | Route policy for all 322 routes, enforcement, identity (sessions, MFA, lockout, service tokens), RBAC/ABAC, audit chain with PostgreSQL append-only triggers, incidents, agent governance, provider guard, trading governance, MT5 v2 keys, recovery registry, encrypted backups (81 tests in `backend/tests/test_phase14_*.py`, including Hypothesis fuzzing). External notifier, multi-replica limits and a real DR restore NOT RUN | `docs/PHASE14_VERIFICATION_REPORT.md` |
| Workflows | Engine, worker, scheduler, events and API tested on SQLite, a real Redis server and PostgreSQL 16. Compose NOT RUN (no Docker daemon) | `backend/tests/test_phase10*.py`, `docs/WORKFLOW_ENGINE.md` |
| AI gateway | Implemented, not live-tested | `POST /api/v1/ai/chat` returns 409 without a provider |
| Agents | Control plane tested. LangGraph is not installed | `backend/tests/test_phase04.py` |
| Memory | SQL store tested. Qdrant is not installed | `backend/tests/test_phase05.py` |
| Web research | HTTP read and blocked search tested. No live provider call | `backend/tests/test_phase06.py` |
| Engineering | Engine, API, and Docker sandbox tested. Model steps scripted; no live provider | `backend/tests/test_phase07.py` |
| AMQI X | Director, engines, hypothesis lab, causal ladder, evolution, adversarial tests, time machine, synthetic calibration, knowledge store and API tested (`backend/tests/test_phase12.py`, 37 tests). Purged CV, embargoed walk-forward and holdout gates; every study run registered and reproducible (CP-017). Null calibration passed; real-data programs on BTC/ETH H1 and EURUSD M1. Narration with a live provider NOT RUN. Prompt truncated at 15.1 | `docs/AMQI_X.md` |
| Trading | Packages, eligibility ladder, risk, portfolio, simulator, paper engine, journal, MT5 bridge protocol and API tested (`backend/tests/test_phase13.py`, 27 tests). Real BTC/ETH H1: four pre-declared rules rejected at purged CV. EA not compiled; no real MT5 terminal. Live trading hard-disabled | `docs/TRADING.md` |
| Quant lab | Providers, acquisition, quality, lineage, experiments, analytics and API tested (`backend/tests/test_phase11.py`, 20 tests). Real acquisitions: Binance BTCUSDT/ETHUSDT H1, Dukascopy EURUSD M1. No bid/ask or tick source; MT5 import tested on fixtures only | `docs/QUANT_LAB.md` |
| Discovery | Engine, loop, store and API tested on planted and random-walk synthetic data. Real-market run NOT RUN (HTTP 429) | `backend/tests/test_phase08.py` |
| Chart intelligence | Detectors, ladder, hypotheses, orchestrator, API tested on synthetic data; one real run on BTCUSDT/ETHUSDT H1 (Binance public klines). XAUUSD/FX NOT RUN | `backend/tests/test_phase09.py`, `docs/CHART_INTELLIGENCE.md` |
| Sandbox | Real Docker run: uid 65534, no network, read-only root | `test_docker_sandbox_isolation_for_real` (skips without Docker) |
| Android | Local `:app:assembleDebug` and JVM tests (`:domain`, `:data`, `:core:network`) passed with Quant Lab (sections A–F, F = AMQI X), the Trading Center (A–S), the Security Center (A–P), Market Intelligence and Workflows (Gradle 8.14.3, JDK 17). Keystore token storage, one authenticated client, release without cleartext. Release assemble NOT RUN offline | Not a device test. |
| Migrations | Head is `0009_security` (upgrade from `0008` with data, downgrade and clean install tested on PostgreSQL 16). Before it, head was `0008_trading`. Upgrade and downgrade run on SQLite; `0005_workflows` through `0008_trading` also upgraded and downgraded on local PostgreSQL 16 | `backend/tests/test_migrations.py` |
| Auth | Enforced by default on every route except `/health`, `/ready`, login and non-production docs. Production refuses `THANOS_AUTH_MODE=disabled` | `docs/PHASE14_SECURITY_ARCHITECTURE.md` |
| MT5 | Read-only telemetry bridge; orders denied. Signature v2 with per-terminal keys, nonce and time window; v1 refused unless enabled outside production. EA not compiled; no real terminal | `mt5.orders`, `docs/MT5_BRIDGE_PROTOCOL.md` |

Phase 01 local result, kept as history: `29 passed, 2 warnings in 0.72s` on Python 3.10.22. Do not quote that count as the current suite.

Do not copy `SCAFFOLDED` or `DESIGNED` into a release note as a shipped feature.

# THANOS AI

THANOS AI is a modular AI platform. Phase 01 is the foundation only: a FastAPI backend, provider-independent AI contracts, an Android project skeleton, Docker Compose, and the architecture record. It is not a working assistant, trading system, or agent runtime.

The GitHub repository previously contained only this README, with the text `# ThanosAi` and `Trading`. That note is kept as product scope for the quantitative modules. No earlier implementation was present to preserve.

## What works in this phase

- `GET /api/v1/health` returns the process status.
- `GET /api/v1/ready` reports the database as `not_configured` unless `SELECT 1` succeeds.
- Settings refuse to boot if live trading is turned on.
- AI contracts, an in-memory model registry, and a router that only resolves registered metadata. No model provider is called.
- Secret scan, module-registry check, and Android source-layout check.

## What does not work yet

Provider adapters are OpenAI-compatible and unverified against a live credential. LangGraph, Qdrant, Graphiti, and Playwright are not installed. Memory is a SQL store when `THANOS_MEMORY_URL` is set, and it does not generate embeddings. RAG does not invent an answer when no model provider is configured. Web search returns no hits unless a Brave key is configured, and that live call is not recorded. AMQI X sentiment and calendar data, MT5 orders, accounts, and tracing are not implemented.

Phase 08 adds an offline discovery engine (`research/discovery/`, `/api/v1/discovery`, `docs/DISCOVERY_ENGINE.md`). It researches stored historical bars, backtests candle by candle, and never promotes a strategy to live trading. Its own recorded results use synthetic data.

Phase 09 adds chart intelligence and market learning (`research/intelligence/`, `/api/v1/intelligence`, `docs/CHART_INTELLIGENCE.md`), covering:

- point-in-time chart events;
- regimes, profiles and cross-market studies;
- hypotheses and an evidence ladder;
- adversarial tests and research jobs with pause, resume and recovery;
- the Android Market Intelligence screen.

One real-data run is recorded: a year of BTCUSDT and ETHUSDT hourly bars from Binance's public archive. Its findings are volatility-timing effects, not trading signals. XAUUSD and FX were not run, because Dukascopy rate-limited this environment.

Phase 10 adds the workflow and automation engine (`ai/workflows/`, `/api/v1/workflow-*`, `docs/WORKFLOW_ENGINE.md`). It provides versioned definitions, a transactional outbox, Redis Streams workers with a database fallback, retries, approvals bound to the action, cron/interval/once schedules, an event bus, and the Android Workflows screen. Start a worker with `python -m app.workers.main` (from `backend/`). Approvals are not authenticated. They are accepted only from loopback or trusted networks. Workflows cannot trade, place orders, run shell commands, or push code.

Phase 11 adds the quantitative research lab (`research/quant/`, `/api/v1/quant`, `docs/QUANT_LAB.md`), covering:

- an instrument and provider registry whose provider states come from recorded events;
- chunked, resumable acquisition through workflows (Binance public klines, Dukascopy BID candles, MT5 CSV exports);
- seven-dimension quality with research eligibility gates, and immutable lineage;
- nine experiment kinds with config hashes, repeat detection, multiple-testing correction, evidence labels and reproducibility checks;
- multi-market analytics, comparisons and full reports;
- Android Quant Lab sections.

Partial data is never registered, and spreads or ticks are never derived from candles. Acquisition and run controls are accepted only from loopback or trusted networks.

Phase 12 adds AMQI X, an offline market scientist (`research/amqi_x/`, `/api/v1/amqi`, `docs/AMQI_X.md`). It covers:

- a deterministic research director that never ranks by profit;
- motif (matrix profile), grammar, genome and anomaly engines;
- a hypothesis lab with a recorded 12-state lifecycle;
- a causal ladder, cross-market and multi-timeframe studies;
- multi-objective strategy discovery (candidates only);
- adversarial tests, a historical time machine and a labelled synthetic universe with null calibration;
- an immutable knowledge library;
- the Android Quant Lab section F.

No model provider is needed. In the default `full_offline` mode, narration is off.

Phase 13 adds paper trading, risk controls, the eligibility ladder and a read-only MT5 bridge (`research/trading/`, `/api/v1/trading`, `docs/TRADING.md`). Live trading stays hard-disabled.

Phase 14 adds zero-trust security and governance (`backend/app/security/`, `docs/PHASE14_SECURITY_ARCHITECTURE.md`):

- authentication and a permission check on every route;
- users, sessions, TOTP MFA, scoped service tokens and five roles;
- a hash-chained audit trail and incidents;
- agent governance with kill switches and budgets;
- trading governance before every paper action;
- MT5 signature v2 with per-terminal keys;
- a recovery registry of bounded self-healing actions;
- encrypted backups with restore tests;
- the Android Security & Governance Center.

THANOS Infinity (unreleased, M1–M10) adds an autonomous discovery cycle over the research data (`research/infinity/`, `/api/v1/infinity`, `docs/INFINITY_MASTER_PLAN.md`): information-theoretic scans, a dimension-checked equation lab, hypotheses with evidence levels, a knowledge graph that keeps contradictions, and meta-research. M9 adds adversarial verification of each finding: sign and bid–ask bounce tests, a sensitivity grid, purged CV, a hash-bound holdout, calibration, and an evidence package (`docs/INFINITY_VALIDATION_STANDARD.md`). M10 adds cross-asset, regime and anomaly questions, each verified by the same stages. Findings are research records, never trading signals.

After deploying, create the first owner inside the backend container with `python -m app.security.cli bootstrap-owner --username <name>`. The password is read from the terminal. Then sign in with `POST /api/v1/identity/login`.

## Local backend

```bash
python -m venv .venv
source .venv/bin/activate
pip install -e "./backend[dev]"
ruff check backend ai scripts
cd backend && pytest -q
uvicorn app.main:app --app-dir backend --host 0.0.0.0 --port 8000
```

Configuration is process environment only. See `.env.example`. The app does not read that file.

Phase 01 validation on Python 3.10.22: `pytest -q` reported `29 passed, 2 warnings`, and `ruff check backend ai scripts` reported `All checks passed`. The warnings come from FastAPI and Starlette dependencies, not from a failing assertion.

## Docker

Compose was rendered with `docker compose config` during Phase 14. No image was built there, because that environment had no Docker daemon. The file is `infrastructure/docker/compose.yaml`. GitHub Actions job `compose-config` renders it.

```bash
docker compose --env-file .env.example -f infrastructure/docker/compose.yaml up --build
```

Postgres is not published on a host port. Redis in this development file has no password and must not be exposed as-is.

## Android

The project is `android/`. JVM modules are `:domain` and `:core:network`. The UI modules need Android SDK 35. Gradle and the Android SDK were not installed during Phase 01, so this repository does not claim an Android build result. CI jobs `android-jvm` and `android-assemble` are the first attempt.

## Next phase

Phase 14 is the current line, with THANOS Infinity M1–M10 on top. Phase 15 starts only when its prompt is sent. Read `AGENTS.md` and `NEXT_ACTIONS.md` before changing the repository.

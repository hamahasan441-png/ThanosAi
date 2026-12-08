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

Provider adapters are OpenAI-compatible and unverified against a live credential. Memory, web research, workflow workers, AMQI X calculations, MT5 orders, accounts, and tracing are not implemented. The multi-agent control plane plans tasks and calls the model gateway. Without a configured provider those steps fail and do not invent an answer. LangGraph is not installed. Do not treat design documents as features.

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

Docker was not installed in the environment that produced this commit, so Compose was not rendered here. The file is `infrastructure/docker/compose.yaml`. GitHub Actions job `compose-config` renders it.

```bash
docker compose --env-file .env.example -f infrastructure/docker/compose.yaml up --build
```

Postgres is not published on a host port. Redis in this development file has no password and must not be exposed as-is.

## Android

The project is `android/`. JVM modules are `:domain` and `:core:network`. The UI modules need Android SDK 35. Gradle and the Android SDK were not installed during Phase 01, so this repository does not claim an Android build result. CI jobs `android-jvm` and `android-assemble` are the first attempt.

## Next phase

Stop after Phase 01. The next prompt is `PROMPT 02/15 — ANDROID APPLICATION FOUNDATION`. Read `AGENTS.md` and `NEXT_ACTIONS.md` before changing the repository.

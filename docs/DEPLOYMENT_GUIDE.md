# Deployment guide

## Local backend without Docker

```bash
python -m venv .venv
source .venv/bin/activate
pip install -e "./backend[dev]"
cd backend
uvicorn app.main:app --host 0.0.0.0 --port 8000
```

No database is required. Readiness will say `not_configured`.

To exercise Postgres later:

```bash
export POSTGRES_PASSWORD='choose-a-password'
export THANOS_DATABASE_URL="postgresql+psycopg://thanos:${POSTGRES_PASSWORD}@localhost:5432/thanos"
alembic upgrade head
```

Run Alembic from `backend/` so `alembic.ini` resolves. Do not point it at a database you do not own.

## Docker Compose

File: `infrastructure/docker/compose.yaml`.

```bash
docker compose --env-file .env.example -f infrastructure/docker/compose.yaml up --build
```

Replace `change-me` before any shared machine. Services: Postgres 16, Redis 7, backend image from `backend/Dockerfile`. The image runs as uid 10001 and does not include the test suite.

This command was not run in Phase 01. Docker was not installed.

## Health checks

- Compose backend image: HTTP GET `http://127.0.0.1:8000/api/v1/health` inside the container.
- Postgres: `pg_isready`.
- Redis: `redis-cli ping`.
- Android does not use these checks yet.

## Future deployment

A single host running Compose is the first production-shaped target. Put TLS in front of port 8000. Set `THANOS_APP_ENV=production`, which requires `THANOS_DATABASE_URL`. Keep `THANOS_LIVE_TRADING_ENABLED` unset or false; true will crash the process on purpose.

Do not deploy Kubernetes in the foundation phases.

Logs are JSON on stdout. Ship them with the platform's log driver when there is a host. No log vendor is configured here.

Backups are not configured. Add them before production data exists.

## CI

GitHub Actions workflow `CI` on push to `main`, pull requests, and manual dispatch. See `docs/TESTING_STRATEGY.md`.

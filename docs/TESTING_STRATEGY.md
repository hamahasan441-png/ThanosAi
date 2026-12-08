# Testing strategy

## Unit

- Backend: pytest in `backend/tests`. Covers settings, health, readiness, error shape, log redaction, Alembic head, AI contracts, secret scan, registry shape, and Android path presence.
- AI: contract tests construct objects. They do not open sockets.
- Android JVM: JUnit in `:domain` and `:core:network`. These were written and not executed in Phase 01.

## Integration

- Readiness against SQLite (`sqlite+pysqlite`) proves `ok` only after `SELECT 1`.
- Readiness against `127.0.0.1:1` proves `unavailable` without leaking the URL.
- Postgres via Compose is an integration test that was not run. Do not describe the SQLite test as a Postgres test.

## API

- `TestClient` calls `/api/v1/health`, `/api/v1/ready`, an unknown path, and an invalid query.
- OpenAPI is mounted at `/api/v1/openapi.json`. No contract snapshot test exists yet.

## UI

- Compose UI tests and emulator tests are not practical without a device or emulator. None were added. A screenshot test that is never run would be a false comfort.

## Security

- `scripts/check_secrets.py` on the tree, plus a temporary file that must fail the scan.
- Settings tests for the live-trading lock and production database requirement.
- Tests that provider configuration and verbose health do not carry a raw secret.

## Performance

No load test in Phase 01. Add one only when a route does real work.

## End to end

Not in Phase 01. A later e2e test must start the API and the Android client or a substitute HTTP client against a real health route, and it must assert `database` is not `ok` unless a database was started.

## Commands

```bash
ruff check backend ai scripts
cd backend && pytest -q
cd android && gradle :domain:test :core:network:test
cd android && gradle :app:assembleDebug
docker compose --env-file .env.example -f infrastructure/docker/compose.yaml config
```

Phase 01 executed the first two only.

## CI

`.github/workflows/ci.yml` runs lint and pytest, the secret and registry scripts, Compose config, Android JVM tests, and `assembleDebug`. A green badge is not claimed until a run completes. Failed required checks must be fixed or removed from the required set with a note in `KNOWN_ISSUES.md`. Leaving a permanently red required check is not allowed; nor is deleting the job to paint the board green.

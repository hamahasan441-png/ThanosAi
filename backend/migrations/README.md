# Migrations

Alembic reads `THANOS_DATABASE_URL` from the environment. It does not fall back
to a built-in database, and the application does not run migrations on startup.

Apply them only when a real database is configured:

```bash
cd backend
export THANOS_DATABASE_URL="postgresql+psycopg://thanos:change-me@localhost:5432/thanos"
alembic upgrade head
```

Phase 01 ships one revision, `0001_baseline`, which creates the operational
`schema_meta` table. It does not create user, conversation, order, or memory
tables.

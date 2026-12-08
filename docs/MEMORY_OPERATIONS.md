# Memory operations

Set `THANOS_MEMORY_URL` to a SQLAlchemy URL. Example for a local file:

`THANOS_MEMORY_URL=sqlite:////tmp/thanos-memory.db`

Do not point that file at a directory inside the git checkout. Postgres can use the same variable after `alembic upgrade` to `0002_memory`. That upgrade was not run here.

Health is `GET /api/v1/memory/health`. Keyword search does not need Qdrant. There is no embedding worker and no consolidation cron. `POST /memory/sweep?owner_id=` is manual.

Recovery of this phase is reverting the Phase 05 commit and deleting the SQLite file if one was created outside git. No Qdrant volume exists.

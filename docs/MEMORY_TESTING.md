# Memory testing

Executed from `backend` on Python 3.10 after this phase:

`pytest -q` → `78 passed, 2 warnings in 1.65s`

Ruff on `ai` and `backend`: `All checks passed`.

`backend/tests/test_phase05.py` covers isolation, secrets, sensitive rejection, duplicates, contradictions, validation evidence, working-memory expiry, embedding-space mismatch, cosine order, chunk retention, procedural trust, stale revisions, graph project boundaries, untrusted RAG wrapping, SQLite reopen, import downgrade, and the unconfigured HTTP path.

Not executed: Postgres `alembic upgrade`, Qdrant, a live embedding provider, a live chat provider, Gradle, Android assemble.

The two warnings are the existing FastAPI and Starlette deprecations. Assertions were not changed to hide them.

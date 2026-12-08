# Memory API

Base path `/api/v1/memory`. Unauthenticated, like the rest of v1.

- `GET /health` — configured or `not_configured`. `qdrant` and `graphiti` are `not_installed`.
- `POST /` — create. Secrets and sensitive rows are refused.
- `GET /` — list by `owner_id`, optional project and kind, limit and offset.
- `GET /{id}` — one row. Optional `current_revision` sets `stale`.
- `POST /search` — keyword, or cosine when `query_vector` and `vector_model` are sent.
- `POST /rag` — retrieval. Generation only when `generate=true`, and then only through the model gateway.
- `POST /{id}/archive`, `DELETE /{id}`, `POST /{id}/promote`, `POST /{id}/vectors`.
- `POST /edges`, `GET /graph`.
- `POST /sweep`, `POST /export`, `POST /import`, `GET /stats`.

Field names and error codes are covered by `backend/tests/test_phase05.py`.

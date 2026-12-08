# Memory data model

Tables are in `ai/memory/schema.py` and Alembic revision `0002_memory`. The migration was not applied to a Postgres server in this phase. SQLite tests call `create_all`.

A row keeps owner, optional project, namespace, kind, text, summary, trust, declared confidence and importance, status, verification, fact key, parent, source, retention, expiry, tags, validity window, source revision, evidence ids, and criteria.

Statuses used: `active`, `conflict`, `archived`, `expired`, `superseded`, `deleted`. Deleted text is cleared. The audit row remains.

Edges are `src_id`, `rel`, `dst_id`, confidence, optional evidence, valid_from, valid_to, current. Both ends must belong to the same owner and the same project.

Vectors store model id, dimension, and a JSON array. They are not embeddings produced by this repository.

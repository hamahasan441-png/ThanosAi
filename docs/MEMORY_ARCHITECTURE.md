# Memory architecture

Phase 05. Parent commit before this work: `f68f740`.

THANOS stores memory in SQL tables (`memories`, `memory_edges`, `memory_vectors`, `memory_audit`). The running store is whatever `THANOS_MEMORY_URL` points at. Tests use a SQLite file and reopen it. If the variable is unset, `GET /api/v1/memory/health` says `store=not_configured` and writes return HTTP 409.

Qdrant is not installed. Graphiti is not installed. Phase 03 has no embeddings endpoint, so the process does not generate vectors. A caller may store a vector only when it also sends the model id. A project cannot mix two model ids or two dimensions. Cosine search runs on those stored numbers. Without them, retrieval is keyword overlap and says `vector_not_used`.

Kinds: episodic, semantic, procedural, working, project, user, scientific, coding. Working memory requires `expires_at` and sweep expires it. Sweep does not promote anything and does not delete originals. Chunks keep the parent text. Deleting a parent that still has a chunk or an evidence reference returns HTTP 409.

`importance_source` is `declared`. This phase does not invent an importance score. Create accepts only `untested` or `under_investigation`. `validated` requires other active evidence and criteria. Import forces `trust=imported` and `verification=untested`.

There is no authentication. `owner_id` is a partition key, not an identity. `authenticated` is false.

Phase 06 browser and web research are not implemented.

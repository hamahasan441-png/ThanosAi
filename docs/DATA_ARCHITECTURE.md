# Data architecture

## Structured data

PostgreSQL 16 is the system of record when a deployment sets `THANOS_DATABASE_URL`. SQLAlchemy provides the engine. Alembic owns schema changes. Phase 01 creates only `schema_meta` in revision `0001_baseline`. There are no user, conversation, order, or candle tables.

The application does not migrate on startup. An operator runs `alembic upgrade head` after exporting the URL.

Development can point readiness at SQLite. SQLite is not the planned production store.

## Memory data

Not stored. Module 04's future split:

- short-term: process or Redis, with a TTL
- episodic and user-approved preferences: PostgreSQL
- semantic chunks: Qdrant payloads plus a PostgreSQL provenance row
- procedural: versioned documents, not silent overwrites

Export and deletion have to be designed with the first table that holds personal data. Phase 01 holds none.

## Vector data

Qdrant is the selected candidate and is not running. No collection name is reserved beyond the module note. Do not embed sample documents.

## Files and artifacts

No object store. Future artifacts (research reports, generated files, Android uploads) go to object storage with a recorded owner and a deletion path. The git repository is not that store.

## Cache and queues

Redis 7 is in Compose for later cache and job queues. No key is written by this code. The development server does not persist Redis (`--save` empty, appendonly no).

## Lifecycle

- Create: migrations only, applied by hand.
- Read: readiness `SELECT 1` when configured.
- Update and delete: no application path.
- Backup: not automated. Before any production database, take logical dumps and test a restore. Do not invent a backup that was not run.
- Secrets in URLs: not logged. Probe failures record the exception class name only.

## What is not data

Project Markdown (`PROJECT_MEMORY.md` and the registry) is engineering memory for people and agents. It is not the product memory engine.

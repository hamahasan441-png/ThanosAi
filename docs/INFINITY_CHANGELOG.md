# THANOS Infinity: changelog

The repository-wide changelog is `CHANGELOG.md`. This file lists Infinity changes only.

## Infinity M1–M8 — 2026-12-09 (CP-020)

### Added

- **`research/infinity/`:**
  - `hypothesis.py`
  - `information.py`
  - `mathlab.py`
  - `novelty.py`
  - `graph.py`
  - `meta.py`
  - `engine.py`
- **`/api/v1/infinity`:** 11 routes, all in the route policy.
- **Workflow and task:**
  - the workflow `infinity.cycle`;
  - the task `infinity.cycle.run` (capability `infinity`, permission `research_compute`, idempotent);
  - the event `infinity.cycle.finished`.
- **Settings:** `THANOS_INFINITY_CYCLE_SECONDS` (10–70, default 45) and `THANOS_INFINITY_MAX_ROWS` (1,000–200,000, default 20,000).
- **Knowledge store vocabulary:**
  - kinds: `research_question`, `equation`, `information_relation`, `method_run`, `contradiction`, `meta_experiment`;
  - relations: `contradicts`, `supports`, `replicates`, `similar_to`, `revises`.
- **Tests:** `backend/tests/test_infinity.py` (19 tests).
- **Docs:** `docs/INFINITY_*.md` (15 files).

### Changed

- `docs/PHASE14_API_SECURITY_MATRIX.md`: 333 policy entries.
- `docs/MODULE_REGISTRY.md` (Module 11), `docs/KNOWLEDGE_GRAPH.md` (pointer), and the recovery-set files.

### Not changed

- No migration and no new dependency.
- No Android change.
- Live trading stays hard-disabled.

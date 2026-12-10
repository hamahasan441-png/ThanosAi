# THANOS Infinity: changelog

The repository-wide changelog is `CHANGELOG.md`. This file lists Infinity changes only.

## Infinity M9 — 2026-12-09 (CP-021)

Scientific validation, adversarial verification and evidence integrity. No migration: every new artefact is an append-only, hash-verified record in the AMQI X knowledge store.

- **`research/infinity/`:** `finding.py` (re-test any stored finding on given rows), `sign.py`, `sensitivity.py`, `temporal.py`, `holdout.py`, `controls.py`, `calibration.py`, `reliability.py`, `verification.py`.
- **Changed:** `engine.py` (`state(window=…)`, per-input lookback and horizon metadata; cycles stop at the earliest active holdout), `meta.py` (verification performance per method; verification runs are excluded from discovery performance), `research/amqi_x/knowledge.py` (seven record kinds).
- **`/api/v1/infinity`:** 9 routes (verifications, reproduce, calibrations, holdouts); policies and matrix rows.
- **Workflows:** `infinity.verify` and `infinity.calibrate` (tasks `infinity.verify.run`, `infinity.calibration.run`), resumable stage by stage; events `infinity.verification.finished` and `infinity.calibration.finished`.
- **Setting:** `THANOS_INFINITY_VERIFY_STAGE_SECONDS` (5–70, default 45).
- **Tests:** `test_infinity_m9_science.py` (25), `test_infinity_m9_verification.py` (14, one on PostgreSQL), `test_infinity_m9_api.py` (4).
- **Real data:** BTC and ETH H1 extended to 2024-12-31 from Binance; holdouts Jul–Dec 2024; 16 CP-020 candidates verified.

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

# THANOS Infinity: security and governance

Infinity runs under the Phase 14 security model. `docs/SECURITY_POLICY.md` and `docs/PHASE14_SECURITY_ARCHITECTURE.md` are the canonical documents. This file records only what is specific to Infinity.

## Routes

The core `/api/v1/infinity` routes are listed below (the M12 Idea Lab routes are in `PHASE14_API_SECURITY_MATRIX.md`). All are in `backend/app/security/route_policy.py`. A route without an entry is refused, and the inventory test fails.

| Route | Auth | Permission | Kind | Audit |
| --- | --- | --- | --- | --- |
| `GET /infinity/status`, `/cycles`, `/questions`, `/hypotheses`, `/records/{id}`, `/search`, `/contradictions`, `/as-of`, `/meta/performance`, `/compute` (M13), `/templates` (M14) | authenticated | `research:read` | read | denials |
| `POST /infinity/cycles` | authenticated | `research:write` | write, heavy rate class | yes |
| `POST /infinity/meta/allocation` | authenticated | `research:write` | compute | yes |
| `POST /infinity/strategies` (M15) | authenticated | `research:write` | compute, heavy rate class | yes |
| `GET /infinity/strategies`, `/strategies/{dna_id}`, `/strategies/{dna_id}/package` (M15) | authenticated | `research:read` | read | denials |

The actor that starts a cycle is the authenticated principal. In disabled-auth development mode only, the actor is the loopback or trusted-network caller (`_trusted`).

## Boundaries enforced in code

- **No trading path.** `research/infinity` imports nothing from `research/trading`, the MT5 bridge or any broker (a test reads every file). Since M15, `strategy_dna.package` receives the Phase 13 contract module from the backend runtime, only to validate and fingerprint a package it returns; it registers, evaluates and trades nothing. A strategy cannot be promoted from Infinity.
- **Strategy invention (M15).** The M9 gate is code: invention needs an `equation` record with target `next_ret` whose latest M9 report says `robust_under_stress`, and every refusal is recorded. Candidates go through the existing Phase 08 ladder and stop at `adversarial_survived`; `paper_candidate` is a human action on `/discovery`, and live promotion is refused by `ResearchStore`. The package route is read-only. Registering it, the Phase 13 evaluation (the only reader of its holdout) and paper trading stay human actions under trading control. Live trading stays disabled. See `INFINITY_STRATEGY_DNA.md`.
- **No policy path.** Infinity cannot write to the route policy, RBAC, agent grants, the audit chain or security settings. Meta-research changes only search parameters that are registered as tunable. Validation parameters are protected (`MetaError`).
- **No provider.** No model is called. A future LLM assistant may propose questions, but calculations, validation and grading stay deterministic code.
- **Budgets.** A cycle has a wall-clock budget, a question-count budget and a row cap. The worker step timeout is 120 s. A retry repeats no work.
- **Compute (M13).** Per-principal quotas are checked when a cycle is admitted (429 on refusal), including cycles started from an approved Idea Lab proposal. Isolated jobs run only functions that a `research.*` module registers. Their child processes get no `THANOS_*` variable, key or token, and their results are loaded through an allowlist. This is resource containment, not a sandbox for untrusted code; see `INFINITY_COMPUTE.md`.
- **Templates (M14).** A template is static code in `research/infinity/templates.py`. The API validates template ids against that registry (422 otherwise), and a template runs as an ordinary cycle experiment, with no new privilege, file, network or provider access. `GET /infinity/templates` is read-only.
- **Immutability.** Records, lineage, trials and decisions cannot be updated or deleted. A contradiction adds a record and changes neither claim.

## Self-improvement (section 6)

**Not built.** Infinity has no code path that edits source code, configuration files, permissions or deployment.

The only versioned, reversible change it can make is to its own search parameters, through a measured meta-experiment, with rollback.

Section 6 asks for a code-change proposal pipeline: sandbox, benchmarks, regression gate and a human approval gate. That pipeline is future work. The rule in `AGENTS.md` stands: no self-modification of production code or security policy without review, tests, a version and a rollback.

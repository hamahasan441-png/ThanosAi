# THANOS Infinity: decisions

Each decision records the context, the choice and the reason. Newest last.

## D-001: build on the AMQI X knowledge store, no new tables

- **Context.** Section 7 asks for a knowledge graph with lineage, versioning and provenance. AMQI X already has append-only, hash-verified records, typed lineage, a trial ledger, decisions and a mirror to negative knowledge. Its `kind` and `relation` columns have no CHECK constraints.
- **Decision.** Add record kinds and relations in `KnowledgeStore`, and put the graph semantics in `research/infinity/graph.py`.
- **Reason.** One provenance model instead of two. No migration to apply or roll back. Earlier AMQI X records are already in the same graph.

## D-002: evidence levels stop at 2

- **Context.** The directive's text was cut off after "LEVEL 2 — INITIAL EXPERIMENT".
- **Decision.** Define levels 0–2 only and refuse higher levels. Express stronger evidence with the section-2 classifications.
- **Reason.** Inventing the missing levels would fabricate a standard the user did not write. Ask the user for the rest.

## D-003: the pipeline-level null for equation search

- **Context.** A search over many structures overfits its validation split. A per-coefficient test does not see the search.
- **Decision.** Repeat the *whole* search, with the same budget, on circularly shifted targets. The observed validation R² is ranked against those runs.
- **Reason.** It calibrates the selection step itself. In the tests, the planted equation passes and noise is rejected.

## D-004: the Gaussian-tail refinement of permutation p-values

- **Context.** With 99–199 permutations, the smallest p-value is 0.005–0.01. Benjamini–Hochberg over a family then rejects even a clear planted effect (q ≈ 0.06 at 6 tests).
- **Decision.** When no null run reaches the observed value and there are 30 or more null runs, refine the floor with the null's Gaussian tail, bounded to [1e-6, floor]. Every method description states this.
- **Reason.** It keeps the resolution floor from deciding the result, without inventing significance. When any null run reaches the observed value, the plain permutation p-value is used.

## D-005: cycle-wide multiple-testing control

- **Decision.** A candidate needs its own method's pass *and* q ≤ 0.05 under BH over every primary test in the cycle.
- **Reason.** Questions are generated automatically, so the family is the cycle, not the question.

## D-006: a cycle is one worker call; the agenda continues by skipping explored questions

- **Context.** The established worker pattern bounds a step call to 120 s.
- **Decision.** One cycle per call, with a question-start budget of 10–70 s. Questions already asked are skipped next time.
- **Reason.** Retries and repeated cycles cannot duplicate work, and no extra state table is needed. The cost is that GP questions must fit the budget, so cycles run GP with `gp_seconds=1.0`.

## D-007: meta-research may tune search parameters only

- **Decision.** Validation thresholds (alpha, null-run counts, sign agreement, splits) are protected. A candidate is adopted only when it does no worse on calibration with planted truth. Every adoption is a new version, and rollback adds a version.
- **Reason.** Self-improvement must not be able to lower the standard it is judged by (sections 5 and 6).

## D-008: "novel" means novel to this store

- **Decision.** Novelty is assessed against the archive in this knowledge store only, and every novelty block says so.
- **Reason.** No literature search exists. Claiming novelty to science would be unsupported.

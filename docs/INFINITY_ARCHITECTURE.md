# THANOS Infinity: architecture

THANOS Infinity is the scientific-discovery layer of THANOS AI. It sits on the research stack built in Phases 08–14 and does not replace any of it. This file describes what exists in the code today. Planned parts are listed in `docs/INFINITY_MASTER_PLAN.md`, and none of them is described here as present.

## Layers

```mermaid
flowchart TB
  subgraph Data["Data (Phase 08 / 11)"]
    DS["DatasetStore<br/>versioned bars + quality"]
    ACQ["Acquisition<br/>Binance, Dukascopy"]
  end
  subgraph Store["Knowledge substrate (Phase 12)"]
    KS["KnowledgeStore<br/>append-only records, lineage,<br/>trials, decisions"]
    NEG["Phase 08 negative knowledge"]
  end
  subgraph Infinity["research/infinity"]
    HY["hypothesis.py<br/>18-field spec, levels 0–2,<br/>classifications, priority, Bayes bound"]
    INF["information.py<br/>MI, TE, shift nulls, BH"]
    ML["mathlab.py<br/>dimensions, STLSQ, GP,<br/>pipeline null, replication"]
    NOV["novelty.py<br/>syntax, structure, behaviour"]
    GR["graph.py<br/>epistemic status, claims,<br/>contradictions, search, as-of"]
    META["meta.py<br/>method registry, performance,<br/>allocation, meta-experiments"]
    ENG["engine.py<br/>bounded discovery cycle"]
  end
  subgraph Run["Execution (Phase 10)"]
    WF["workflow infinity.cycle<br/>task infinity.cycle.run"]
    API["/api/v1/infinity<br/>11 routes, Phase 14 policy"]
  end
  ACQ --> DS --> ENG
  ENG --> HY & INF & ML & NOV
  ENG --> GR --> KS
  ENG --> META --> KS
  KS --> NEG
  API --> WF --> ENG
  API --> GR & META
```

## Modules

| File | Responsibility | Depends on |
| --- | --- | --- |
| `research/infinity/hypothesis.py` | The 18-field hypothesis contract, evidence levels 0–2, the ten discovery classifications, priority scoring, budgeted selection, question generation, and the Sellke–Bayarri–Berger bound on belief | standard library |
| `research/infinity/information.py` | Mutual information and transfer entropy (plug-in estimator with the Miller–Madow correction), circular-shift nulls, Benjamini–Hochberg control, and one re-test on a later split | `research.discovery.stats` |
| `research/infinity/mathlab.py` | Physical dimensions, sparse model discovery (STLSQ), genetic programming (M22: Pareto front, PySR-score selection, constant refinement), the pipeline-level null control, coefficient stability, and fixed-structure replication | NumPy |
| `research/infinity/novelty.py` | Canonical forms, operator skeletons, behavioural similarity, and an archive of previous results | `mathlab` |
| `research/infinity/graph.py` | The knowledge graph over the AMQI X store: epistemic statuses, claim keys, contradiction records, neighbourhood, search, as-of views | `research.amqi_x.knowledge` |
| `research/infinity/meta.py` | Method registry, run records, performance posteriors, the allocation recommendation, meta-experiments with protected parameters, and rollback | `research.amqi_x.knowledge` |
| `research/infinity/engine.py` | One bounded discovery cycle, from questions to records | all of the above, `research.discovery.features` |
| `research/infinity/program.py` | M25: research programmes over one live feed (rounds: research, pre-registration, forward holdout, verification), as append-only `research_program` and `program_event` records; the runtime supplies the feed, cycle, verifier and quota hooks | `holdout`, `knowledge` (records); hooks from `backend/app/services/infinity_runtime.py` |
| `research/infinity/template_verify.py` | M22: verification of template `model_test` records (integrity, reproduction, placebo, forward holdout) with M9's step protocol and holdout registry; M23 adds the flow and breaks holdout tests | `templates`, `physics`, `holdout`, `verification`, `graph`, `meta` |
| `research/quant/microstructure.py` | M23: signed flow, Kyle's λ with HAC errors, Amihud, Roll and Corwin–Schultz against the measured spread, VPIN; used by the Kyle template and `POST /quant/microstructure` | NumPy |
| `research/intelligence/regimes.py` (M23 part) | PELT, BOCPD and `timeline()`; the drift-regime template and `POST /intelligence/regimes/timeline` use it. The `structural_break` question kind asks the drift-regime template | NumPy |
| `research/trading/replay.py` | M24: tick replay of a Phase 08 rule on the stored Dukascopy quotes (rebuild check, quote-by-quote fills, paged frames), measured costs, and the replay store; `/quant/replays` and `/quant/costs`. Outside Infinity: Infinity code does not import `research.trading` | `research.quant`, `research.discovery`, `research.trading.simulator` |
| `research/discovery/series.py` | M24: causal per-bar series (flow imbalance, rolling permutation entropy, rolling DFA exponent) for the Phase 08 `series` condition; Strategy DNA context filters use them | NumPy |
| `backend/app/services/infinity_runtime.py` | Wiring and the `infinity.cycle` workflow | AMQI X runtime |
| `backend/app/api/v1/infinity.py` | HTTP API | runtime, graph, meta |
| `ai/workflows/adapters.py` (`infinity.cycle.run`) | Runs a cycle in the worker | runtime |

## Persistence

Infinity adds no tables and no migration. It writes to the AMQI X tables, which Alembic `0007_amqi` creates on PostgreSQL. The `kind` and `relation` columns are free strings without CHECK constraints, so the new kinds need no schema change. The new kinds are `research_question`, `equation`, `information_relation`, `method_run`, `contradiction` and `meta_experiment`. The new relations are `contradicts`, `supports`, `replicates`, `similar_to` and `revises`. The vocabulary is enforced in `KnowledgeStore` (`KINDS`, `LINEAGE_RELATIONS`).

Records are immutable: SQLAlchemy listeners refuse UPDATE and DELETE. Each record carries a SHA-256 hash of its body, which `KnowledgeStore.verify` checks. A record is idempotent on (kind, configuration hash), so a retried cycle writes nothing twice.

## Execution and budgets

- A cycle is one call of the worker task `infinity.cycle.run`, inside the 120-second workflow step timeout.
- A cycle starts a question only while `THANOS_INFINITY_CYCLE_SECONDS` (10–70 s, default 45) remains. A question that has started runs to completion.
- Questions are selected under a cost budget and a count budget (`hypothesis.select`).
- A question that was already asked is skipped. The next cycle therefore continues the agenda rather than repeating it, and a retry after a timeout does not duplicate work.
- Only the most recent `THANOS_INFINITY_MAX_ROWS` bars of each dataset are used.
- Everything runs on the CPU with NumPy. Nothing assumes a GPU.

Since M15 (`docs/INFINITY_STRATEGY_DNA.md`), a finding that M9 judged `robust_under_stress` with a `next_ret` target can seed strategy invention: a pre-declared grid of at most 36 Phase 08 rules built on the frozen equation (a `finding` condition), through the Phase 08 backtest, validation and adversarial ladder, recorded as a `strategy_dna` record. It runs as the workflow `infinity.strategy` and stops at `adversarial_survived`.

Since M14 (`docs/INFINITY_TEMPLATES.md`), a cycle can also ask `template` questions: models from physics, control and game theory, fixed in advance with their predicted sign, tested with a placebo in the same BH family.

Since M13 (`docs/INFINITY_COMPUTE.md`), a cycle can run its experiments as isolated child processes, in parallel. Each child has memory, CPU, wall-clock and output limits and a stripped environment. A worker's pool caps the processes and the memory requested. Admission quotas per principal limit active cycles and the CPU seconds charged in 24 hours. The Phase 10 queue still distributes whole cycles across workers. Not built: GPU jobs, kernel-level isolation (namespaces, cgroups, seccomp), and a scheduler that places jobs by a worker's free capacity.

## What it does not touch

Infinity has no code path to:

- orders, broker accounts, the MT5 bridge, paper trading or Phase 13 registration and evaluation (M15 builds a package and returns it; a human submits it);
- security policy, RBAC, agent grants or the route policy;
- model providers.

`meta.py` can change only the search parameters registered as tunable. The validation parameters are protected and refused. See `docs/INFINITY_SECURITY_GOVERNANCE.md`.

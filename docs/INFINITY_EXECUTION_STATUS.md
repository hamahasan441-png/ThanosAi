# THANOS Infinity: execution status

## Checkpoint CP-020 (first Infinity milestone)

- **Branch.** `ccr-f4dff11e-himdw7`. The base is `bacfbd8` (Phase 14, CP-019). The Infinity commit sits on top; its SHA is in `git log`. Draft PR #31 carries this branch.
- **Working tree.** Clean after the commit.
- **Directive.** "THANOS ∞", received truncated inside section 12. The rest has been requested from the user.

## Milestones

See `INFINITY_MASTER_PLAN.md`. M1–M8 are done. M9–M16 are not started. M17 is blocked on the missing text.

## Capabilities added

| Capability | Code | Tests |
| --- | --- | --- |
| The 18-field hypothesis contract, levels 0–2, classifications, priority, budgeted selection, Bayes bound | `research/infinity/hypothesis.py` | 3 |
| MI and transfer entropy with shift nulls, BH, a later-split re-test | `research/infinity/information.py` | 2 (planted lag-1 link found; noise rejected) |
| Dimensions, STLSQ, GP, pipeline null, stability, replication | `research/infinity/mathlab.py` | 4 (planted `0.8ab − 0.5c` found by both searches; noise rejected; dimension rules; replication on new data and on noise) |
| Novelty: syntax, structure, behaviour | `research/infinity/novelty.py` | 1 |
| Knowledge graph: epistemic status, contradictions, neighbourhood, search, as-of | `research/infinity/graph.py` | 2 |
| Meta-research: registry, performance, allocation, meta-experiments, rollback, protected parameters | `research/infinity/meta.py` | 3 |
| Bounded discovery cycle | `research/infinity/engine.py` | 2 (GARCH-like synthetic series with a planted volatility link; the second cycle does not repeat) |
| API (11 routes) and the worker task `infinity.cycle.run` | `backend/app/api/v1/infinity.py`, `backend/app/services/infinity_runtime.py`, `ai/workflows/adapters.py` | 2 (not configured; a cycle through the real worker, with trusted and untrusted callers) |

**Files changed:**

- `research/amqi_x/knowledge.py`: kinds and relations;
- `ai/workflows/events.py`: `infinity.cycle.finished`;
- `backend/app/security/route_policy.py`: 11 entries;
- settings (`THANOS_INFINITY_CYCLE_SECONDS`, `THANOS_INFINITY_MAX_ROWS`), `.env.example`, `main.py`, `router.py`, `workflow_runtime.py`;
- the docs listed in `INFINITY_CHANGELOG.md`.

## Tests executed

| Command | Result |
| --- | --- |
| `ruff check backend ai scripts research` | `All checks passed!` |
| `cd backend && pytest -q tests/test_infinity.py` | `19 passed` |
| `THANOS_TEST_POSTGRES_URL=postgresql+psycopg://thanos@127.0.0.1:55432/wftest pytest -q` (in `backend/`) | `460 passed, 1 skipped, 1 warning in 273.32s (0:04:33)` |
| `python scripts/check_module_registry.py` | `module registry ok: 15 modules` |
| Android Gradle | NOT RUN: no Android file changed |

## Real-data run (2026-12-09)

**Setup.** Two cycles, each `CycleConfig(max_seconds=1800, max_questions=12, permutations=199, gp_seconds=2.0, seed=0)`, on a fresh SQLite knowledge store with a Phase 08 negative-knowledge store. The datasets and their versions are in `INFINITY_DATA_PROVENANCE.md`.

| Home dataset | Replicated on | Questions | Candidates | Statistically interesting | Reproduced (same source) | Independently validated (Dukascopy) | Inconclusive | Rejected | Negative controls passing | Seconds |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| BTCUSDT H1 | ETHUSDT H1, EURUSD M1 | 8 | 103 | 60 | 54 | 57 | 11 | 32 | 0 of 12 | 120.8 |
| ETHUSDT H1 | BTCUSDT H1, EURUSD M1 | 8 | 103 | 58 | 57 | 54 | 12 | 33 | 0 of 12 | 114.4 |

**Graph after both cycles:** 697 records.

- **By kind:**
  - 16 questions;
  - 182 hypotheses;
  - 14 equations;
  - 168 relations;
  - 236 replications;
  - 24 rejected findings, which are negative controls and searches that found no model;
  - 33 contradictions;
  - 22 method runs;
  - 2 reports.
- **By epistemic status:** 434 observations, 141 hypotheses, 106 rejected claims, 16 unknown. None is `fact`.

### What the results say, and what they do not

1. **Magnitude is predictable; this is volatility clustering, which is well known.**
   - `next_range = a + b·(absret + rv20)`, found by GP on BTC, has a test R² of 0.313. With the structure fixed and only the coefficients refitted, it reached a test R² of 0.307 on ETH and 0.358 on EURUSD M1, each p ≤ 1e-6 against its fixed-structure null.
   - `next_absret = a + b·(absret + atr14/close)` has a test R² of 0.156 on BTC, 0.164 on ETH and 0.197 on EURUSD.
   - These are *positive controls on real data*: the engine finds a known effect and replicates it across assets and sources. They are not new science.
2. **The one-step change in range mean-reverts.**
   - `dlog_range = 0.384 − 0.642·range/atr14 + 0.241·volume/vol20` (sparse, BTC, test R² 0.211) replicated on ETH (0.240) and was **rejected** on EURUSD M1.
   - The engine recorded this as a contradiction across scopes and did not overwrite either claim.
3. **No linear return predictability was found.**
   - All four `next_ret` equations were rejected. Their test R² ranged from −0.028 to −0.0006.
4. **Direction has tiny, unsigned dependence.**
   - `logret_t` and `next_up` share about 0.003–0.004 nats of mutual information. That survived on BTC and on ETH and "replicated" on the other datasets.
   - MI and TE are *unsigned*, so a replication says only that the dependence exists, not that its sign is the same. On EURUSD M1, short-horizon returns are commonly negatively autocorrelated (bid–ask bounce), so the BTC/ETH and EURUSD effects may have opposite signs.
   - No sign test, cost model or backtest was applied. **Nothing here is tradable or economically relevant.**
5. **The `next_ret` relations measure magnitude.** Relations between `range_rel`, `atr_rel` or `rv20` and `next_ret` (MI ≈ 0.02–0.05 nats) mostly reflect dependence in the size of next-bar returns, as each record notes.
6. **Contradictions.** 33 were recorded:
   - 32 are across scopes, mostly H1 crypto against M1 FX;
   - 1 is within the same scope.

   All claims involved are kept.
7. **Meta-research, after 2 cycles.** Each figure is a reproduction-rate posterior mean, with its 90% interval:

   | Method | Reproduced / candidates | Posterior mean | 90% interval |
   | --- | --- | --- | --- |
   | Information scan | 109 / 192 | 0.567 | 0.509–0.625 |
   | Sparse | 4 / 8 | 0.50 | 0.25–0.75 |
   | GP | 4 / 6 | 0.625 | 0.34–0.87 |

   Two cycles are too few to prefer one method over another.

## Failures and blockers

- No test failed.
- **Blocked by the directive text:** levels above 2 and the rest of section 12.
- **Not run:**
  - Infinity on PostgreSQL. It uses the AMQI X tables from `0007_amqi`, but no Infinity record was written to PostgreSQL in this session.
  - Android.
  - Docker Compose.

## Next actions

See `INFINITY_NEXT_ACTIONS.md`.

## Resume instructions

1. Read `AGENTS.md`, `PROJECT_MEMORY.md` (the THANOS Infinity rules), `INFINITY_MASTER_PLAN.md` and this file.
2. To reproduce the real-data numbers:
   1. load the three dataset versions;
   2. run `research.infinity.engine.run_cycle` twice on an empty `KnowledgeStore`: BTC home with ETH and EURUSD, then ETH home with BTC and EURUSD;
   3. use the configuration above.

   GP is bounded by wall-clock time, so GP rows can differ on other hardware.
3. Continue with M9: the section-12 verification suite for Infinity candidates. Start with a sign test for unsigned relations, sensitivity to bins and lags, and purged CV.

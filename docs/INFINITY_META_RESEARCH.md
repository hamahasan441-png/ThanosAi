# THANOS Infinity: meta-research

`research/infinity/meta.py` records how the discovery methods perform and recommends how to spend the next budget. Everything it does is versioned, measured against a baseline, and reversible.

## Method registry

There are three methods. Each has a version, a family, its tunable parameters and its protected parameters.

| Method | Tunable | Protected |
| --- | --- | --- |
| `information_scan` | `bins`, `lags` | `alpha`, `permutations`, `split` |
| `sparse_regression` | `thresholds` | `alpha`, `null_runs`, `min_sign_agreement`, `splits` |
| `genetic_programming` | `population`, `generations`, `max_depth`, `parsimony` | `alpha`, `null_runs`, `min_sign_agreement`, `splits` |

The protected parameters are the validation standard. A meta-experiment that tries to change one is refused (`MetaError`), so meta-research cannot loosen the bar that results are judged by.

## Run records

After each question, a cycle writes a `method_run` record. It holds:

- the candidates, survivors and reproductions;
- the seconds spent;
- the parameters used;
- lineage to the question.

## Performance

`performance()` aggregates the run records per method. It reports:

- the reproduction rate (reproduced / candidates) with a Beta(1, 1) posterior mean and a 90% interval;
- the seconds per reproduced result.

## Allocation (a recommendation)

`allocate(budget)` proposes how to split the next budget across methods:

- It uses Thompson sampling on reproduction probability per second.
- Every method keeps a 10% floor, so that none is starved of evidence.
- The proposal is stored as a decision (`meta_allocation`) next to the equal-split baseline.

**It does not change anything.** Nothing applies it automatically; `engine.run_cycle` does not read it.

## Meta-experiments

`experiment(method, candidate, evaluate)` compares a candidate parameter set with the active version on one calibration suite. The suite has planted truth, so power and the false-positive rate are known.

The candidate is adopted only when all of the following hold:

- its power is not lower than the baseline's;
- its false-positive rate does not rise by more than the stated tolerance (default 0);
- it is better on power or faster.

Every outcome is a `meta_experiment` record. It holds:

- the baseline's numbers and the candidate's numbers;
- the decision;
- the new version and the previous parameters.

`active(method)` returns the newest adopted version, otherwise the registry defaults. The engine uses it for every cycle (`params` in `run_cycle`).

`rollback(method, reason)` restores the previous parameters as a *new* version, linked to the old one with `revises`. History is not rewritten.

## Not built

- **A calibration suite that runs from the API.** `experiment` takes an `evaluate` callable. The tests pass planted-truth evaluators. No HTTP route starts a meta-experiment.
- **Meta-hypotheses about research itself**, such as "GP finds more reproducible equations on H1 than on M1". Records exist to answer them, but no question generator asks them.
- **Budget optimization across cycles beyond the recommendation.**

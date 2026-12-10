# THANOS Infinity: discovery engine

Section 2 of the directive lists twenty discovery methods. This table states, for each one, what exists in the repository. "Infinity" means `research/infinity`. Where a capability exists only in an earlier phase, its module is named; it is not yet called from an Infinity cycle.

| # | Method | State | Where |
| --- | --- | --- | --- |
| 1 | Novelty search | Partial: novelty is *measured* (syntax, structure, behaviour). No search uses novelty as its objective | `novelty.py` |
| 2 | Open-ended discovery | Partial: questions come from templates over the data catalogue, with an explored set and a budget | `hypothesis.generate_questions`, `engine.run_cycle` |
| 3 | Unsupervised learning | Earlier phase only: motif and genome clustering | `research/amqi_x/motifs.py`, `genome.py` |
| 4 | Symbolic regression | Implemented: dimension-checked GP with linear scaling, a pipeline null and replication | `mathlab.gp_search`, `discover` |
| 5 | Genetic programming | Implemented, as in 4 | `mathlab.py` |
| 6 | Evolutionary search | Implemented for expressions (GP) and, earlier, for strategy genomes | `mathlab.py`; `research/amqi_x/evolution.py` |
| 7 | Causal discovery | Partial: transfer entropy is predictive (Granger-type) dependence, not causation. The AMQI X causal ladder exists but is not connected | `information.py`; `research/amqi_x/causal_ladder.py` |
| 8 | Information-theoretic discovery | Implemented: MI and TE with shift nulls, BH and a later-split re-test | `information.py` |
| 9 | Bayesian hypothesis updating | Implemented as an *upper bound* (Sellke–Bayarri–Berger). No full Bayesian model comparison | `hypothesis.posterior_upper_bound` |
| 10 | Nonlinear relationships | Implemented: MI captures any dependence; GP fits nonlinear forms | `information.py`, `mathlab.py` |
| 11 | Regime discovery | Implemented since M10: question kind `regime` (does the regime label carry information; is a relation regime-specific, against a circular shift of the labels). Rule-based and HMM regimes, fitted causally | `features.py`, `engine.py`; engines in `research/intelligence/regimes.py` |
| 12 | Structural breaks | Earlier phase only: CUSUM change points exist but are not an Infinity question kind | `research/intelligence/regimes.py`, `research/amqi_x/anomalies.py` |
| 13 | Anomaly discovery | Implemented since M10: question kind `anomaly` (robust z-scores and an isolation-forest score as sources; magnitude only unless the sign stage establishes a direction) | `features.py`; engines in `research/amqi_x/anomalies.py` |
| 14 | Cross-asset relationships | Implemented since M10: question kind `cross_asset` (another instrument's state at the close of bar t about the home target), aligned by shared open time, with a clock check and a beyond-own gate against common shocks. One partner per finding | `features.py`, `engine.py`, `verification.py` |
| 15 | Temporal patterns | Earlier phase only | `research/amqi_x/motifs.py`, `grammar.py` |
| 16 | Mathematical feature discovery | Partial: the sparse library builds products and ratios of admissible dimension. Features are not yet proposed from GP subtrees | `mathlab.library` |
| 17 | Counterfactual research | Earlier phase only: the historical time machine | `research/amqi_x/time_machine.py` |
| 18 | Automated experiment design | Partial: the design is fixed per question kind; only selection and budget are automatic | `engine.py` |
| 19 | Multi-objective discovery | Earlier phase only, for strategy candidates | `research/amqi_x/evolution.py` |
| 20 | Similarity and novelty evaluation | Implemented: graph token search, Jaccard similarity, the novelty archive and duplicate detection | `graph.py`, `novelty.py` |

## Classifications (section 2)

Every candidate a cycle produces ends with one or more of these classifications:

| Classification | Assigned when |
| --- | --- |
| `newly_generated` | Always, when the candidate is created |
| `syntactically_novel` | Its canonical form is not in the archive (commutative arguments sorted, constants dropped) |
| `structurally_novel` | Its operator skeleton is not in the archive |
| `statistically_interesting` | It passes its method's validation **and** cycle-wide BH, and no negative control in the cycle passed |
| `reproduced` | Confirmed on another instrument from the same data source |
| `independently_validated` | Confirmed on a dataset from a different source |
| `robust_under_stress` | **Never assigned by a cycle.** No stress suite runs on Infinity candidates |
| `economically_relevant` | **Never assigned by a cycle.** No cost model or backtest is applied |
| `rejected` | Failed its method's validation |
| `inconclusive` | Passed some checks but not all, or a negative control passed |

A behavioural duplicate loses its novelty classifications: its output correlates at 0.98 or more with an archived result. "Novel" means new to this knowledge store, not new to science; no literature search is made. The words "breakthrough" or "discovery" are not used as a classification, and a test asserts that no stored hypothesis contains "breakthrough".

## Data the engine uses

`engine.state` builds causal variables from stored bars. Each is known at the close of bar t, carries units, and its definition is stored with every equation:

- `close`, `range`, `atr14`: price;
- `volume`, `vol20`: volume;
- `logret`, `absret`, `rv20`, `er20`: dimensionless.

The information scan uses dimensionless state features: `logret`, `absret`, `rv20`, `er20`, `range_rel`, `atr_rel` and `volume_rel`.

The targets are forward labels, never inputs:

- `next_range`: the next bar's range over the current close;
- `next_ret` and `next_absret`;
- `next_up`: direction only;
- `dlog_range`: the one-step change in log range.

Mutual information with `next_ret` does not separate direction from magnitude. Records on that target carry that note; `next_up` tests direction.

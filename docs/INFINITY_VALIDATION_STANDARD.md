# THANOS Infinity: validation standard

A result earns a positive classification only by passing every applicable rule below. The rules are enforced in code; the functions are named. Meta-research cannot change the protected thresholds (see `INFINITY_META_RESEARCH.md`).

## Data

- Only stored, versioned datasets are used (`DatasetStore`, with a quality assessment). A dataset that was not accepted is refused by the API.
- Features are causal: each is computed from bars up to and including t. Targets are forward labels and never inputs. A test asserts that the last row has no label.
- Synthetic series can never be graded above `experimental`. The `KnowledgeStore` enforces this.

## Splits

- Information scans use the first 60% as training (bins and tests) and re-test survivors on the remaining 40%.
- Equations use 60/20/20 train/validation/test. The structure is chosen on train and validation. The test split is read once, after selection.
- Replication uses the other dataset's last 40% after fitting on its first 60%.

## Statistics

| Rule | Threshold | Function |
| --- | --- | --- |
| Shift null for MI/TE | p ≤ α = 0.05, minimum shift n/10 | `information.shift_null` |
| Scan-level FDR | BH q ≤ 0.05 | `information.scan` |
| Later-split confirmation | p ≤ 0.05 | `information.scan` |
| Pipeline null for equations | the whole search on shifted targets; p ≤ 0.05 | `mathlab.discover` |
| Out-of-sample improvement | test R² > 0 against the training mean | `mathlab.discover` |
| Stability | coefficient signs agree on 4 training blocks | `mathlab._stability` |
| Dimensions | every sum adds like dimensions; log and tanh take dimensionless inputs; result in target units | `mathlab.tree_dim`, `library` |
| Cycle-wide FDR | BH over all primary tests of the cycle, q ≤ 0.05 | `engine.run_cycle` |
| Negative control | no placebo may pass, otherwise every positive in the cycle becomes `inconclusive` | `engine.run_cycle` |
| Replication | fixed structure or relation; p ≤ 0.05 against its own null; same signs | `mathlab.replicate`, `engine.replicate_relation` |

**p-value resolution.** A permutation p is at least 1/(1+runs). When no null run reaches the observed value and there are 30 or more null runs, the floor is refined with the Gaussian tail of the null. The refined p is never below 1e-6 and never above the floor. This is stated in each result's method description.

## Belief and language

- The posterior is the Sellke–Bayarri–Berger **upper bound** from a stated prior.
- A cycle never assigns `robust_under_stress` or `economically_relevant`.
- No record is called a breakthrough, and no statistical result is stored as a `fact`.
- A fitted equation is stored with its failure conditions: regime change, extrapolation, and the in-sample choice of target. It is never described as a law.

## What this standard does not yet include

These are section-12 items. AMQI X applies some of them to strategy candidates; they are not yet applied to Infinity candidates:

- adversarial review;
- a leakage audit beyond causal construction;
- sensitivity to bins, lags and windows;
- alternative explanations;
- purged cross-validation with embargo;
- an untouched final holdout.

Evidence levels above 2 are not defined, because the directive was truncated there.

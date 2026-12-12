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

## M9: verification of a finding

M9 adds a second, stricter gate. It is applied to one stored candidate at a time (`research/infinity/verification.py`). It never changes the candidate record. Every stage writes its own immutable `verification_stage` record, and the verdict is a new `verification_report` plus a `validation_evidence` claim in the knowledge graph. Stages run in this order; a resumed run continues at the first stage without a record.

| Stage | Rule | Function |
| --- | --- | --- |
| integrity | no duplicate or unordered timestamps, no non-finite or non-positive prices, consistent OHLC; candidate record hash verifies; a substituted dataset version must contain the candidate's version as an exact prefix | `controls.integrity`, `Verifier._integrity` |
| leakage | every `state()` input recomputed on 6 truncated copies must equal the full-sample value; no input may correlate ≥ 0.999 with a forward target; the purged folds must build | `temporal.audit`, `temporal.folds` |
| sign | see "Direction" below | `sign.verify_sign`, `sign.consistency` |
| sensitivity | the pre-declared grid below; `stable` needs ≥ 80% of computed variants supported at BH q ≤ 0.05 with the base sign | `sensitivity.analyse`, `sensitivity.classify` |
| purged CV | purged K-fold (k = 5) and an expanding walk-forward; purge and embargo ≥ target horizon + largest input lookback (+ TE lag); bin edges, BH feature selection, sparse re-selection and the fit all use training rows only; Fisher-combined p ≤ 0.05 and ≥ 60% positive folds (relations) or ≥ 60% re-selection and same signs (equations), in both schemes | `temporal.purged_cv` |
| reliability | stationary block-bootstrap CI of the finding's own effect (MI in nats for a relation, test R² for an equation) lies above its null level; power at the observed effect ≥ 0.8; effective sample ≥ the rows needed and ≥ 200 | `reliability.*`, `Verifier._reliability` |
| adversarial | circular-shift placebo, shuffled target and a 50-bar time shift on the finding's own data; each control fails at p ≤ α/3 (Bonferroni over the three) | `controls.candidate_checks` |
| holdout | one evaluation per configuration on a registered, untouched holdout; supported at p ≤ 0.05 | `holdout.HoldoutRegistry.evaluate` |

### Direction

A magnitude relationship never becomes a directional signal.

- Targets that measure magnitude (`next_absret`, `next_range`, `dlog_range`) are `not_applicable` for direction and `magnitude_only` by construction.
- For `next_ret` and `next_up`, a direction is claimed only when the rank correlation is significant against a shift null, its block-bootstrap CI excludes zero and has the fit-region sign, **and** the sign is confirmed beyond magnitude: either the hit rate differs from 0.5 (binomial) or the feature carries information about the sign of the return conditional on its magnitude decile (conditional MI against a shift null).
- `zero` is claimed when the CI lies inside ±0.02; otherwise `undetermined`.
- A negative relation from `logret` is flagged as possible bid-ask bounce when Roll's autocovariance of price changes, the robust lag-1 test of returns, or the lag-1 autocorrelation of the *signs* of price changes is negative and significant. The sign test catches reversal concentrated in small moves, which the variance-weighted tests miss. A flagged direction is never graded above `supported_not_robust`.
- Direction is tested on the home dataset, every replication dataset and the next coarser timeframe. Disagreement is reported as `contradictory` and stored as a contradiction record with both sides; it is never averaged away. A replication that reproduces only unsigned dependence is `rejected_directional`.

### Sensitivity grid

binning (uniform vs quantile), bins (4/6/8/10), lag (1/2/3/5), rolling window (10/40), transform (rank, signed log, winsorised), volatility normalisation by rv20, coarser sampling (up to two timeframes with ≥ 1,500 rows), UTC session halves, missing data (2% and 5% in 24-bar blocks), outliers (trim or winsorise the top 1% of |return|). Classes: `stable` ≥ 0.8, `parameter_dependent` 0.4–0.8, `fragile` < 0.4 with a passing base, `failed` (base fails), `inconclusive` (< 60% of variants computable). A finding that passes in one configuration only is `fragile` and cannot be graded above `inconclusive`.

### Verdicts

| Verdict | When | Evidence grade |
| --- | --- | --- |
| `robust_under_stress` | every applicable stage passed, sensitivity `stable`, no bounce flag on a direction | `robust_under_adversarial_testing` (synthetic: `experimental`) |
| `supported_not_robust` | integrity and leakage passed, the holdout (if evaluated) passed, the direction (if claimed) is established and sensitivity is `stable`, but purged CV, reliability or the adversarial controls failed, or the direction carries a bounce flag | `out_of_sample_validated` |
| `fragile` | as above, but sensitivity `fragile` or `parameter_dependent` | `inconclusive` |
| `inconclusive` | a direction was claimed but not established (and not magnitude-only), or fewer than 60% of sensitivity variants were computable | `inconclusive` |
| `rejected_directional` | a directional claim that holds only as magnitude dependence | `rejected` |
| `rejected` | integrity or leakage failed, the base test fails on the research region, or the untouched holdout rejected it | `rejected` |

`economically_relevant` is never assigned; Phase 13 eligibility owns it. Ranking uses evidence only: `reliability.evidence_score` refuses profit, PnL, Sharpe or return inputs.

### Template records (M22)

M9 verifies equations and information relations only. A template `model_test` record (M14, M21) goes to the template verifier (`research/infinity/template_verify.py`). It has four stages: integrity, reproduction, placebo, and the claim once on a forward holdout through the same registry, with thresholds, sides and coefficients fixed from the research result. The holdout is not read when an earlier stage failed.

| Verdict | When | Evidence grade |
| --- | --- | --- |
| `out_of_sample_supported` | every stage passed | `out_of_sample_validated` (synthetic: `experimental`) |
| `rejected` | integrity, reproduction or the placebo failed, or the holdout rejected the claim | `rejected` |
| `inconclusive` | no usable holdout: none active, too few rows, or the budget spent | `inconclusive` |

It never assigns `robust_under_stress` or `economically_relevant`: there is no stress suite and no cost model for template records. See `INFINITY_TEMPLATES.md` ("M22").

M23 adds two holdout tests. **Flow** (Kyle's λ): the research intercept, λ and flow scale are applied to the holdout flow, and the R² is scored against circular shifts of that flow. **Breaks** (drift regimes): the research PELT penalty and AR(1) coefficient are applied to the holdout's standardised returns against block sign-flips. In both, nothing is refitted on the holdout. See `INFINITY_TEMPLATES.md` ("M23").

### Holdout protocol

- Registration binds dataset id, version and content hash, the start time and a configuration budget (1–25, default 5). It is refused when any Infinity record on that instrument and timeframe already read bars at or after the start.
- Every evaluation is an immutable `holdout_access` record and a row in the AMQI X holdout register. An identical query is served from its stored record; a configuration beyond the budget, a version mismatch, or an invalidated holdout is refused.
- A finding re-evaluated with a changed configuration after it saw the holdout invalidates the holdout (adaptive reuse). A later record that reads into an active holdout invalidates it at the next scan. Invalidation is permanent.
- Discovery cycles stop every dataset at the earliest active holdout start (`CycleConfig.respect_holdouts`).
- **Retirement (M20).** A holdout can be ended on purpose: `POST /infinity/holdouts/{id}/retire` (`research:write`, audited) with a reason of 10 characters or more.
  - It writes a `holdout_invalidation` record marked `retired`, which keeps the access count and budget the holdout had.
  - A retired holdout is no longer a cut for research, and any later evaluation is refused with `holdout_retired`.
  - Only an active holdout can be retired. An invalidated one stays invalidated.
  - Retirement exists so that a holdout read by many configurations can be replaced by a fresh one on data no run has seen. It is not a way to clean a contaminated holdout.
- **Several holdouts on one series (M20).**
  - The research stages stop before the named holdout and before the earliest active holdout, whichever is earlier.
  - If an active holdout starts earlier than the named one, the holdout stage does not run (`not_run_earlier_holdout_active`) and neither registry is touched: the named holdout's rows run to the end of its version, so it would read the earlier one. Verify against the earlier holdout, or retire it with a recorded reason first.
  - Active holdouts that start later bound the test rows (`stops_before_later_holdouts`). A holdout with the same start, on another dataset of the instrument, bounds nothing.
- **Version substitution (M20).** The candidate's own version must be an exact prefix of the version verified on. It is compared on the columns the candidate's version carried: a later version that adds observed spread or taker-buy volume is still a substitution, and the added columns are listed in the evidence (`version_substitution.columns_added_by_later_version`). A rejection at integrity now names its cause; gaps are reported but never fail the stage.
- **Research programmes (M25).** A programme (`research/infinity/program.py`) runs the protocol above round by round on one feed:
  - It pre-registers the candidates (record ids, the snapshot, the research end and the holdout start) in a `program_event` record before any later bar is in the store.
  - Once at least `holdout_rows` later bars exist (200 to 20,000, default 500), it registers the holdout from the research end plus one bar, with a budget of one configuration per candidate, as `program:{id}`. A refusal closes the round as `holdout_refused`.
  - It verifies each candidate once on the holdout's dataset version (M9, or the M22 template verifier for template records), with run ids `pg-{program}-r{n}-c{i}`.
  - It does not start research while another active holdout covers the feed's instrument and timeframe, and does not start a new round until a person retires the round's holdout.
  - Routes: `POST /infinity/programs` (201; 404 `unknown_feed`, 409 `feed_stopped`, 400 `invalid_program`, 503 without workflows), `GET /infinity/programs` (`status`, `limit`; with the phase vocabulary), `GET /infinity/programs/{id}` (with `recent_steps`), `POST /infinity/programs/{id}/pause|resume|stop` (body `{reason}`; 409 `program_stopped` once stopped) and `POST /infinity/programs/{id}/step` (202; 409 `program_not_active`). Reads need `research:read`; writes `research:write`, audited.

### Calibration

`research/infinity/controls.py` runs 14 synthetic scenarios with known truth through the same functions (random walk, white noise, AR(1) ±0.15, GARCH, regime switch, structural break, planted feature, planted TE, shuffled labels, time-shifted relation, duplicates, missing intervals, nonstationary variance). Negative controls must keep a binomial upper-tail p > 0.01 for their false-positive count at α; planted effects need power ≥ 0.8 with no wrong sign. Measured results are in `CHECKPOINTS.md` (CP-021).

### Derived findings (M10)

Cross-asset, regime and anomaly candidates are ordinary `information_relation` records whose `relation` adds `feature_spec` (the JSON that rebuilds the derived feature) and, for a regime-conditional relation, `condition` (`feature`, `level`, `spec`). The verifier rebuilds the feature with `features.Builder` in every stage and keeps every M9 gate. It adds:

| Addition | Rule | Code |
| --- | --- | --- |
| partner data | the other instrument's dataset is loaded and cut at its own earliest active holdout for every research stage; its lineage (both content hashes, rows, cut) is in the evidence package | `Verifier._builders` |
| clock check (leakage stage) | corr(B_t, A_{t+k}) for k = −2..2; flagged, and the leakage stage fails, when the strongest lag is not 0, beats lag 0 by more than 0.05 in \|r\| and has p < 0.01 | `features.clock_check` |
| gate `cross_asset_beyond_own` | B must carry information beyond A's own variable: conditional MI I(B; y \| A) above a circular-shift null of B at α, **and** the block-bootstrap CI of MI(B; y) − MI(A; y) (TE for TE) lies above 0. A common shock fails the second part | `features.beyond_own` |
| gate `regime_specific` | the relation's MI inside the regime level minus the mean per-level MI in the other levels, with y (and a scale-free x) standardised by rv20, beats a circular shift of the regime labels at α with a positive difference | `features.heterogeneity` |
| sensitivity | categorical sources skip binning, bin count, transform and volatility-normalisation variants; a regime-conditional relation gains a `regime_method` variant (rule-based volatility regime ↔ HMM state: low/calm, normal, high/turbulent) | `sensitivity.analyse(build=, extra=)` |
| leakage audit | the truncation audit recomputes the derived features too; derived features are probed from bar 600, and a cut a feature refuses is reported, not compared | `temporal.audit_state(build=)` |
| holdout | a cross-asset finding reads both instruments inside their holdouts, so the evaluation needs both registrations (`evaluate_joint`): each must be active, match its version and have budget left, and each logs the access. A partner whose active holdout is on another dataset version is not read (`not_run_partner_holdout_unmatched`) | `HoldoutRegistry.evaluate_joint` |

Model-based features (the HMM state and the isolation-forest score) are fitted causally: the first fit uses bars 0–999, and a refit every 2,000 bars uses at most the previous 2,000. Their declared lookback is the whole fit window, so purged CV purges up to about 2,500 rows around each test fold. On short series this makes `purged_cv` hard to pass; that is intended.

M10 calibration scenarios (controls `generate_m10`): `xa_independent`, `xa_common_shock` (no finding beyond A's own state), `xa_planted_lead` (right sign), `xa_timestamp_leak` (flagged by the clock check), `regime_planted` (regime-conditional), `regime_null`, `anomaly_planted` (magnitude only, never a direction), `anomaly_null`. Same pass rules as above.

## What this standard does not include

- **Alternative explanations beyond volatility:** direction is tested conditional on magnitude, but no other confounder (session, day-of-week, market-wide factor) is conditioned on.
- **Transaction costs and economic relevance:** none; by policy that is Phase 11–13 work.
- Evidence levels above 2 are not defined, because the directive was truncated there.

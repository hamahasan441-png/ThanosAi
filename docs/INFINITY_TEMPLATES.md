# THANOS Infinity M14: cross-disciplinary model templates

**Status:** built (CP-026); four physics templates added in M21 (CP-034, see [M21](#m21-market-physics-templates-cp-034)); `model_test` records verified on a forward holdout by the M22 template verifier (CP-035, see [M22](#m22-the-template-verifier-cp-035)). The master plan defines M14 in one line: "Cross-disciplinary adapter (physics, control and game-theory models as hypothesis templates)", directive §9. **The text of §9 was not received.** This milestone implements that one line, nothing more.

## Idea

A **model template** is a model from another discipline, written in advance as one falsifiable claim about market bars. Each template fixes:
- the functional form and the predicted sign, taken from the source model;
- the mapping of model quantities to market variables;
- the baseline it must beat;
- the condition under which it fails;
- a placebo, which must fail.

The data only refits coefficients. A template is therefore one confirmatory test, not a search. The mapping is an analogy, not a claim about the market's mechanism. The records say so.

## Catalogue (`research/infinity/templates.py`, `infinity-templates-1`; M21 made it `infinity-templates-2`, M23 `infinity-templates-3`)

| Id | Discipline | Model | Prediction tested | Test and null | Stored as |
| --- | --- | --- | --- | --- | --- |
| `physics.ou_volatility` | physics | Ornstein–Uhlenbeck (Langevin) mean reversion | next relative range = a + φ·range, with 0 < φ < 1 | fit on the first 60%, test R² on the last 20%; circular-shift null; sign of φ | `equation` (M9 can verify) |
| `physics.anomalous_diffusion` | physics | diffusion scaling, Var(k-bar return) ∝ k^2H | H ≠ 0.5, on the same side on both splits | aggregated-variance H for k = 1..32; sign-flip null | `model_test` |
| `physics.omori_aftershocks` | physics (seismology) | Omori–Utsu aftershock law | after a main shock (above the training 99th percentile of \|r\|) the rate of aftershocks (above the 95th) is raised over lags 1..63 and decays with p > 0 | excess rate against circularly shifted event times; p from 6 log-spaced bins | `model_test` |
| `physics.power_law_tail` | physics (statistical) | power-law tails | the \|r\| tail above the 90th percentile is better described by a Pareto law than by a truncated Gaussian | block Vuong test (50-bar blocks) on both splits; the comparison with an exponential is reported only | `model_test` |
| `control.p_feedback` | control | proportional negative feedback to a set-point | next return = a − Kp·(log close − log SMA20), with Kp > 0 | as for OU | `equation` (M9 can verify) |
| `control.pi_feedback` | control | proportional-integral controller | the integral term (20-bar sum of the deviation) adds out-of-sample skill beyond P; both gains positive | nested comparison against a circularly shifted integral column | `model_test` (see below) |
| `game_theory.focal_points` | game theory | Schelling focal points | bar highs and lows end within 2% of a step of round levels more often than near offset levels | step = 10^(floor(log10 median close) − 2); count against 99 offset grids, on both splits | `model_test` |
| `game_theory.glosten_milgrom` | game theory | Glosten–Milgrom adverse selection | next relative spread = a + b·\|r\|, b > 0 | as for OU | `model_test`; needs quoted spreads (Dukascopy tick datasets, M19) |
| `game_theory.kyle_lambda` (testable since M23) | game theory | Kyle (1985) price impact | the bar's log return = a + λ·(net taker buying in median-bar-volume units), λ > 0, with out-of-sample skill above unsigned volume | fit on the training rows, test R² against 99 circular shifts of the flow; placebo: the flow's sign randomised per bar | `model_test`; needs taker-buy volume (Binance, M20) on 95% of bars |
| `physics.multifractality` (M21) | physics | multifractal scaling (MF-DFA) | width h(−3) − h(3) above shuffled and phase-randomised surrogates on both splits | 39 + 39 surrogates; needs 10,000 bars | `model_test` |
| `physics.nonlinear_dependence` (M21) | physics | nonlinear serial dependence (BDS) | mean of \|W₂\| and \|W₃\| above IAAFT surrogates on both splits | 39 IAAFT surrogates on 1,500 returns per split | `model_test` |
| `physics.entropy_deficit` (M21) | physics | ordinal-pattern entropy (Bandt–Pompe) | permutation entropy (order 4) below IAAFT surrogates on both splits | 39 IAAFT surrogates on 2,048 returns per split | `model_test` |
| `physics.low_dim_chaos` (M21) | physics | low-dimensional deterministic chaos | D2 saturates (m = 2..6) below the data limit, λ₁ > 0, D2(6) below IAAFT surrogates, on both splits | surrogates only when D2 saturates and λ₁ > 0 | `model_test` |
| `statistics.drift_regimes` (M23) | statistics | piecewise-constant drift (structural breaks) | the PELT gain of a mean-change segmentation of the prewhitened standardised returns is above its null on both splits | 39 block sign-flips (50-bar blocks) per split; segments of at least 100 bars; needs 2,000 bars; asked only by the `structural_break` question kind | `model_test` |

`GET /infinity/templates` returns this catalogue with the mapping, references, baselines, placebos, required data and limitations. It also reports `testable_on_stored_ohlcv` with the reason for any template that cannot run, and `verifiable_by_m9`.

### Which templates M9 can verify

The M9 verifier rebuilds a stored equation from its `structure_spec` (`{"kind": "template", "terms", "coefficients", "predicted_signs", "inputs", "lookback"}`). It then stresses the whole equation: sign, sensitivity, purged CV and holdout. That fits a template whose claim *is* that equation, which means OU volatility and P feedback.

The PI template claims something narrower: that the integral term adds skill beyond the proportional term. A test of the whole equation would pass on P alone. So PI is stored as a `model_test`. Testing showed this: on a planted P-only series the cycle called PI `inconclusive`, while M9 run on the PI equation said `robust_under_stress`. That was fixed before commit.

`model_test` records are refused by `finding.from_record` with an explicit message. They can reach `statistically_interesting` and `reproduced`, never an M9 verdict.

The template purge width in M9's temporal audit adds the template's own lookback (SMA20: 20 bars; PI: 39), because a template column reads more bars than its raw inputs.

## In the discovery cycle

The question kind is `template`. It is off by default, so the default kinds are unchanged.
- **Questions:** one question per testable template on the home dataset. The key is `template|<dataset>|<id>`.
- **Choosing templates:** `CycleConfig.templates` (API field `templates`, at most 9, each listed once, validated against the registry) narrows the offer.
- **Refusals:** templates the data cannot test are refused with their reason in the cycle summary, under `templates.refused`.
- **Method:** a meta-research method `template_test` (version 1). Its only tunable is which templates are offered. Alpha, null runs and the split are protected.
- **Experiment:** `experiment()` runs the template and its placebo. It is pure, so M13 isolation and parallelism apply unchanged. A test checks that parallel equals serial.
- **Placebos:** each placebo is a negative control in the same cycle-wide Benjamini–Hochberg family. If one passes, every survivor of the cycle is downgraded, as for the M7 kinds.
- **Placebo types:**
  - linear templates: target rolled by a third of the sample;
  - diffusion: random sign flips;
  - Omori: permuted returns;
  - tails: Gaussianised ranks;
  - focal points: prices scaled by 1.0371;
  - spread: spread shifted.
- **Replication** on the other datasets:
  - linear templates keep their terms and predicted signs (`mathlab.replicate` with the fixed spec);
  - other templates are re-run and must pass on the same side (H) or in the same direction.

## Calibration (`research/infinity/controls.py`, `M14_SCENARIOS`)

10 seeds × 6,000 rows, 99 nulls, alpha 0.05. These scenarios are in `ALL_SCENARIOS`, so `POST /infinity/calibrations` can run them.

| Scenario | Planted | Result |
| --- | --- | --- |
| `tpl_random_walk` | nothing | 0 false positives for every testable template |
| `tpl_ou_volatility` | OU log-variance stochastic volatility, φ = 0.95 | 9 of 10 |
| `tpl_fgn_persistent` | fractional Gaussian noise, H = 0.7 | 10 of 10, all with H > 0.5 |
| `tpl_hawkes` | self-exciting jumps | 8 of 10 |
| `tpl_feedback` | P feedback, Kp = 0.08 | 10 of 10 |
| `tpl_pi_feedback` | PI feedback, Kp = 0.03, Ki = 0.006 | 10 of 10 |
| `tpl_round_levels` | highs and lows snapped to round levels | 10 of 10 |
| `tpl_gaussian_iid` | Gaussian tails | 0 false positives (tail) |
| `tpl_student_t` | Student t(3) | 10 of 10 |
| `tpl_spread` | spread widening after large moves | 10 of 10 |

Further checks:
- a GARCH null (10 seeds) fooled none of anomalous diffusion, P feedback, PI feedback or focal points;
- the placebos passed on none of the planted series;
- the whole set takes about 8.5 s.

Ten seeds give wide intervals: "0 of 10" bounds a false-positive rate only loosely.

Two designs were corrected during calibration:
- **OU template:** the first version regressed Δlog range on log range. That "passes" on iid ranges, because regression to the mean is automatic. It now tests next range on current range with 0 < φ < 1.
- **Tail template:** the first version compared Pareto with an exponential above the 95th percentile, after declustering. It had no power (0 of 10 on t(3)), because declustering merged iid exceedances. It now keeps every exceedance above the 90th percentile and gates on a block Vuong test against a truncated Gaussian fitted by maximum likelihood.

## Real data (CP-026)

Each run used a fresh SQLite store in which the holdout was registered first. Only bars before the holdout were used. No holdout was read and no M9 verification was run on these findings.

**BTCUSDT H1 home with ETHUSDT H1 replication** (CP-021 versions; cut at 2024-07-01, 13,127 rows each): 7 questions and 14 candidates (7 templates and 7 placebos). No placebo passed. Took 0.98 s.

| Template | Result | Fitted |
| --- | --- | --- |
| OU volatility | statistically interesting, reproduced on ETHUSDT | φ = 0.49 |
| Omori aftershocks | statistically interesting, reproduced | p ≈ 0.69 (train), 0.66 (test) |
| power-law tail | statistically interesting, reproduced | tail α ≈ 2.0 |
| anomalous diffusion | rejected | H = 0.53 (train), 0.49 (test) |
| P feedback | rejected; the fitted sign contradicts negative feedback | |
| PI feedback | rejected | |
| focal points | rejected | training p = 0.06 against offset grids |

**EURUSD M1** (Dukascopy `e2a59b6d24136254879b`, 2024-03-04 to 03-15). No newer bars exist, so a holdout was registered on the last 20% in the run's own store and the cycle used the first 13,824 rows. No other EURUSD dataset was available, so nothing could be replicated. Took 0.79 s.

| Template | Result | Fitted |
| --- | --- | --- |
| OU volatility | statistically interesting | φ = 0.55 |
| Omori aftershocks | statistically interesting | |
| power-law tail | statistically interesting | α ≈ 2.3 |
| P feedback | statistically interesting | Kp = 0.017 |
| PI feedback | rejected; the integral sign contradicts PI | |
| anomalous diffusion | rejected | |
| focal points | rejected | 0 round-level touches in the test split |

How to read these:
- Volatility persistence, aftershock-like clustering of large moves and heavy tails are well-known stylised facts. Their passes act as **positive controls** that the templates work on real data. They are not discoveries.
- The EURUSD P-feedback result on one-minute bars is the kind of short-horizon reversal that bid-ask bounce and microstructure noise produce. The template's own limitation says so. It is not a tradable effect.
- No result here is tradable, and nothing goes near a strategy or the trading path.

## Not built

- `game_theory.kyle_lambda`: no stored dataset had signed order flow until M20; M23 made it testable (see below).
- `game_theory.glosten_milgrom` on real data: Dukascopy tick datasets carry a measured spread since M19, but the template has not yet been run on a real one with a forward holdout.
- M9 verification of non-linear templates (`model_test`): a template-specific verifier would be needed.
- Any template beyond these thirteen. Directive §9 was not received, so its list (if any) is unknown.

## M21: market physics templates (CP-034)

`research/infinity/physics.py` (`infinity-physics-1`, numpy only) holds the estimators. Each one is read against surrogate data, never on its own:

| Estimator | Reference | Checked on |
| --- | --- | --- |
| shuffle, phase randomisation, IAAFT surrogates | Schreiber and Schmitz (1996); Theiler et al. (1992) | IAAFT keeps the exact values and the lag-1 autocorrelation of an AR(1) within 0.05 |
| DFA, MF-DFA | Peng et al. (1994); Kantelhardt et al. (2002) | white noise α = 0.51, a random walk 1.49, fGn H = 0.7 within 0.08 |
| largest Lyapunov exponent | Rosenstein, Collins and De Luca (1993) | logistic map r = 4: 0.6933 (ln 2 = 0.6931); Hénon map 0.408 (literature 0.419) |
| correlation dimension D2 | Grassberger and Procaccia (1983), Theiler window, Eckmann–Ruelle limit | Hénon map 1.25, saturated (literature 1.21); noise keeps growing with m |
| permutation entropy, sample entropy | Bandt and Pompe (2002); Richman and Moorman (2000) | white noise 0.999 and 2.19; the logistic map has forbidden patterns |
| BDS | Brock, Dechert, Scheinkman and LeBaron (1996) | i.i.d. \|W\| < 3; ARCH(1) W ≈ 16 |
| time-reversal asymmetry | | Gaussian AR(1) about 0; Hénon map −0.66 |

The nolds package (MIT) was a reference for the Lyapunov, D2, DFA and sample-entropy steps, and statsmodels' `bds` (BSD-3) for the BDS variance. No code was copied and neither is a dependency: the phone has numpy and no scipy.

Two findings shaped the templates:
- **Rosenstein λ₁ cannot tell chaos from noise.** White noise gave λ₁ = 0.52, more than the Hénon map's 0.41, because nearest neighbours in noise separate at once. So the chaos template uses λ₁ > 0 only as a necessary condition. Its surrogate test is on D2, after a saturation check.
- **The MF-DFA width of one finite realisation varies widely.** On 2,048 returns an IAAFT comparison had power 0.6. A stationary multifractal random walk (Bacry, Delour and Muzy 2001) did no better (0.2–0.3), because the effect size is d ≈ 1.7 at 2,400 rows whatever width statistic is used. So the template follows Kantelhardt et al.:
  - shuffled surrogates, which keep the distribution;
  - phase-randomised surrogates, which keep the linear correlations;
  - up to 16,384 returns per split;
  - at least 10,000 bars.

  Its calibrated power reaches 0.8 at 20,000 bars.
- **Flat filler bars break ordinal and small-distance measures.** The first real run gave Dukascopy EURUSD M1 an MF-DFA width of 4.2 and an undefined D2. The cause:
  - 31.1% of its log returns are exactly zero, the longest run 2,880 bars;
  - Dukascopy candle files carry zero-volume flat bars through the weekend (5,760 of the 27,360 bars);
  - weekdays alone still have 11.7% zero returns.

  Ties distort rank patterns, zero distances and negative moments. So every physics template refuses a series with more than 1% exactly-zero returns, and gives the share and the longest run as its reason (`physics.check_ties`). The profile marks every measurement unreliable on such a series.

### Calibration (10 seeds, 39 surrogates per null, alpha 0.05)

| Scenario | Planted | Template | Result |
| --- | --- | --- | --- |
| `tpl_cascade` (20,000 bars) | binomial multiplicative cascade volatility, p = 0.3 | multifractality | 8 of 10 (floor 0.8) |
| `tpl_garch` | GARCH(1,1), t(5) innovations | nonlinear dependence | 10 of 10 |
| `tpl_logistic` | logistic map, r = 4 | entropy deficit | 10 of 10 |
| `tpl_henon` | Hénon map | low-dimensional chaos | 10 of 10 |
| `tpl_ar1_gauss` (20,000 bars) | linear Gaussian AR(1), φ = 0.5 | all four | 0 false positives |
| `tpl_random_walk` | nothing | all testable templates | 0 false positives |

Also checked:
- **Surrogate size.** 40 AR(1) series, each tested against 19 IAAFT surrogates for BDS and for permutation entropy, rejected at about the nominal 5% rate. The test requires 6 or fewer of 40.
- **Stochastic volatility** (`tpl_ou_volatility`): multifractality and BDS pass, entropy and chaos do not.
- **Placebos.** Every placebo is an IAAFT surrogate of the returns, and none passed on any planted series.

### Cost

Per template run (one split pair plus its placebo) on desktop:
- multifractality: about 3.5 s at 20,000 bars;
- BDS: about 2.5 s;
- entropy: about 2 s;
- chaos: about 0.5 s when D2 does not saturate (no surrogates are needed), and a few seconds when it does.

The pairwise methods (BDS, D2, λ₁, sample entropy) use bounded segments (1,000–1,500 returns), so memory stays below about 20 MB.

### Profile (`POST /infinity/physics/profile`)

The route computes every measurement on one stored dataset. It reads only the research rows, cut before the earliest active holdout on the dataset's instrument and timeframe. Each value is read against its own 9–39 surrogates (default 19, the classical one-sided design).

It is descriptive: nothing is recorded, and it does not count as a test. The policy is `research:read`, compute, the heavy rate bucket, audited. The Android Physics screen reads it (M26).

### Real data (CP-034)

The run used the M20 stores:
- BTCUSDT and ETHUSDT H1 to 2026-12-01;
- the forward holdouts from 2025-01-01;
- Dukascopy EURUSD M1.

Cycles used kind `template` with the four physics templates, seed 21, 39 surrogates per null, and the research rows only. The BTC and ETH research regions are 17,543 rows each, cut at 1735689600 (2025-01-01). Evidence: `m21_evidence.json` in the run folder; it is not committed.

| Home | Template | Result | Training | Test |
| --- | --- | --- | --- | --- |
| BTCUSDT H1 | multifractality | statistically interesting, reproduced on ETH | width 0.199, shuffled median 0.088, p = 1e-6 | 0.216 against 0.073, p = 1e-6 |
| BTCUSDT H1 | nonlinear dependence | statistically interesting, reproduced on ETH | BDS 11.87, IAAFT median 0.74 | 9.70 against 0.87 |
| BTCUSDT H1 | entropy deficit | rejected | PE 0.9989, IAAFT median 0.9985, p = 0.775 | 0.9977, p = 0.275 |
| BTCUSDT H1 | low-dimensional chaos | rejected | D2 4.27 still changes by 1.13 over m = 4..6 | 1.27; λ₁ 0.53; no surrogates run |
| ETHUSDT H1 | multifractality | statistically interesting, reproduced on BTC | 0.170 against 0.078, p = 4.2e-6 | 0.180 against 0.078 |
| ETHUSDT H1 | nonlinear dependence | statistically interesting, reproduced on BTC | 8.07 against 0.78 | 8.37 against 0.45 |
| ETHUSDT H1 | entropy deficit | rejected | p = 0.95 | p = 0.125 |
| ETHUSDT H1 | low-dimensional chaos | rejected | D2 not saturated (change 1.38) | change 1.23 |
| EURUSD M1 | all four | refused, not tested | 31.1% exactly-zero returns, longest run 2,880 bars | |

Each cycle tested four IAAFT placebos, and none passed.

What this shows:
- **Positive controls, not discoveries.** Multifractality and BDS nonlinear dependence are known properties of financial returns: volatility clustering and heavy tails, Mandelbrot and later work. Their detection shows the templates work on real data; it is not a new law.
- **Chaos and entropy.** No sign of low-dimensional chaos was found: D2 keeps growing with the embedding dimension, as noise does. The ordinal patterns of hourly returns are as random as a linear process allows.
- **Verified in M22.** The four statistically interesting records were verified on the forward holdout in CP-035 (next section): all four `out_of_sample_supported`.

The descriptive profile agrees (BTC, 19 surrogates):
- MF-DFA width 0.209 against 0.073;
- BDS w2 7.59;
- time-reversal asymmetry 0.20, above its surrogates;
- sample entropy 1.74 against 1.94;
- D2 at m = 6: 4.93 against 5.18, below its surrogates but not saturated;
- λ₁ 0.53, permutation entropy and DFA α 0.505: all within their surrogates.

ETH is similar. EURUSD M1 is marked unreliable throughout.

**Earlier EURUSD M1 results.** The CP-026 M14 runs on Dukascopy EURUSD M1 were computed with the flat weekend bars in the series. They should be re-run once the data engine drops or marks closed-session zero-volume bars; see `INFINITY_NEXT_ACTIONS.md`.

## M22: the template verifier (CP-035)

M9 verifies equations and information relations. It cannot replay a `model_test` record, because the template's claim is not one linear equation. `research/infinity/template_verify.py` (`infinity-template-verify-1`) verifies those records with M9's step protocol and its own four stages. Each stage is a `verification_stage` record under `verification-run:{run_id}`, and one stage runs per call, so a run can pause and resume like M9.

| Stage | What it checks |
| --- | --- |
| `integrity` | `controls.integrity` on the rows the cycle read; the rows match the record (count and last bar); the record hash; with `config.dataset`, the substituted version holds the same rows (a column the later version adds, such as `spread` or `buy_volume`, is ignored) |
| `reproduction` | the template test again on the same rows, with the cycle's seed and null runs (from the hypothesis's `reproducibility`), must give the same status and the same fitted parameters |
| `placebo` | the template's own placebo on the same rows must not be statistically interesting |
| `holdout` | the claim once on an active holdout of the same instrument and timeframe, through `HoldoutRegistry.evaluate` |

**The holdout test fixes everything from the research result.** Only the statistic and its null are computed on the holdout rows:
- **physics:** `physics.split_test` on the holdout returns; it passes when p ≤ alpha and the value is on the claimed side of the surrogates (chaos also needs a saturated D2 and λ₁ > 0);
- **scaling:** the scaling test with its null, and the holdout Hurst exponent on the same side of 0.5 as the research one;
- **events:** the Omori test with the research main-shock and aftershock thresholds, and a positive decay exponent;
- **tail:** the research threshold u, tail exponent α and Gaussian σ, a Vuong test against the Gaussian, and at least 30 exceedances;
- **levels:** the level test with the research step;
- **spread:** the research coefficients, scored against the research-rows mean spread, with a null of circular shifts.

The holdout is never read when an earlier stage failed: it gets status `not_run`. The M20 guard applies: the holdout must start after every row the cycle read, and a holdout that starts earlier than another active one is not used (`not_run_earlier_holdout_active`).

**Verdicts** (`VERDICTS`):
- `out_of_sample_supported`: every stage passed. Grade `out_of_sample_validated`; a synthetic series is capped at `experimental` by the store.
- `rejected`: integrity, reproduction or the placebo failed, or the holdout rejected the claim. The report is a `rejected_claim`.
- `inconclusive`: no usable holdout (none registered, too few rows, or the budget is spent).

The verifier never assigns `robust_under_stress` or `economically_relevant`: it has no stress suite and no cost model. A template result therefore cannot pass the M15 strategy gate.

**Refused** with a reason, before any work:
- a record that is not a template `model_test`;
- a linear template (it is an equation record, verified by M9);
- a placebo result;
- a result that is not statistically interesting;
- an instrument or timeframe mismatch, or a dataset that does not hold the rows the cycle read.

**Records.** Each run writes a `verification_report` (`method: "template"`), a `validation_evidence` node in the knowledge graph, and a `template_test` entry in the meta-research method record. `reproduce()` runs the verification again and compares result hashes. The holdout query is served from its access record, so a reproduction spends no budget. A served query counts as the original evaluation in the hash, as in M9.

**API.** No new route.
- `POST /infinity/verifications` accepts `model_test` records and sends them to the template verifier.
- `GET /infinity/verifications` lists both kinds, with `method` per row, and adds `template_stages` and `template_verdicts`.
- `GET /infinity/verifications/{run_id}` shows the template progress.
- `POST /infinity/verifications/{report_id}/reproduce` dispatches on the report's method.

**Android.**
- The Evidence list shows the template stages and verdicts and marks template rows.
- A template report has its own "Template test" section, instead of empty reliability and effect sections.
- The finding page offers Verify only for records the backend would take.

### Real data (CP-035)

Four records were pre-declared in `m22_predeclared.json` before any holdout was read: the four statistically interesting M21 records (multifractality and nonlinear dependence, BTCUSDT and ETHUSDT H1). The rule: every candidate is verified once on its forward holdout and every verdict is reported. The holdouts are the CP-033 forward holdouts: 16,776 rows from 2025-01-01 to 2026-12-01. The run used a copy (`m22real`) of the CP-034 folder.

| Record | Template | Verdict | Research value | Holdout value | Holdout null |
| --- | --- | --- | --- | --- | --- |
| BTCUSDT H1 | multifractality | `out_of_sample_supported` | width 0.199 | 0.172 on 16,384 rows | shuffled median 0.061, z 7.7 |
| BTCUSDT H1 | nonlinear dependence | `out_of_sample_supported` | BDS 11.87 | 11.29 on 1,500 rows | IAAFT median 0.57, z 22.0 |
| ETHUSDT H1 | nonlinear dependence | `out_of_sample_supported` | BDS 8.07 | 11.21 | IAAFT median 0.57, z 18.1 |
| ETHUSDT H1 | multifractality | `out_of_sample_supported` | width 0.170 | 0.199 | shuffled median 0.058, z 8.6 |

Every stage passed. Every holdout p is 1e-6: no surrogate reached the observed value, and `null_p` refines the permutation floor with the Gaussian tail of the null, floored at 1e-6. A reproduction of the first report gave `reproduced` with the same result hash and no budget spent. Each holdout now has 10 of 20 configurations left.

**Reading.** These are positive controls, as in M21. Multifractality and nonlinear dependence of hourly crypto returns hold on 23 months of later data. That supports the templates and the verifier; it is not a new law, and it says nothing about direction or profit.

## M23: order flow and structural breaks (CP-036)

**Question kinds.** Each template now has a question kind. Every template so far is asked by the `template` kind. `statistics.drift_regimes` is asked only by the new `structural_break` kind (cost 30). So a cycle with `kinds=("template",)` never runs it, and `check_templates` refuses a template whose kind the request did not choose.

**`game_theory.kyle_lambda`** (family `flow`).
- Testable when taker-buy volume is observed on at least 95% of bars. Otherwise the reason names what is missing:
  - no flow at all: "only datasets whose provider publishes it (Binance, M20) carry it";
  - some flow: "these bars carry no signed order flow".
- Signed flow `2·buy − volume`, in units of the training rows' median bar volume. The fit is on the training rows (60%); the score is the test R² (last 20%) against the research-rows mean.
- Interesting only when all four hold:
  - λ > 0;
  - the score beats 99 circular shifts of the flow;
  - the test R² is positive;
  - the score is above the test R² of unsigned volume.
- The HAC t and lags of the training fit are recorded.
- Placebo: the same test with the flow's sign randomised per bar.
- **Reading.** Taker-buy volume and the bar's return are measured over the same hour. λ is the price impact *within* the bar, not a forecast: the flow is not known before the bar closes.

**`statistics.drift_regimes`** (family `breaks`).
- Returns are divided by a causal EWMA volatility (λ 0.94), demeaned, and prewhitened with an AR(1), so volatility clustering and short-range autocorrelation are not read as drift regimes.
- PELT (mean cost, penalty 2·log n, segments of at least 100 bars) gives the cost reduction (gain) of the best segmentation. The null is 39 block sign-flips (50-bar blocks) of the same series with the same penalty. Both splits must be significant.
- The placebo is a block sign-flip of the returns.
- Variance breaks are not claimed here: GARCH data have them by construction, so a variance-break template would reject nothing.

**Verifier** (`template_verify.holdout_test`; `infinity-template-verify-1`, the same stages):
- flow: the research coefficients and flow scale, scored on the holdout against circular shifts of the holdout flow; it passes when p ≤ alpha and the score is positive;
- breaks: `drift_split` on the holdout with the research penalty and AR(1) coefficient.

**Calibration** (`M14_SCENARIOS`, 20 seeds, alpha 0.05; `$S/m23_calibration.log` in the session's scratchpad):

| Scenario | Truth | Result |
| --- | --- | --- |
| `tpl_kyle` | return = 0.004 × net taker buying + noise | power 20/20 |
| `tpl_flow_independent` | flow independent of returns | false positives 1/20 (binomial tail p 0.64) |
| `tpl_drift_regimes` | ±0.25 sd drift in segments of 400–1,500 bars | power 20/20 |
| `tpl_garch_drift` | GARCH(1,1) with t₅ shocks, no drift | false positives 0/20 |
| `tpl_ar1_drift` | Gaussian AR(1), φ 0.5, no drift | false positives 0/20 (1 of 2 before AR(1) prewhitening was added) |

### Real data (CP-036)

Fresh Binance BTCUSDT and ETHUSDT H1, 2023-12-01 to 2026-11-30, with taker-buy volume on every bar. Forward holdouts from 2025-01-01 (16,776 rows each, budget 20). The research rows before them are 9,528. Two cycles were run, one per home dataset (`kinds` template and `structural_break`; 99 nulls; seeds 23 and 24). The statistically interesting non-placebo records of each round were pre-declared in its own file (`m23_predeclared.json`, `m23_predeclared_eth.json`) before its holdout was read.

| Dataset | Template | Research result | Verdict on the forward holdout |
| --- | --- | --- | --- |
| BTCUSDT H1 | `kyle_lambda` | λ 0.0189 per median bar volume (HAC t 25.7, 9 lags); test R² 0.381 against unsigned volume's −0.013; p 1e-6 | `out_of_sample_supported`: holdout R² 0.326 with the research coefficients, p 1e-6 |
| ETHUSDT H1 | `kyle_lambda` | λ 0.0230 (HAC t 24.6); test R² 0.312 against −0.001; p 1e-6 | `out_of_sample_supported`: holdout R² 0.074, p 1e-6 |
| BTCUSDT H1 | `drift_regimes` | rejected: PELT found no drift change on either split (gain 0, p 1.0) | not verified (not interesting) |
| ETHUSDT H1 | `drift_regimes` | rejected, as for BTC | not verified |

Glosten–Milgrom was not offered: these bars carry no spread.

**Reading.**
- Net taker buying and the same hour's return move together: positive λ, and R² above 0.3 in the research rows. That held on 23 months of later data. It is the textbook contemporaneous price impact, so it is a positive control for the flow template and the verifier, not a discovery. It forecasts nothing.
- On ETH the holdout R² with fixed research coefficients fell from 0.31 to 0.07. The flow is measured in units of the 2024 median bar volume (11,916 ETH); with the research λ fixed, the size of the impact per unit did not carry over, even though its sign and existence did (p 1e-6 against the shifted flow).
- No drift regimes: after volatility scaling and AR(1) prewhitening, these hourly returns show no piecewise-constant drift that PELT can separate from noise.

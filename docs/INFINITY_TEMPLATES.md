# THANOS Infinity M14: cross-disciplinary model templates

**Status:** built (CP-026). The master plan defines M14 in one line: "Cross-disciplinary adapter (physics, control and game-theory models as hypothesis templates)", directive §9. **The text of §9 was not received.** This milestone implements that one line, nothing more.

## Idea

A **model template** is a model from another discipline, written in advance as one falsifiable claim about market bars. Each template fixes:
- the functional form and the predicted sign, taken from the source model;
- the mapping of model quantities to market variables;
- the baseline it must beat;
- the condition under which it fails;
- a placebo, which must fail.

The data only refits coefficients. A template is therefore one confirmatory test, not a search. The mapping is an analogy, not a claim about the market's mechanism. The records say so.

## Catalogue (`research/infinity/templates.py`, `infinity-templates-1`)

| Id | Discipline | Model | Prediction tested | Test and null | Stored as |
| --- | --- | --- | --- | --- | --- |
| `physics.ou_volatility` | physics | Ornstein–Uhlenbeck (Langevin) mean reversion | next relative range = a + φ·range, with 0 < φ < 1 | fit on the first 60%, test R² on the last 20%; circular-shift null; sign of φ | `equation` (M9 can verify) |
| `physics.anomalous_diffusion` | physics | diffusion scaling, Var(k-bar return) ∝ k^2H | H ≠ 0.5, on the same side on both splits | aggregated-variance H for k = 1..32; sign-flip null | `model_test` |
| `physics.omori_aftershocks` | physics (seismology) | Omori–Utsu aftershock law | after a main shock (above the training 99th percentile of \|r\|) the rate of aftershocks (above the 95th) is raised over lags 1..63 and decays with p > 0 | excess rate against circularly shifted event times; p from 6 log-spaced bins | `model_test` |
| `physics.power_law_tail` | physics (statistical) | power-law tails | the \|r\| tail above the 90th percentile is better described by a Pareto law than by a truncated Gaussian | block Vuong test (50-bar blocks) on both splits; the comparison with an exponential is reported only | `model_test` |
| `control.p_feedback` | control | proportional negative feedback to a set-point | next return = a − Kp·(log close − log SMA20), with Kp > 0 | as for OU | `equation` (M9 can verify) |
| `control.pi_feedback` | control | proportional-integral controller | the integral term (20-bar sum of the deviation) adds out-of-sample skill beyond P; both gains positive | nested comparison against a circularly shifted integral column | `model_test` (see below) |
| `game_theory.focal_points` | game theory | Schelling focal points | bar highs and lows end within 2% of a step of round levels more often than near offset levels | step = 10^(floor(log10 median close) − 2); count against 99 offset grids, on both splits | `model_test` |
| `game_theory.glosten_milgrom` | game theory | Glosten–Milgrom adverse selection | next relative spread = a + b·\|r\|, b > 0 | as for OU | needs quoted spreads; not testable on stored datasets |
| `game_theory.kyle_lambda` | game theory | Kyle (1985) price impact | impact grows with signed order flow | never run | needs signed order flow; never testable on stored bars |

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

- `game_theory.kyle_lambda`: no stored dataset has signed order flow.
- `game_theory.glosten_milgrom` on real data: no stored dataset has quoted spreads. It is tested on synthetic spreads only.
- M9 verification of non-linear templates (`model_test`): a template-specific verifier would be needed.
- Any template beyond these nine. Directive §9 was not received, so its list (if any) is unknown.

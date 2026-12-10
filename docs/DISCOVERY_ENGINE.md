# Discovery and intelligence engine (Phase 08)

Code: `research/discovery/`. API: `/api/v1/discovery`. Android: Quant Lab (`quant` route). Tests: `backend/tests/test_phase08.py`, `android/core/network/src/test/.../DiscoveryApiTest.kt`.

The engine does offline, evidence-driven research on local historical bars. It never fetches data by itself, never places an order and cannot promote a strategy to live trading. Results computed on synthetic series carry `series="synthetic"` and a warning.

## What was verified and what was not

| Claim | Evidence |
| --- | --- |
| A planted rule is found (three down bars → +1.5σ bar) | `test_discovery_finds_planted_sequence_and_not_noise`, `test_adversarial_lets_a_real_planted_edge_survive` |
| Pure random walks produce no confident pattern, no accepted discovery, no validated strategy and no survivor | same tests plus `test_random_walk_yields_no_confident_chart_pattern`, `test_cycle_on_random_walk_promotes_nothing` |
| Invalid data is rejected, never repaired | `test_corruption_is_detected_and_rejected`, `test_cycle_stops_on_rejected_data`, API 422 `dataset_rejected` |
| Chart markers equal backtest records | `verify_payload` in every `/backtests` response; `test_visual_payload_matches_backtest_records_and_replay` |
| Records are immutable | `test_records_are_immutable` |
| Live promotion is refused | `test_dna_lineage_status_and_live_refusal`, API 403 `live_trading_disabled` |
| Real market data | **Not run.** `datafeed.dukascopy.com` answered HTTP 429 from this environment during Phase 08. No real-market result is claimed. |
| Postgres | **Not run.** Migration `0003_research` was applied and downgraded on SQLite only. |

## Layout

| Module | Role |
| --- | --- |
| `bars.py` | `Bars` container, timeframes, `resample`, `align_closed` (a higher bar is usable only after it closes), labelled `synthetic_walk` |
| `data_quality.py` | Quality gate, score, `check_lookahead`, `compare_sources`, `check_split_leakage` |
| `datasets.py` | Content-addressed dataset store with manifests and lineage; CSV and raw `.bi5` import |
| `features.py` | Causal features only (value at *i* uses bars ≤ *i*) |
| `stats.py` | F, t and normal tails, BH and Holm, bootstrap, permutation, analytic random-subset test, PSR and deflated Sharpe |
| `evidence.py` | Forward-return evidence for events, `PatternRecord`, grading |
| `chart.py` | Chart intelligence detectors with written definitions |
| `causal.py` | Granger, partial correlation, PC skeleton, stability, regime effects, counterfactuals |
| `discovery.py` | Pattern discovery and the ten-step evaluation |
| `strategy.py` | Standard strategy spec, validation, complexity limits, signal evaluation |
| `backtest.py` | Candle-by-candle simulator |
| `generation.py` | Strategy generators |
| `adversarial.py` | Adversarial testing agent |
| `portfolio.py` | Portfolio research |
| `visual.py` | Chart payload, verification, replay, offline HTML |
| `store.py` | Negative knowledge, strategy DNA, experiments, patterns, audit, cycle checkpoints |
| `engine.py` | Ten agents and the sixteen-step loop |

## Data quality

`assess(bars)` runs these checks:

- **Critical:** non-finite or non-positive prices; OHLC consistency; non-monotonic, duplicate, misaligned or implausible timestamps (milliseconds or local time show up here); negative volume or spread; more than 5 % missing bars.
- **Warning:**
  - smaller gaps outside the FX weekend;
  - price jumps above 12 robust σ;
  - bar ranges above 25× the median;
  - stale runs;
  - spread spikes;
  - prices that are not a multiple of the instrument tick;
  - an unknown survivorship date for universe-selected data.

FX weekend gaps are reported as `info`.

Scoring and rejection:

- Each critical issue costs 40 points and each warning costs 6.
- A dataset is accepted only with no critical issue and a score of at least 70.
- Rejected versions are kept for audit. `DatasetStore.load` raises `DataRejected` for them, and the API returns 422.

Two further guards:

- `check_lookahead` recomputes a feature on truncated history and reports indices that change. Every built-in feature passes this check in tests, and the engine runs it at step 3.
- Dataset versions are the SHA-256 of the arrays. A version cannot change, and `load` re-hashes, so a tampered file fails.

CSV import rules:

- Columns are `time,open,high,low,close[,volume][,spread]`.
- Time is UTC epoch seconds or milliseconds, or ISO-8601 with an offset. A naive timestamp is refused.

`decode_bi5_bars` keeps every Dukascopy record, including the float32 volume, so the gate sees bad rows. The display reader in `research/market_data/dukascopy.py` is unchanged.

## Pattern records and evidence

Every chart pattern is a `PatternRecord` with these fields:

- id: a hash of name, parameters and dataset;
- creation time, instrument and timeframe;
- a written mathematical definition;
- parameters and occurrences, each with its confirmation bar and time;
- evidence, failure conditions, significance and confidence;
- dataset and series.

Evidence is measured from the **confirmation** bar, which is the first close at which the pattern is knowable. For example, a swing with *k* bars on each side is confirmed at *i+k*. The measurements are:

- forward return over the horizon, in ATR units, compared with the unconditional baseline;
- hit rate, effect size and a bootstrap confidence interval;
- the edge in the first 70 % and in the last 30 %;
- the adverse rate (outcomes below −1 ATR).

The p-value uses the random-subset null: the same number of bars, with the same long/short signs, drawn from all eligible bars. It is computed analytically by the CLT with a finite-population correction. A seeded permutation count is kept as a cross-check, and tests show the two agree. Benjamini-Hochberg then runs over every pattern in the call.

Confidence grades:

| Confidence | Conditions |
| --- | --- |
| high | q < 0.05, out-of-sample edge has the same sign, n ≥ 100 |
| moderate | q < 0.05, out-of-sample edge has the same sign, n ≥ 30 |
| low | nominal p < 0.05 only |
| none | none of the above |

Detectors (`chart.DEFINITIONS` gives each rule):

- **Structure:** swings, BOS and CHoCH, liquidity sweeps, equal highs and lows, support/resistance clustering and rejections.
- **ICT / SMC:** order blocks and fair value gaps (with fill tracking).
- **Volume:** volume profile (POC and 70 % value area), and AMT re-entry into the prior session's value area.
- **Momentum and price action:** RSI(14) divergence; engulfing, pin bar and inside-bar breaks.
- **Wyckoff:** spring and upthrust inside a measured range. This is a heuristic, not a phase model.
- **Regimes:** trend by efficiency ratio and EMA slope; volatility by percentile against the previous 500 bars.
- **Multi-timeframe:** a lower-timeframe BOS aligned with the closed higher-timeframe structure trend.

Repeating sequences are covered in pattern discovery.

These names are trader vocabulary. Each is a fixed rule, and the engine reports whether that rule had a measurable edge on the data. It does not report whether the school of thought is right.

## Causal research

`causal.analyze` grades each ordered pair with one of these claims:

| Claim | Meaning |
| --- | --- |
| `none` | no significant relation |
| `association` | significant lagged correlation after BH |
| `predictive` | Granger F-test significant after BH |
| `causal_candidate` | predictive, still significant after conditioning on every other measured variable and the effect's own lag, and keeps its sign in at least 2/3 of windows |

The engine never returns "causal".

The output also contains:

- a contemporaneous PC skeleton with v-structures and separating sets;
- regime-dependent correlations;
- `explained_by`, a list of variables that remove the association;
- assumptions and limitations, attached to the output.

`counterfactual` gives a linear-SEM estimate with its standard error, labelled `model_based_counterfactual`.

In tests, x→y and z→w are candidates. w↔v, which share the driver z, are not.

## Pattern discovery and the ten-step evaluation

Methods:

- k-means states on standardized causal features;
- n-gram mining of U/D/F move symbols;
- robust-z anomalies;
- rare tail events (continuation and reversal);
- pairwise feature interactions;
- random-search symbolic regression with a size penalty;
- regime clustering with a transition matrix. This is a k-means proxy, not a fitted HMM, and is labelled so.
- z-normalized similarity search. Its neighbours end before the query and do not overlap it.

Evaluation steps (`discovery.EVALUATION_STEPS`):

1. Define the candidate as a rule.
2. Split chronologically 60/20/20 with a 20-bar embargo.
3. Measure the in-sample edge.
4. Compare with the baseline.
5. Test significance.
6. Check validation.
7. Measure once on test.
8. Apply BH over the batch.
9. Check stability over four train windows.
10. Give a verdict with reasons.

Only train data fits or ranks a candidate.

## Strategies, DNA and generation

A strategy is a JSON spec with these parts:

- `long_when` and `short_when`, each an AND list of conditions. A condition is one of:
  - a feature compared with a value or another feature;
  - a cross;
  - a chart event;
  - a move sequence;
  - a regime;
  - a logistic model;
  - a symbolic expression;
  - a tabular RL policy;
  - a verified Infinity finding (`finding`, since Infinity M15): a frozen `next_ret` equation from the Infinity knowledge store, evaluated causally at each bar's close and compared with `>` or `<` a threshold. See `INFINITY_STRATEGY_DNA.md`. Its complexity adds its coefficient count; specs without it keep their fingerprints.
- `exit`: `stop_atr`, `target_atr` and `max_bars`.
- An optional `filters.htf_trend`.

Limits: at most 6 conditions per side, and complexity at most 24.

The fingerprint is the SHA-256 of the canonical spec, ignoring `name`. That fingerprint is the immutable **version id**. A child registered with a known parent joins the parent's `strategy_id`, which forms the lineage. Status is an append-only event log:

`draft → backtested → validated → adversarial_survived | adversarial_broken → (human) paper_candidate`

There is no live status. `promote(..., "live")` raises `LivePromotionRefused` and writes an audit record.

Generators: rule-based, genetic algorithm, (μ+λ) evolution strategy, Gaussian-process Bayesian optimisation (expected improvement), L2 logistic regression, tabular Q-learning (research only), hybrid (event plus model filter), pattern-based, symbolic-regression-based, and multi-timeframe.

The objective is train Sharpe scaled by trade count, minus 3× max drawdown, minus 0.02 × complexity, so profit alone does not win. Generators are seeded, and each proposal records its method, seed and parents. A `skip` callback consults negative knowledge before any backtest.

## Backtester

Prices are BID candles. Fill rules:

| Order | Fills at |
| --- | --- |
| Long entry | ask, which is bid plus spread |
| Short exit | ask |
| Signal at bar *i* | open of bar *i + delay*, where delay ≥ 1 |

Exit rules:

- Stop and target are fixed from ATR at the signal bar.
- When both are touched in one bar, the stop is assumed first.
- A gap through the stop fills at the open.
- Stops pay slippage; targets do not.
- Commission is charged per side.
- One position at a time.

Every trade records its id, signal, entry and exit indices, prices, SL/TP, size, PnL, R, MAE/MFE and exit reason.

Metrics: Sharpe, Sortino, max drawdown, profit factor, win rate, expectancy in R, consecutive losses, VaR/CVaR and exposure. Each result has a `result_hash`; equal inputs give an equal hash.

## Visual backtest

`chart_payload` builds markers only from `BacktestResult.trades`. `verify_payload` then re-checks the marker set, indices, prices, SL/TP, size and PnL against the records and candle times. It also confirms that no fill happens on or before its signal bar, and that each target fill is inside its exit candle.

| Feature | Implementation |
| --- | --- |
| Replay | re-runs `Simulator.step()` one candle at a time, so it uses the same code path as the result |
| Multi-timeframe sync | each lower bar maps to the last *closed* higher bar |
| Comparison | `compare` |
| Offline view | `render_html` writes a self-contained SVG page with a replay slider and no network |
| Android | Quant Lab draws candles, entry/exit markers, dashed SL/TP lines, size and R per trade, a replay slider and the equity curve from the same payload, and shows whether the chart matched the records |

## Adversarial testing

`adversarial.attack` re-runs the real backtester under each of these conditions:

- out-of-sample (validation and test);
- train-to-test degradation;
- deflated Sharpe, using the effective number of trials;
- ±10 % and ±20 % on every numeric parameter;
- each trend regime;
- 2× and 3× spread;
- 0.05 ATR slippage;
- 2- and 3-bar delay;
- 30 % of fills missed (liquidity);
- 3× volatility shock in the last third;
- 1 % corrupted closes;
- five-window walk-forward;
- trade-order Monte Carlo (drawdown and losing-streak distributions);
- consecutive-loss limit and drawdown limit;
- per-parameter sensitivity.

The report carries the seed, costs, dataset, strategy fingerprint and a `report_hash`. Re-running it gives the same hash.

Effective trials are N / (1 + (N−1)·ρ̄), where ρ̄ is the mean correlation of the trial strategies' train returns. Counting near-duplicate mutations as independent tries would reject every strategy whatever the evidence.

## Portfolio

`portfolio.analyze` reports:

- correlation, and stress correlation on the worst 10 % of equal-weight bars;
- position overlap and exposure by instrument;
- Sharpe, Sortino, max drawdown and VaR/CVaR for each strategy;
- five allocations — equal, inverse volatility, risk parity, minimum variance and max Sharpe with shrunk means — all long-only and summing to one, each with its risk contributions;
- rolling inverse-volatility weights, which use past bars only.

Static allocations are in-sample and are labelled so.

## Continuous discovery loop

`DiscoveryEngine.start(CycleConfig)` runs these sixteen steps on a background thread:

1. Load the dataset.
2. Apply the quality gate; a rejected dataset stops the cycle as `rejected_data`.
3. Check features for look-ahead.
4. Chart scan.
5. Pattern discovery.
6. Causal research.
7. Form hypotheses.
8. Deduplicate and check negative knowledge.
9. Prioritise, simplest first.
10. Generate strategies.
11. Run train backtests and register DNA.
12. Validate and test with BH over strategies.
13. Adversarial testing of the top validated strategies.
14. Risk research.
15. Portfolio.
16. Record negative knowledge and report.

Steps 4–6 run in parallel, as do the generators and the attacks. A semaphore enforces `THANOS_RESEARCH_PARALLEL`.

How a cycle behaves:

- **Timeouts and retries:** each step has a timeout and one retry.
- **Checkpoints:** state is saved to `research_cycles` after every step.
- **Cancellation:** `cancel` stops the cycle at the next step or loop boundary.
- **Recovery:** after a failure or interruption, `resume` continues from the last completed step.
- **Data:** the engine reads only stored datasets (`data_mode: offline_historical`). Live data is not part of it.

The ten agents are listed by `GET /api/v1/discovery/agents`. Each owns specific steps.

## Governance

| Area | Rule |
| --- | --- |
| Datasets | content-hashed and versioned, with lineage |
| Records | append-only; ORM hooks refuse update and delete on experiments, negative knowledge, DNA, status events, patterns and audit rows |
| Experiments | record dataset hash, split, parameters, seed, git commit, model parameters, metrics, verdict and reasons; `verify_experiment` re-hashes them |
| Splits | train, validation and test are separated with an embargo; leakage is checked by `check_split_leakage` and `check_lookahead` |
| Multiple testing | BH everywhere; deflated Sharpe in adversarial testing |
| Rejections | every rejection lists its reasons |
| Audit | `research_audit` logs each step, transition, refusal and import |
| Promotion | no automatic promotion. A human can nominate `paper_candidate` only after `adversarial_survived`. Live trading stays disabled by the settings validator. |

## Configuration

| Variable | Meaning |
| --- | --- |
| `THANOS_RESEARCH_DATA_PATH` | Directory for datasets and the default SQLite store. Unset → `not_configured` (503 on data routes). |
| `THANOS_RESEARCH_URL` | Optional SQLAlchemy URL for research records; Alembic `0003_research` creates the same tables. |
| `THANOS_RESEARCH_PARALLEL` | Concurrent research tasks (1–32, default 4). |
| `THANOS_RESEARCH_MAX_BARS` | Largest dataset a request or cycle may load (default 200 000). |

## Known limits

- No real-market run was possible here: the archive returned 429.
- Regime states use k-means, not an HMM.
- RL is a tabular research toy.
- A step timeout abandons the worker thread but cannot kill it.
- The API is not authenticated (Module 13).
- Static portfolio weights are in-sample.
- Survivorship is checked only through dataset metadata.

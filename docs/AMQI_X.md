# AMQI X — offline market scientist (Phase 12)

Module 11 in `docs/MODULE_REGISTRY.md`. Code lives in these places:

- `research/amqi_x/`
- `backend/app/api/v1/amqi.py`
- `backend/app/services/amqi_runtime.py`
- the workflow task `amqi.research.run` in `ai/workflows/adapters.py`
- the Alembic migration `0007_amqi`
- the **AMQI X** section of the Android Quant Lab, which the `amqi` navigation route also opens.

AMQI X ranks research questions, runs studies on stored historical bars, grades what it finds against nulls, and records every result with provenance. It has no order path, and it does not produce trade signals. A candidate strategy from it is research only.

## 0. What it reuses

There is no second database, backtester, discovery engine, AI gateway, workflow engine or detector set.

| Reused | From |
| --- | --- |
| Versioned datasets, the quality gate, features, the candle backtester, BH/Holm, the deflated Sharpe ratio, the research ledger and negative knowledge | `research/discovery/` (Phase 08) |
| Structure, liquidity and regime detectors, the evidence ladder (`validation.validate` and `classify`), the adversarial challenge, cross-market study, closed-bar MTF alignment | `research/intelligence/` (Phase 09) |
| Long-running work: retries, timeouts, idempotency, events | `ai/workflows/` (Phase 10) |
| Data acquisition (Binance, Dukascopy, MT5 exports) | `research/quant/` (Phase 11) |
| Provider registry and router, used for narration only | `ai/` (Module 02) |

AMQI X adds seven tables in the same database:

- `amqi_records`
- `amqi_lineage`
- `amqi_transitions`
- `amqi_trials`
- `amqi_holdout_access`
- `amqi_decisions`
- `amqi_programs`

## 1. Provider independence and modes

`research/amqi_x/modes.py` defines the modes and what a model is allowed to do in each.

| Mode | Core research | Narration |
| --- | --- | --- |
| `full_offline` (default) | runs | refused (409 `amqi_narration_disabled`) |
| `local_ai` | runs | only through the selected `ollama` or `vllm` provider |
| `selected_provider` | runs | only through `THANOS_AMQI_PROVIDER` / `THANOS_AMQI_MODEL` |
| `hybrid` | runs | the selected provider; core never waits for it |

No module under `research/amqi_x/` imports a provider SDK or `ai.providers`. An AST check in `test_phase12.py` enforces this. Every study, test, backtest and grade runs with no provider configured.

A model may only narrate, interpret, document or describe a stored record. Before `POST /amqi/narrate` calls the gateway, it checks that the registry would route to the configured provider and model. After the call it checks that the route the gateway reports is that same pair. A different provider is refused (409 `amqi_provider_mismatch`), and the request is never silently switched.

`verify_narration` flags a narration in two cases:

- it contains a number that the record does not hold (rounding is tolerated);
- it uses a forbidden phrase: "guaranteed", "profitable", "buy now", "sell now" or "risk-free".

The narration is returned with those flags. It never changes the record.

## 2. Research Director

`research/amqi_x/director.py` is deterministic. It enumerates study × dataset opportunities and scores each one on these factors:

- novelty
- information gain
- uncertainty
- data availability
- feasibility
- relevance
- independent validation
- expected value (of information)
- cost, with a negative weight

Profit, return, PnL and Sharpe are refused as factors (`FORBIDDEN_FACTORS`), and a test checks this.

Every plan item writes a decision row with its score breakdown and reasons. A dataset that is too short for a study becomes a data recommendation that names the bars needed. It is not run.

A program is a Phase 10 workflow (`amqi.program`, task `amqi.research.run`, capability `amqi`, permission `research_compute`, no external access). Each worker call runs studies until `THANOS_AMQI_BATCH_SECONDS` is reached, always at least one. After each study it saves the cursor and the results, then returns Pending, and the engine polls again.

Programs also behave as follows:

- Pause and cancel are honoured between studies.
- Resume re-queues the same program.
- A program whose config hash matches an earlier one returns that program instead of creating a duplicate.
- `THANOS_AMQI_MAX_PROGRAMS` limits active programs (429 above it).
- `THANOS_AMQI_MAX_STUDIES` limits the studies in a program.

## 3. Engines

| Engine | File | Method |
| --- | --- | --- |
| Motifs | `motifs.py` | Exact z-normalised matrix profile (STOMP) at 12, 24 and 48 bars on the training split. A long split is profiled over its most recent 8000 windows, recorded as `profile_from`. A test checks it against brute force. DTW (Sakoe-Chiba) only describes warping. |
| Market grammar | `grammar.py` | Phase 09 events mapped to 9 tokens (compression, expansion, breakout, rejection, retest, continuation, reversal, failed_breakout, volatility_shock), then frequent ordered n-grams with a gap limit. |
| Market genome | `genome.py` | 16 descriptive features per window, k-means regimes with split agreement, distance, similarity search across the library, and novelty against stored genomes. |
| Anomalies | `anomalies.py` | Robust z-scores, an isolation forest, kNN distance and surprisal, classified as data_error, market_event, structural_change, statistical_anomaly, potential_research_opportunity or unknown. The rule for each class is written in `CLASSES`. No news or calendar data exists, so a market event's cause stays unknown. |
| Hypothesis Lab | `hypothesis_lab.py` | 7 deterministic generators: conditional, interaction, regime, rule_induction, symbolic, temporal and replication. Formal specs with thresholds frozen from the training split. Outcomes are 12-state lifecycle transitions, each recorded with a reason. |
| Causal ladder | `causal_ladder.py` | Climbs from none through correlation, predictive (Granger) and conditional (stable over 3 periods, volatility regimes and lags 1, 3 and 5) to causal_hypothesis (a counterfactual check). `independently_supported` needs a second dataset. Observational data never yields "causes". |
| Cross-market and MTF | `markets.py` | Up to 6 user-selected instruments: lead/lag, volatility transmission (Granger on \|r\| with Bonferroni), correlation by period, regime synchrony (kappa) and a common factor. MTF uses only timeframes at or above the dataset's own; lower ones are refused. Higher timeframes are built with Phase 09 `align_closed`, so they are point-in-time. |
| Strategy evolution | `evolution.py` | NSGA-II over sharpe, drawdown, trade sufficiency, consistency and simplicity. A MAP-Elites archive, near-duplicate removal (Jaccard ≥ 0.8), complexity ≤ 8, a validation-split check, PBO and a DSR that uses the ledger's trial count. The results are candidates. Nothing is promoted, and synthetic data never yields a candidate. |
| Adversarial | `adversarial.py` | The Phase 09 challenge plus 15 more tests (§5). |
| Time machine | `time_machine.py` | Reconstructs the state at bar *i* from bars ≤ *i* and from knowledge recorded before `as_of`. A leak check recomputes the state after truncating later bars. Also counterfactual outcomes and replay. |
| Synthetic universe | `synthetic.py` | 14 labelled scenarios, null calibration and a positive control. |

## 4. Validation (study.py, rigor.py)

Data layout, chronological:

```
| research region: Phase 09 train / validation / test | sealed holdout (15%) |
```

- **Discovery** sees only the training split. The validation and test splits grade the result.
- **The holdout** is read only to confirm a finding that is already `out_of_sample_validated`.
  - Each read is written to `amqi_holdout_access`.
  - After 25 distinct configurations have read it (`HOLDOUT_BUDGET`), the holdout is reported as no longer untouched.
- **Events** are thinned to at least `horizon` bars apart, so forward windows do not overlap.
- **Magnitude outcomes** are the absolute log move divided by the training scale, minus a training-split baseline mean.
  - The baseline is taken per cell. The cell is the bar's volatility state, plus the UTC hour for intraday data (bars shorter than 4 h). A cell with fewer than 30 training values falls back to its state mean.
  - Dividing by the ATR at the event made noise look predictive. Random walks showed this.
  - The hour is a precaution, because absolute moves are seasonal by session. On EURUSD M1 it lowered `preliminary` results from 10 to 6 and changed no higher grade.
- **Inactive bars** have no range and no volume, like the flat candles Dukascopy serves for a closed market. They are never events, and they are excluded from the magnitude baseline.
  - The first real-data run lacked this. On EURUSD M1, 3,062 flat weekend bars (17.7%) pulled the baseline down, so any sequence forming in active hours looked like a larger move.
  - That produced 6 `walk_forward_validated` and 1 `out_of_sample_validated` grammar results.
  - With the exclusion, none remain.
- **Signed outcomes** are the Phase 08 forward move in ATR units. They are undefined where the ATR is below 0.1 × the median active training ATR. Wilder's ATR decays to about 1e-90 over a flat weekend, and the first real-data run produced an edge of −6e88 ATR from it.
- **Multiple testing**: Benjamini–Hochberg with m = max(batch size, effective trials in the ledger).
  - Effective trials cluster near-identical event sets (Jaccard ≥ 0.8).
  - A repeat of a config hash is stored with `repeat_of` and not counted again.
  - Running more experiments can therefore only tighten the correction. Repeating an experiment never raises a grade.
- **Other tools**: PBO (CSCV), the deflated Sharpe ratio, purged and embargoed CV, and walk-forward. All live in `rigor.py`.
- **Grade cap**: a record on a synthetic series is capped at `experimental`, and it is labelled SYNTHETIC in the API and in Android.

## 5. Adversarial tests

Each test is recorded with these fields:

- id and method
- dataset
- expected and actual
- `pass`, `fail` or `not_applicable`
- numbers
- an explanation

Tests added to the Phase 09 set:

- data_timezone_grid, data_duplicate_candles
- placebo_matched, temporal_perturbation, extreme_conditions_excluded
- spread_slippage_latency, selection_bias, multiple_testing, feature_removal
- missing_data_blocks, timezone_shift, duplicate_candle_injection
- randomized_control, source_change
- survivorship, which is not applicable because no delisted instruments are held

The challenge runs on every hypothesis, motif and grammar finding whose signed outcome reaches `statistically_supported`. The record is stored with the grade after the challenge, and the challenge is linked to it as a child.

A direction-free (magnitude) finding is not challenged, because the tests measure a signed edge. It therefore cannot reach `robust_under_adversarial_testing` (`KNOWN_ISSUES.md`).

A failure in a CRITICAL test rejects the finding. Any other failure moves it down one grade. A finding reaches `robust_under_adversarial_testing` only from `walk_forward_validated`, with at least 12 applicable tests and no failure. A synthetic finding never reaches it.

## 6. Calibration (measured, not assumed)

`synthetic.calibrate` runs the hypothesis, motif and grammar engines on three null scenarios: random_walk, fat_tails and volatility_clustering. It also runs one positive control: AR(1) with phi 0.3 at horizon 1.

A run passes only if all of these hold:

- no null result reaches `out_of_sample_validated`;
- at most 5% of null results reach `statistically_supported`;
- the positive control is detected.

At this checkpoint the test run gave these figures:

- 992 null tests
- 0 false out-of-sample findings
- supported share 0.000
- positive control detected in 18 of 60 hypotheses

A calibration record stores the code version, so a later code change needs a new run.

## 7. Knowledge library and negative knowledge

`knowledge.py` stores 18 record kinds. Each record carries:

- source, dataset@version, instrument, timeframe and series
- code version and config hash
- evidence grade and confidence
- limitations
- a SHA-256 over the canonical record

Records are immutable: an ORM hook refuses UPDATE and DELETE, and `verify` recomputes the hash. Lineage edges come from a fixed set of relations.

Rejections are mirrored into the Phase 08 negative-knowledge table (`record_negative`). Before a hypothesis or a strategy genome is tested again, `known_failure` is checked. An identical rule that already failed on data reaching at least as far is skipped, while newer data is a reason to test it again. The prompt was truncated at "15.1 Negative Knowledge Engine", so nothing beyond this reuse was built (`KNOWN_ISSUES.md`).

## 8. API (`/api/v1/amqi`)

Read routes:

- `status`, `policy`, `opportunities`
- `programs` and `programs/{id}`, which include decisions
- `knowledge` and `knowledge/{id}`, which include `verified`, lineage and transitions
- `hypotheses/{id}/transitions`, `lifecycle`, `trials` (with holdout uses), `decisions`, `genomes/similar`
- `synthetic/scenarios`, `calibration`

Write routes:

- `POST programs` and `POST programs/{id}/{pause|resume|cancel}`
  - These are allowed only from loopback or `THANOS_WORKFLOW_TRUSTED_NETWORKS`.
  - They return 503 without the workflow engine.
- `POST time-machine`, which reaches at most 5000 bars back and 500 bars forward
- `POST synthetic`, where `save` is trusted-only
- `POST narrate`

Without `THANOS_RESEARCH_DATA_PATH`, `status` reports `not_configured`, and the data routes return 503.

## 9. Limits that stay

- Inputs are historical OHLCV bars only. There is no order flow, news, calendar, sentiment, bid/ask or tick data.
- "Causal" means a causal hypothesis that survives the ladder's checks. It is never a proven cause.
- The p-values assume the null models in `rigor.py`. A real market can break them in ways the calibration scenarios do not cover.
- Study cost is bounded by `MAX_WINDOWS`, `MAX_HYPOTHESES`, `MAX_POPULATION` and `MAX_GENERATIONS`. Each worker call is limited by the step timeout (120 s).

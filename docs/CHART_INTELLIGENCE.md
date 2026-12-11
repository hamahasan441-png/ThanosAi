# Chart intelligence and market learning (Phase 09)

`research/intelligence/` builds on `research/discovery/` (Phase 08). It reuses that phase's dataset store, quality gate, statistics, causal layer and database. It reads stored historical bars only. It places no orders and changes no trading parameter. A finding reaches trading code only through the advisory interface described below, and that interface refuses live execution.

## Point-in-time rule

Every chart event is an `EventRecord` (`events.py`) with these fields:

| Field | Meaning |
| --- | --- |
| `index` | the bar the event refers to |
| `confirm` | the first bar at whose close the event is knowable |
| `known_at` | the close time of `confirm` |

Statistics, charts, replays and hypotheses all read `confirm`/`known_at`. `annotations.consistency_check` re-runs each detector on the data truncated at each sampled bar. It fails if any event known by then is missing or different. The check passes for structure, liquidity, support/resistance and candles (`test_phase09.py`).

Two lookahead bugs were found by that check and fixed: range breakout acceptance and liquidity acceptance used bars after the end of the data. Higher timeframes use only closed higher bars (`mtf.TemporalContext`).

## Modules

| Module | What it does |
| --- | --- |
| `structure.py` | Detects market structure with written rules (`ALGORITHMS`): <ul><li>internal and external swings;</li><li>HH/HL/LH/LL;</li><li>BOS/CHoCH/MSS;</li><li>displacement;</li><li>compression and expansion;</li><li>ranges, breakouts, failed breakouts and traps;</li><li>impulse and corrective legs;</li><li>exhaustion.</li></ul> |
| `liquidity.py` | Measures behaviour at reference levels (previous day/week, sessions, swings, equal highs/lows): <ul><li>sweeps, acceptance, failed grabs;</li><li>untouched pools.</li></ul> It describes price behaviour only. Order flow is not observed. |
| `zones.py` | Finds order-block candidates, breakers, FVGs and volume imbalances. Tracks mitigation and measures reactions against random control zones. |
| `sr.py` | Builds support and resistance levels from clusters of confirmed swings. Records rejections, breaks, role reversals, decay and HTF confluence. |
| `candles.py` | Classifies candle anatomy and named candles. Mines feature combinations on the training split; every combination that met support counts in the correction. |
| `regimes.py` | Labels regimes with several methods: <ul><li>rule states: trend, volatility, variance-ratio behaviour, breakout/reversal environment, abnormal bars;</li><li>a Gaussian HMM (forward filter only);</li><li>volatility CUSUM;</li><li>M23: PELT change points on log volatility and on standardised drift (retrospective), BOCPD (causal, with the bar each change was known at), and `timeline()`, which returns all of these as timestamped lanes.</li></ul> |
| `mtf.py` | Builds the closed-bar higher-timeframe context. `combo_study` compares an LTF event with and without an HTF condition. |
| `patterns.py` | Runs pattern discovery without trader names: SAX motifs (with a purged k-fold check of the whole procedure), DBSCAN states, precursors of large moves, and event sequences. |
| `validation.py` | Assigns the evidence ladder (below). |
| `profiles.py` | Builds the market behaviour profile: <ul><li>volatility, hours, sessions (DST via `zoneinfo`), weekdays;</li><li>persistence (Hurst, autocorrelation, variance ratio);</li><li>breakouts, reversals, gaps, spread, excursions;</li><li>regimes, correlations.</li></ul> BH is applied over all tests. The version is a hash of dataset, code and algorithm. |
| `crossmarket.py` | Analyses instrument pairs: <ul><li>inner-join alignment;</li><li>correlation with a Fisher CI, rolling correlation;</li><li>lead-lag (selected on 70%, confirmed on 30%), Granger both ways;</li><li>divergences, breakdowns, anomalies.</li></ul> It never labels anything causal. |
| `observations.py` | Turns events into indicators for the Phase 08 causal layer. Nested OLS F-tests check whether an event adds information beyond baseline features. |
| `hypotheses.py` | Generates hypotheses from fixed templates and decides each one with Welch per split and BH. Records retest reasons. A rejection becomes negative knowledge. |
| `challenge.py` | Runs 14 adversarial tests. Each test reports passed / failed / not_applicable with its numbers. |
| `memory.py` | `IntelligenceStore` adds append-only tables to the Phase 08 database. Only jobs and schedules are mutable. |
| `annotations.py` | Holds annotation kinds, replay, the chart payload, and offline HTML (inline SVG, no network). |
| `ranking.py` | Produces seven research-priority lists, each with explained criteria. |
| `report.py` | Builds a 19-section report from stored records only, hashed. Renders Markdown and HTML. |
| `interface.py` | Provides the advisory research context. This is the only path to trading code. |
| `orchestrator.py` | Runs manual research, autonomous scans, acquisition jobs, schedules and recovery. |
| `acquire.py` | Acquires historical Dukascopy data explicitly. Raw files are hashed and never overwritten. |
| `sessions.py` | Defines session conventions and the 17:00 New York day roll. |

## Evidence ladder

Levels: `experimental`, `preliminary`, `statistically_supported`, `out_of_sample_validated`, `walk_forward_validated`, `robust_under_adversarial_testing`, plus `rejected`, `inconclusive` and `requires_more_data`.

The rules are in `validation.LADDER_RULES`. Since method 9.2, `out_of_sample_validated` needs three things:

- the same sign on validation and on the untouched test split;
- a combined one-sided out-of-sample p (Stouffer, in the training direction) below alpha;
- the finding fires on no more than half of all bars.

Only `challenge.challenge` sets `robust_under_adversarial_testing`.

A strategy cannot cite a pattern whose evidence is unknown or below `out_of_sample_validated` (`IntelligenceStore.link`).

Hypothesis acceptance uses the same combined out-of-sample rule.

## Lineage

`LINEAGE_EDGES` allows only these links:

- observation → pattern
- observation → hypothesis
- pattern → hypothesis
- hypothesis → experiment
- pattern → experiment
- experiment → finding
- finding → strategy
- pattern → strategy

`ancestry` and `descendants` walk the graph.

## Jobs

Job kinds: `manual`, `autonomous_scan`, `acquire`.

Manual research has eleven steps:

1. load
2. verify data
3. profile
4. chart intelligence
5. regimes
6. multi-timeframe
7. patterns
8. hypotheses
9. cross-market and causal
10. adversarial
11. report

Every stage writes a checkpoint. Pause, resume and cancel take effect at stage boundaries. Jobs left `running` by a dead process are re-queued at start-up.

Limits (no job is unlimited):

| Limit | Value |
| --- | --- |
| workers | `THANOS_RESEARCH_MAX_JOBS` |
| memory | `THANOS_RESEARCH_MAX_RSS_MB` |
| wall time | `THANOS_RESEARCH_JOB_SECONDS` |
| bars | `THANOS_RESEARCH_MAX_BARS` |
| instruments per scan | at most 50 |
| schedule interval | at least 300 s |

An identical configuration that is already queued, running or paused is not queued twice.

An autonomous scan runs these stages:

1. Select the universe (include/exclude).
2. Queue research, reusing completed jobs.
3. Compare instruments pairwise.
4. Rank.

## API

The prefix is `/api/v1/intelligence`. Routes and errors are in `docs/API_CONTRACTS.md`. M23 adds `POST /intelligence/regimes/timeline` (see `QUANT_LAB.md` §14): it reads only the dataset's research rows before any active Infinity holdout. Without `THANOS_RESEARCH_DATA_PATH` every route returns 503 `research_not_configured`.

## Android

Quant Lab → Market Intelligence (`intelligence` route) shows:

- dashboard sections A–I;
- manual research with a depth choice;
- scan, start, pause, resume and stop;
- per-job pause, resume and cancel;
- seven rankings;
- reports;
- an annotated chart with replay, which follows these rules:
  - only marks known by the replay candle are drawn;
  - retrospective labels appear only at the last candle;
  - tapping a finding moves the replay there.

JSON types stay inside `:core:network`.

## Real-data run (2026-12-09)

This run used public data from a single source: **real historical crypto spot data from Binance, not XAUUSD or FX**. Dukascopy returned HTTP 429 and closed tunnels from this environment again.

Method:

- Source: `https://data-api.binance.vision/api/v3/klines`, 1h, 2024-12-01 to 2025-12-01, 8761 bars each for BTCUSDT and ETHUSDT. Prices are trade OHLC, not bid/ask.
- Every raw response was stored with its SHA-256 in a raw manifest. The manifest hashes are `10b84098…` (BTC) and `785ed9d7…` (ETH).
- Bars were imported through `parse_csv` and `DatasetStore.save`.
- Both datasets were accepted, with `price_jump` (6 and 5) and `range_outlier` (1) warnings kept as given.
- The data and the store are in the session scratchpad and are not committed.

Jobs were run at commit `42a03ed`. Their records carry `code_version` `68cdf969a4fd`, because that was the commit's id before the branch was rebased onto `main`; the tree is the same (`a8f8569d33…`).

| Job | Wall time | Peak RSS |
| --- | --- | --- |
| BTCUSDT standard | 20.0 s | 129 MB |
| BTCUSDT deep | 21.7 s | 620 MB |
| autonomous scan | 1.7 s | n/a |
| two quick child jobs | about 10 s each | n/a |

What the stored records say:

- **Profile.**
  - BTC and ETH show no significant return persistence (BTC Hurst 0.48).
  - Mean hourly return does not differ by hour (BTC F-test p = 0.67, ETH p = 0.70).
  - Absolute hourly move does differ by hour (BTC p = 6e-63, ETH p = 7e-46). This is volatility seasonality, not a directional effect.
- **Hypotheses.** 21 were tested, with these outcomes:

  | Outcome | Count |
  | --- | --- |
  | inconclusive | 15 |
  | rejected | 3 |
  | requires_more_data | 2 |
  | accepted | 1 |

  - The accepted one is "absolute forward moves starting in the London session differ from other bars" on BTCUSDT:
    - train +0.716 ATR, q = 0.00075;
    - combined out-of-sample p = 0.036.
  - The same hypothesis was **rejected** on ETHUSDT, because validation reversed the sign.
  - All three rejections became negative knowledge.
- **Patterns.** 85 BTCUSDT evaluations:

  | Level | Count |
  | --- | --- |
  | inconclusive | 72 |
  | preliminary | 5 |
  | rejected | 3 |
  | statistically_supported | 1 |
  | out_of_sample_validated | 1 |
  | walk_forward_validated | 3 |

  - The validated ones are all precursors of large **absolute** moves: large body, expanded range, low RSI(14), London session. That is volatility clustering, a known property of price series. They are not directional and say nothing about profit.
  - `precursor_rsi14_low` has a validation edge of +0.001 ATR. Its level rests on the training and test splits.
  - None was adversarially challenged as a pattern.
  - The three event families that were challenged (MSS, liquidity sweep, breakout) were all `broken`.
- **Cross-market.**
  - BTCUSDT/ETHUSDT: contemporaneous correlation r = 0.795 (95% CI 0.787–0.802).
  - No lead-lag survived the out-of-sample confirmation.
  - The joint 5-lag Granger tests are significant both ways (q = 0.024 BTC→ETH, 0.017 ETH→BTC). Each lag alone failed out of sample, so they are reported as associations only.
  - The relationship is now marked `needs_revalidation`, because the data ends in December 2025.
- **Causal screen.** No chart event added information beyond the baseline features. The smallest q was 0.96 on BTCUSDT and 0.93 on ETHUSDT.

This run changed the code. It exposed four defects, which were fixed with tests before the final run:

- hypothesis acceptance on sign agreement alone;
- the same for pattern validation, plus a pattern covering 93% of bars;
- a breakout environment label that called random walks "breakout" about half the time;
- reports with a null `code_version`.

A fifth defect came from the scan: re-studied pairs were counted more than once in rankings.

None of this is a trading signal or a profitable opportunity. A strategy would need its own validated backtest with costs, and live execution stays refused.

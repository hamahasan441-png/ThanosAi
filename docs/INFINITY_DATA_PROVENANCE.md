# THANOS Infinity: data provenance

## Sources used

The first real-data cycles used three datasets. They were acquired with the Phase 11 acquisition pipeline and stored in the Phase 08 `DatasetStore`:

| Dataset | Version | Source | Rows | Instrument / timeframe |
| --- | --- | --- | --- | --- |
| `binance_btcusdt_h1` | `bbdb18eada6097d552b4` | Binance public kline archive (`data-api.binance.vision`) | 13,127 | BTCUSDT H1 |
| `binance_ethusdt_h1` | `403afcc70dfbfdc27450` | Binance public kline archive | 13,127 | ETHUSDT H1 |
| `dukascopy_eurusd_m1` | `e2a59b6d24136254879b` | Dukascopy datafeed (`datafeed.dukascopy.com`) | 17,280 | EURUSD M1 |

The version is a content hash recorded in each dataset's manifest, together with its quality assessment.

**Volume caveat.** Volume semantics differ by source. Binance volume is traded base-asset volume. Dukascopy volume is the feed's tick volume. Infinity gives both the dimension "volume" and does not compare their levels; ratios (`volume_rel`) are within one dataset.

No sentiment, news, calendar, order-book or fundamental data exist in the repository, and none were used or fabricated.

## What every record carries

Every Infinity record stores:

- the dataset label (`dataset_id@version`), the instrument, the timeframe and the series (`historical` or `synthetic`);
- `data_end`: the epoch second of the last bar used;
- `code_version`: for example `infinity-engine-1`;
- a configuration hash, which makes records idempotent;
- a SHA-256 record hash, which `verify()` checks;
- lineage edges to the question and the hypothesis;
- for replications, the other dataset's label and source.

Hypotheses also store a `reproducibility` block: the code version, the seed, the dataset and the method parameters.

## Reproducing a cycle

1. Load the same dataset versions.
2. Use the same `CycleConfig`, which is stored in the cycle's `report` record, and the active method parameters, which are stored as `method_parameters`.
3. Run `research.infinity.engine.run_cycle` against an empty store, because questions already explored are skipped.

**Caveat.** GP is bounded by wall-clock time (`gp_seconds`), so on another machine the number of generations, and with it the result, can differ. The sparse search and the information scan are deterministic for a given seed.

## M9 verification data and holdouts (CP-021)

Binance BTCUSDT and ETHUSDT H1 were acquired again on 2026-12-09 through the existing `AcquisitionService` (`data-api.binance.vision`; `api.binance.com` answered 451 from this network). They cover 2023-01-01 to 2024-12-31.

| Dataset | Version | Rows | Missing bars | Quality | Raw data hash |
| --- | --- | --- | --- | --- | --- |
| `binance_btcusdt_h1` | `6c553938382664886415` | 17,543 | 1 | accepted_with_warnings | `e0a47b97…8e298` |
| `binance_ethusdt_h1` | `d7ed9c6d23c83405187d` | 17,543 | 1 | accepted_with_warnings | `8e5ad291…0738e` |

The CP-020 versions (13,127 rows) are exact prefixes of these. The verification integrity stage refuses a candidate whose data is not an exact prefix of the version it is verified on (`version_substitution`).

Each version has a registered holdout from 2024-07-01 00:00 UTC (epoch 1719792000), 4,416 rows, bound to the version and its content hash, with a budget of 12 configurations. Only the holdout stage reads those rows, and every read is recorded. No route returns holdout rows.

## M10 real-data run (CP-022)

No data was acquired for M10. The cycles used the CP-021 versions above, cut at their registered holdouts (13,127 research rows each). Cross-asset features use the other instrument's bars at the same open time; Binance H1 bars of both instruments open on the hour in UTC, so the clocks agree (the clock check found the strongest correlation at lag 0). Two holdout configurations were used, one per instrument, for the pre-declared candidates; neither read was joint.

Calibration uses synthetic series only (`series: synthetic`). They are generated per seed, never stored as market data, and never mixed with historical datasets.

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

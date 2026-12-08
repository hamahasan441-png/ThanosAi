# AMQI X boundaries

AMQI X is a dedicated quantitative research subsystem. Phase 01 does not implement it.

The following are not in this repository and must not be invented:

- Liquidity-sweep or divergence detectors
- Historical sentiment
- Myfxbook or XM datasets
- Economic-calendar snapshots
- Signal scores, entries, stops, or performance numbers

When a later phase computes a result, that result has to carry its data source, timeframe, assumptions, and limitations. A missing source is an absent result, not a placeholder number.

Research, paper trading, and live execution stay separate. Live execution is hard-disabled in the backend settings validator.

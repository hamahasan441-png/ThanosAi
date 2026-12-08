# AMQI X boundaries

AMQI X is a dedicated quantitative research subsystem. It is still not implemented as a product.

Phase 08 added `research/discovery/`, which provides testable rules for these: liquidity sweeps, RSI divergence, structure breaks, order blocks, fair value gaps, volume profile, and related chart patterns. Each rule has a written definition and reports measured evidence on a stored dataset. See `docs/DISCOVERY_ENGINE.md`. A detector is a rule plus a measurement. It is not a signal score.

The following are still not in this repository and must not be invented:

- Historical sentiment
- Myfxbook or XM datasets
- Economic-calendar snapshots
- Live signal scores, entries, stops, or performance claims on real markets (no real-market discovery run has been recorded)

When a later phase computes a result, that result has to carry its data source, timeframe, assumptions, and limitations. A missing source is an absent result, not a placeholder number.

Research, paper trading, and live execution stay separate. Live execution is hard-disabled in the backend settings validator.

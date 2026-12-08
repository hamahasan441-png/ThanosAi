# Dukascopy and MT5 data contract

Phase 02 does not load market data.

## Historical bars (planned)

Dukascopy publishes historical tick and bar files for instruments including XAUUSD. A future research adapter may download those files. Every stored bar must record:

- source name (`dukascopy`)
- instrument
- timeframe
- retrieved-at timestamp
- the fact that the series is historical, not a live quote

No bar is written by this phase. The Quant Lab screen states that no prices are loaded.

## Live data

Live quotes require either:

- a Dukascopy feed the owner is authorized to use, or
- an MT5 bridge.

Neither exists. Module 12 keeps live trading disabled. The Android app has no order path and no price stream.

## FixTrader-style charts

A chart surface can be added later only after a real series is present. Phase 02 shows an empty research workspace instead of a simulated candle series.

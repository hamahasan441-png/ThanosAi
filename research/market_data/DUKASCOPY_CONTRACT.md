# Dukascopy and MT5 data contract

Historical minute candles can be read from the public Dukascopy `.bi5` archive.

- Code: `research/market_data/dukascopy.py`
- Route: `GET /api/v1/market/candles?symbol=XAUUSD&day=YYYY-MM-DD`
- Allowlist: EURUSD, GBPUSD, USDJPY, XAUUSD, XAGUSD
- Layout matches Foxtrader: `/datafeed/{SYMBOL}/{YEAR}/{MONTH_0}/{DAY}/BID_candles_min_1.bi5`
- A failed download returns an error. No substitute prices are written.

On 2026-12-08 the HTTPS archive returned HTTP 429 once, then HTTP 200 for XAUUSD 2024-01-03 (1440 minute bars, first open 2059.47). That single read is not a continuous feed and the bars are not stored in git.

`jetta.dukascopy.com` is not called. Foxtrader records that this host challenges non-browser clients.

Live MT5 quotes and orders are not implemented. Live trading stays hard-disabled.

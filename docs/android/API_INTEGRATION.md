# API integration

The only defined backend routes are `GET /api/v1/health` and `GET /api/v1/ready`.

The Android health interface exists in `:core:network` and is not called by the Phase 02 screens. Calling it would require a configurable base URL and a recorded result. Neither is wired here.

Streaming, model lists, agent runs, and market data endpoints are not defined. Screens that need them show a pending state.

Market data: see `research/market_data/DUKASCOPY_CONTRACT.md`. No bars are fetched.

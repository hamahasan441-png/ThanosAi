# API integration

The only defined backend routes are `GET /api/v1/health` and `GET /api/v1/ready`.

The Android health interface exists in `:core:network` and is not called by the Phase 02 screens. Calling it would require a configurable base URL and a recorded result. Neither is wired here.

Streaming, model lists, agent runs, and market data endpoints are not defined. Screens that need them show a pending state.

Market data: see `research/market_data/DUKASCOPY_CONTRACT.md`. No bars are fetched.

## Retrofit paths (fixed in CP-023)

`API_BASE_URL` already ends in `/api/v1/`, so annotation paths are relative (`"infinity/status"`). Six interfaces (AMQI, discovery, intelligence, quant, trading, workflow) had `"api/v1/..."` paths, which resolved to `/api/v1/api/v1/...`. They were corrected, and `InfinityApiTest` checks every interface by reflection. The Infinity endpoints are listed in `INFINITY_ANDROID.md`. M12 added `IdeaLabApi` (21 relative paths under `infinity/` and `ai/intelligence/`), checked by `IdeaLabApiTest` against unedited backend responses in `core/network/src/test/resources/infinity/idealab/`. Every provider response in those fixtures is MOCKED (an httpx MockTransport); none came from a real provider. M13 added `GET infinity/compute` to `InfinityApi` and `parallelism` and `isolation` to the cycle request, checked against an unedited backend response (`infinity/compute.json`). M14 added `GET infinity/templates` and an optional `templates` list on the cycle request, checked against unedited responses (`infinity/templates.json`, `record_model_test.json`, `hypotheses_template.json`). M15 added `GET` and `POST infinity/strategies`, checked against unedited responses (`infinity/strategies.json`, `strategy_started.json`, `strategy_refused.json`).


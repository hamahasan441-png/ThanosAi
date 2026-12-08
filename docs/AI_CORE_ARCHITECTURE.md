# AI core architecture

Phase 03 keeps the Phase 01 contracts and adds a gateway that calls a provider only when one is configured.

- `ai/core/contracts.py` — request, response, capabilities, URL rules.
- `ai/core/registry.py` — in-memory registry. It does not discover models by itself.
- `ai/routing/engine.py` — strategy selection among registered models.
- `ai/routing/fallback.py` — bounded retries, then the next provider.
- `ai/providers/openai_compatible.py` — HTTP chat completions client.
- `backend/app/services/ai_gateway.py` — reads `THANOS_*` settings and refuses to invent a reply.

`IMPLEMENTED_PROVIDERS` is `("openai_compatible",)`. That means the adapter code exists. It does not mean a live provider call has been accepted as a standing integration. `live_tested` on `GET /api/v1/ai/providers` stays false.

No API key is returned by the API or written into logs by the adapter `__repr__`.

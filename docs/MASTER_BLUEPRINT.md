# Master blueprint

THANOS AI is a single platform with one Android client, one backend, and a provider-independent core. Later capabilities are modules with explicit boundaries. Phase 01 records those boundaries and builds only the foundation.

## Product shape

People use the Android app. The app talks to the backend over HTTPS (HTTP only for the local debug hosts listed in the network policy). The backend is the policy point for tools, memory, research, and trading. Model calls go through `AIProvider` adapters selected by the router. Adapters do not exist yet.

External systems, when they are added, stay behind adapters:

- Model hosts: OpenRouter, xAI, OpenAI-compatible endpoints, LiteLLM, Ollama, vLLM
- Data: PostgreSQL, Redis, Qdrant, object storage
- Markets: research feeds, then a paper-trading adapter, then MT5 only behind the live-trading lock
- Optional later: a graph store for knowledge edges

Kubernetes is out of scope until operations require it. Compose is the local and first deployment shape.

## System map

```text
Android app
    |  HTTPS JSON, later SSE for token streams
Backend API  ---- structured logs --> collector (not deployed)
    |-- settings and auth boundary (auth not built)
    |-- AI router --> provider adapters (not built)
    |-- agents and tools (not built)
    |-- memory (not built)
    |-- research / AMQI X (not built)
    |-- paper trading | live trading (live path hard-disabled)
PostgreSQL, Redis, object storage, Qdrant (only Postgres and Redis are in Compose; neither is required to boot the API)
```

## Rules that apply to every later module

- Name the data source, timeframe, assumptions, and limits on any quantitative result.
- Do not invent a healthy dependency.
- Human approval is required before live orders, production deploys of self-written code, and security-policy edits.
- Research code cannot import the live order adapter. Paper trading cannot flip the live flag.
- Module status changes only in `docs/MODULE_REGISTRY.md`, with the vocabulary in that file.

## Phase 01 position

The backend can start, log JSON, validate configuration, and answer health and readiness. The AI package can validate requests and remember model metadata in memory. The Android app can show a dashboard whose backend status is "Not checked". Everything else in the vision is designed or planned and listed in the registry.

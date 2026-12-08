# Open-source integration architecture

THANOS stays the control plane. External projects are not imported in this phase.

## Boundaries

- Chat and routing stay in `ai/` and `backend/app/services/ai_gateway.py`.
- `ai/ecosystem/registry.py` is the decision record.
- `external_call` fails closed. There is no silent fallback to a fake completion.
- A later package is added only as an optional extra, pinned, and absent from the default image until its tests pass.
- Qdrant, Langfuse, OpenHands, and a browser worker, if approved later, run as separate processes. They do not share the API container's filesystem or the host Docker socket.
- PostgreSQL remains the system database. Qdrant is not a replacement for it.
- Redis stays the reserved queue. No new broker was added.
- Live trading stays hard-disabled in settings. No MT5 order path.

## Data flow that does not exist yet

```text
Android -> THANOS API -> StrategyRouter -> OpenAI-compatible adapter
                                              |
                                              optional later base URL (LiteLLM or a provider)

Phase 04 graph (LangGraph) is not wired. Phase 04 implemented a THANOS-owned planner instead of importing LangGraph.
Memory (Qdrant, Graphiti) is not wired.
Browser (Playwright) is not wired.
Traces (Langfuse) are not wired.
```

## Auth and network

No new service identity was created. No credential was copied into this commit. A future worker gets its own secret and a default-deny egress list. High-impact actions stay behind an approval that this phase does not implement.

## Upgrade and rollback

Rollback of this phase is reverting the Phase 03.5 commit. No database migration and no container volume were created. There is nothing to restore except git.

## AMQI X

No backtest engine was selected. VectorBT and NautilusTrader are blocked on license. LEAN is unevaluated. Historical bars still come only from the existing Dukascopy reader, on demand, and are not stored in git. This phase produced no price, sentiment, or performance number.

## Cognition loop

The loop OBSERVE, LEARN, HYPOTHESIZE, EXPERIMENT, VALIDATE, DISCOVER, REMEMBER, IMPROVE is a later design. Optuna is only a candidate for the EXPERIMENT step. No hypothesis was run. Production code, security rules, and trading policy still require a human change. The system does not modify itself.

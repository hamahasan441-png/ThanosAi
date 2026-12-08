# Open-source compatibility matrix

THANOS backend today: Python `>=3.10`, FastAPI, Pydantic v2, httpx, SQLAlchemy, an OpenAI-compatible adapter, `StrategyRouter`, the Phase 04 planner, and a SQL memory store. PostgreSQL is the intended server and was not migrated here. Redis is reserved. Android is a separate Gradle project. LangGraph, Qdrant, and Playwright are not installed. There is no browser worker.

No row below was installed. "Compatible on paper" means the language and license can fit later. It is not a passing test.

| Project | Runtime | Overlap | Owner | Fit |
| --- | --- | --- | --- | --- |
| LangGraph | Python | THANOS already has a planner. LangGraph is not imported. | THANOS planner | Paper fit. Not imported. |
| Pydantic AI | Python | Would duplicate LangGraph and THANOS contracts. | None | Rejected. |
| LiteLLM | Python proxy | Overlaps provider adapters, not the router. | THANOS `StrategyRouter` stays the router. LiteLLM is an optional upstream. | Paper fit behind the existing adapter. |
| Semantic Router | Go | Second router. | THANOS router | Rejected. |
| Qdrant | Rust server | SQL keyword memory exists. Qdrant does not. | Qdrant, later | Needs its own process. Not added to Compose. |
| Graphiti | Python | Would overlap Mem0. | Graphiti, later | One graph only. |
| Mem0 | Python | Overlaps Qdrant and Graphiti. | None | Rejected. |
| Playwright | Node or Python driver | No crawler exists. | Playwright, later | Do not put browsers in the API process. |
| Browser Use | Python | Uses Playwright. | Playwright owns the browser. Browser Use is a later isolated caller. | Not a second browser. |
| Crawl4AI | Python | Crawl, not browser control. | Unset until the attribution clause is accepted. | Not installed. |
| OpenHands | TypeScript at the inspected API snapshot | Future coding agent. | OpenHands, isolated | No Docker socket. |
| OpenCode | TypeScript | Second coding agent. | None | Rejected. |
| Langfuse | TypeScript service | Overlaps Phoenix. | Langfuse, isolated, without `ee/` | Not deployed. |
| Phoenix | Python | Same job as Langfuse. | None | Blocked by ELv2. |
| DeepEval | Python | Dev eval, overlaps Promptfoo. | Unset | License file not confirmed. |
| Promptfoo | TypeScript CLI | Dev eval. | Promptfoo for prompt tests | Not in the API process. |
| Pipelock | Go | Egress control. THANOS security policy stays the policy. | Unset | Not a substitute control. |
| Docling | Python | Overlaps MarkItDown. | Docling, later | Not installed. |
| MarkItDown | Python | Duplicate converter. | None | Rejected. |
| VectorBT | Python | Backtest. | None | Blocked by Commons Clause. |
| NautilusTrader | Python / Rust | Event backtest. | None | Blocked by LGPL-3.0. |
| LEAN | C# | Third engine. | None yet | Not tested. |
| MCP Python SDK | Python | No tool executor. | SDK, later | Phase 08. |
| Optuna | Python | No experiment log. | Optuna, later | No result claimed. |

Authoritative model routing remains inside THANOS. LiteLLM, if added later, is a base URL the current adapter can call. It does not choose the THANOS route.

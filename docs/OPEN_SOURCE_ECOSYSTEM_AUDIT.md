# Open-source ecosystem audit

Date: 2026-12-08. Base commit before this phase: `bd307f04bf42a38c14a97df7abb0678f0c820be7`.

Phase 01, 02, and 03 remain at their recorded status. This phase did not re-run pytest, Gradle, or a live provider call. No module moved to `VERIFIED`.

Nothing in this audit was installed. `SELECTED_FOR_INTEGRATION` is unused on purpose: an integration claim needs an install, a startup, and a test. Those did not happen here.

License text was read from each repository's LICENSE file unless a row says otherwise. Activity dates are recorded only when the GitHub repository API returned them before it rate-limited. Missing dates are not guessed.

## Decisions

| Project | Decision | Why |
| --- | --- | --- |
| LangGraph | SELECTED_FOR_LATER_PHASE | MIT at `92eb24ce4dce`. Future owner of agent orchestration in Phase 04. Not imported. |
| Pydantic AI | REJECTED | MIT at `7c31616ef508`. A second agent runtime next to LangGraph. THANOS already uses Pydantic for its own contracts. |
| LiteLLM | SELECTED_FOR_LATER_PHASE | MIT outside `litellm/enterprise/` at `670d58229b8f`. May be reached later through the existing OpenAI-compatible adapter. It does not own routing. |
| vLLM Semantic Router | REJECTED | Apache-2.0 at `711452ac8a04`. A second router would disagree with `StrategyRouter`. No measured gain was tested. |
| Qdrant | SELECTED_FOR_LATER_PHASE | Apache-2.0 at `9195906acdca`. Future vector store for Module 04. No container was added. |
| Graphiti | SELECTED_FOR_LATER_PHASE | Apache-2.0 at `736cc2a1bf96`. Future temporal graph. Not combined with Mem0. |
| Mem0 | REJECTED | Apache-2.0 at `50d6f4435b39`. Extra memory framework on top of Qdrant and Graphiti. |
| Playwright | SELECTED_FOR_LATER_PHASE | Apache-2.0 at `5c5b53596461`. Future browser owner. Backend image unchanged. |
| Browser Use | SELECTED_FOR_ISOLATED_SERVICE | MIT at `51b3cf3062e8`. API said push `2026-12-07`. Uses Playwright. Isolated worker later, not a second browser stack. Not running. |
| Crawl4AI | EVALUATE_FURTHER | Apache-2.0 text plus an attribution addendum in the same LICENSE at `4e4bab5d44a7`. API push `2026-11-30`. Not integrated until that extra clause is accepted. |
| OpenHands | SELECTED_FOR_ISOLATED_SERVICE | MIT at `866c20e34726`. API language TypeScript, push `2026-12-08`. Future coding sandbox. No host Docker socket. Not running. |
| OpenCode | REJECTED | MIT at `1eac5b253dd4`. API language TypeScript, push `2026-12-08`. A second coding agent. |
| Langfuse | SELECTED_FOR_ISOLATED_SERVICE | MIT Expat outside `ee/` paths at `c33fd4fe73a0`. API push `2026-12-08`. Observability owner. `ee/` is not shipped. Not deployed. |
| Arize Phoenix | BLOCKED | Elastic License 2.0 at `a1f9ef869a10`. The license forbids offering the software as a hosted or managed service. Not the observability owner. |
| DeepEval | EVALUATE_FURTHER | GitHub listed Apache-2.0 and push `2026-12-04` for commit `65ccce3dfb35`. The root path `LICENSE` was not one file. Not a runtime dependency. |
| Promptfoo | SELECTED_FOR_LATER_PHASE | MIT at `83fd78b23043`. API push `2026-12-08`. Dev-only prompt and red-team tests. Not in the backend image. |
| Pipelock | EVALUATE_FURTHER | Apache-2.0 core at `77b3884a6ada`. README says enterprise code is ELv2 and describes a Go egress proxy for HTTP, WebSocket, MCP, and A2A. Not installed. It does not replace THANOS security policy. |
| Docling | SELECTED_FOR_LATER_PHASE | MIT at `84b2d2ecf832`. Future document parser. Not installed. |
| MarkItDown | REJECTED | MIT at `06dd724d5ea9`. Overlaps Docling. |
| VectorBT | BLOCKED | `LICENSE.md` at `16eae937db92` is Apache-2.0 with the Commons Clause. Selling a product whose value derives substantially from vectorbt is excluded. No approval was given. |
| NautilusTrader | BLOCKED | LGPL-3.0 at `663695d39621`. No approval to link it into the distributable product. |
| QuantConnect LEAN | EVALUATE_FURTHER | Apache-2.0 at `58c3d0e53eae`. Large C# engine. Not installed and not tested. |
| MCP Python SDK | SELECTED_FOR_LATER_PHASE | MIT at `77001c96f950`. Future tool protocol. Not imported. |
| Optuna | SELECTED_FOR_LATER_PHASE | MIT at `a2b99b253771`. Future experiment search. No scientific result was produced. |

## What was not done

- No `pip install`, Docker pull, or service start.
- No latency, memory, or CPU comparison.
- No vulnerability database query. Rate limit stopped the unauthenticated GitHub API mid-audit.
- No live trading path. No prices. No backtest.
- Phase 04 was not started.

The machine-readable copy is `ai/ecosystem/registry.py`. `external_call` raises `EcosystemNotEnabled`.

# Open-source license audit

Inspected 2026-12-08 by reading LICENSE files through the GitHub API. This is not a legal opinion. Unclear or non-permissive terms are not imported.

| Project | License as read | Distribution note | Decision |
| --- | --- | --- | --- |
| LangGraph | MIT. Copyright 2024 LangChain, Inc. | Keep the copyright notice. | Later phase |
| Pydantic AI | MIT. Pydantic Services Inc. | Notice required. Rejected for product reasons, not license. | Rejected |
| LiteLLM | MIT outside `litellm/enterprise/`. That directory, if present, has its own license. | Do not vendor `enterprise/`. | Later, core only |
| Semantic Router | Apache-2.0 | NOTICE and change statements if modified. | Rejected |
| Qdrant | Apache-2.0. Appendix copyright 2026 Qdrant Solutions GmbH. | NOTICE if distributed. | Later phase |
| Graphiti | Apache-2.0 | NOTICE if distributed. | Later phase |
| Mem0 | Apache-2.0. Appendix copyright 2023 Taranjeet Singh. | Rejected as duplicate, not as a license block. | Rejected |
| Playwright | Apache-2.0. Portions Microsoft and Google. | NOTICE if distributed. | Later phase |
| Browser Use | MIT. Copyright 2024 Gregor Zunic. | Notice required. | Isolated later |
| Crawl4AI | Apache-2.0 text, then an extra attribution block naming UncleCode. | The extra block was not accepted. | Further evaluation |
| OpenHands | MIT. Copyright 2025 OpenHands contributors. | Notice required. | Isolated later |
| OpenCode | MIT. Copyright 2025 opencode. | Rejected as a second runtime. | Rejected |
| Langfuse | MIT Expat for content outside `ee/`, `web/src/ee/`, `worker/src/ee/`, and `packages/shared/src/server/ee/`. Copyright 2023-2026 ClickHouse, Inc. | Do not ship those `ee/` trees. Their license file was not copied here. | Isolated later, core only |
| Phoenix | Elastic License 2.0 | Cannot provide it to third parties as a hosted or managed service that exposes a substantial set of its features. License-key circumvention is forbidden. | Blocked |
| DeepEval | Not confirmed from a single root LICENSE file. GitHub metadata said Apache-2.0. | Do not add until the root license file is read. | Further evaluation |
| Promptfoo | MIT. Copyright Promptfoo 2025. | Dev tool only. | Later phase |
| Pipelock | Apache-2.0 for the core. Copyright 2026 Joshua Waldrep. README says enterprise builds are ELv2. | Do not ship enterprise bits. Core not installed. | Further evaluation |
| Docling | MIT. The Docling Contributors. | Notice required. | Later phase |
| MarkItDown | MIT. Microsoft Corporation. | Rejected as duplicate. | Rejected |
| VectorBT | Apache-2.0 with Commons Clause v1.0 in `LICENSE.md`. Licensor Oleg Polakow. The clause removes the right to Sell the software, including a paid product whose value derives substantially from vectorbt. | No approval. | Blocked |
| NautilusTrader | GNU LGPL-3.0 | Combined-work and relink obligations. No approval to link. | Blocked |
| LEAN | Apache-2.0. Copyright 2014 QuantConnect Corporation. | License is acceptable. Engine was not evaluated far enough to install. | Further evaluation |
| MCP Python SDK | MIT. Copyright 2024 Anthropic, PBC. | Notice required. | Later phase |
| Optuna | MIT. Copyright 2018 Preferred Networks, Inc. | Notice required. | Later phase |

Third-party dependency trees inside these projects were not audited. A later install must record that tree before the package enters the backend image.

# Implementation roadmap

Fifteen phases. Each phase ends in a checkpoint and stops. Phase 01 is done as a foundation, not as a finished module.

## What each prompt actually delivered

The prompts did not follow the original phase plan (kept below as history) after Phase 07. Phase numbers follow the prompts. Module numbers in `docs/MODULE_REGISTRY.md` are permanent and are not renumbered: a phase names the module it moved.

| Phase (prompt) | Delivered | Module moved | Version |
| --- | --- | --- | --- |
| 01 | Foundation, architecture, scaffolding | 13, 14 scaffolded | 0.1.0 |
| 02 | Android application foundation | 01 | 0.2.0 |
| 03 | AI core runtime and Dukascopy history reader | 02, 10 | 0.3.x |
| 03.5 | Open-source ecosystem audit (no installs) | none | — |
| 04 | Multi-agent control plane | 03 | 0.4.0 |
| 05 | Memory and knowledge | 04 | 0.5.x |
| 06 | Web intelligence read path | 05 | 0.6.x |
| 07 | Autonomous software engineering with Docker sandbox | 06 | 0.7.0 |
| 08 | Discovery and intelligence engine (offline research) | 10 | 0.8.0 |
| 09 | Chart intelligence and market learning | 10 (AMQI X groundwork; 11 stays DESIGNED) | 0.9.0 |
| 10 | Workflow and automation engine (`docs/WORKFLOW_ENGINE.md`) | 09 | 0.10.0 |
| 11 | Quantitative research lab: providers, acquisition, quality, lineage, experiments (`docs/QUANT_LAB.md`) | 10 | 0.11.0 |
| 12 | AMQI X offline market scientist (`docs/AMQI_X.md`) | 11 | 0.12.0 |
| 13–15 | Not started. Each starts only when its prompt arrives. | — | — |

Modules still DESIGNED or SCAFFOLDED after Phase 12: 01 Android (screens exist; not a finished client), 07 Tools and plugins, 08 Multimodal, 12 Trading and MT5, 13 Security (authentication and RBAC), 14 Observability, 15 Self-improvement. The Phase 10 workflow API depends on Module 13: approvals are limited to trusted networks until authentication exists.

## Original plan (Phase 01, kept as history)

| Phase | Prompt focus | Outcome required before the next prompt |
| --- | --- | --- |
| 01 | Foundation, architecture, scaffolding | This commit. Backend tests recorded. Android not compiled here. |
| 02 | Android application foundation | Build the existing client further. Record Gradle output. |
| 03 | AI core runtime | One real provider adapter, tested. Router fallback and cost still explicit if absent. |
| 04 | Multi-agent intelligence | Registry, supervisor, and human approval on side-effecting tasks. |
| 05 | Memory and knowledge | One store with export and delete. No invented recall. |
| 06 | Web intelligence | Search or browser path with citations and SSRF controls. |
| 07 | Autonomous software engineering | Edit loop with checkpoints and rollback. No silent production writes. |
| 08 | Tools and plugins | Schemas, permissions, sandbox. |
| 09 | Multimodal | One real file path, such as PDF text extraction, tested on a fixture. |
| 10 | Workflow engine | Queue, retry, and an approval gate. |
| 11 | Quantitative lab | Data interface that refuses missing sources. No sample prices disguised as history. |
| 12 | AMQI X | Detectors only against declared data. |
| 13 | Trading and MT5 | Paper path first. Live flag stays refused until the policy's three conditions exist. |
| 14 | Security hardening | Auth, RBAC, rate limits, and audit log beyond the Phase 01 controls. |
| 15 | Observability and self-improvement | Metrics and traces that export somewhere real, plus evaluation that cannot self-merge. |

Phases 14 and 15 are numbered last so the platform has something to protect and measure. The Phase 01 security and logging work is not a substitute for them.

Out of scope until an operator asks: Kubernetes, multi-region deployment, and public marketplace plugins.

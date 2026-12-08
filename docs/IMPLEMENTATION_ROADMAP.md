# Implementation roadmap

Fifteen phases. Each phase ends in a checkpoint and stops. Phase 01 is done as a foundation, not as a finished module.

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

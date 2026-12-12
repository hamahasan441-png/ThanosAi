# Screen registry

| Screen | Route | Status | Data source | Required API | Tests |
| --- | --- | --- | --- | --- | --- |
| Home | home | Scaffolded; CP-040 adds a "Market research" card that links to Quant Lab sections and Infinity Programmes | Unprobed repository | GET /api/v1/health later | Existing domain test; `ResearchLinkRouteTest` (`:app`, CP-040) |
| Chat | chat | Pending (route kept; its bottom-bar slot now opens Infinity) | None | Stream endpoint not defined | None |
| Infinity (6 sections + finding + verification) | infinity/* | Compiled in a local debug APK (CP-023). Not run on a device | Real Infinity, workflow, discovery and identity APIs | See `INFINITY_ANDROID.md`; M13 (CP-025) adds the execution choice and the compute panel (`GET /infinity/compute`) to Discovery; M14 (CP-026) adds the template kind and picker, a Model templates research tab (`GET /infinity/templates`) and template facts on the finding page; M15 (CP-027) adds an Invent panel on equation findings and a Strategy DNA research tab (`/infinity/strategies`); M25 (CP-039) adds a Programmes research tab (`/infinity/programs`) and the Live Data and Programmes lanes; M26 (CP-040) adds the route `infinity/programs`, which opens Research on that tab | `InfinityScreensTest` (Robolectric) and JVM tests |
| Infinity Idea Lab (My ideas, New idea, AI suggestions, Research proposals, Agent council; Hypothesis Studio, Debate room, Idea history, Proposal page) | infinity/ideas, infinity/idea/{ideaId}, infinity/idea/{ideaId}/review/{sessionId}, infinity/proposal/{proposalId} | Compiled in a local debug APK (CP-024). Not run on a device | Real `/infinity/ideas`, `/proposals`, `/suggestions`, `/agents` and discovery dataset APIs | See `INFINITY_ANDROID.md` | `IdeaLabScreensTest` (12, Robolectric) and JVM tests |
| Infinity Provider Intelligence | infinity/providers | Compiled in a local debug APK (CP-024; model choice CP-038). Not run on a device | Real `/ai/intelligence/*`, `/ai/models/selection` | See `INFINITY_ANDROID.md`. CP-038: Discover with only a key; Use a discovered model, Add a typed id, Remove; "Your models" per provider | `IdeaLabScreensTest` and JVM tests |
| Agents | agents | Compiled in the f9e5ad0 debug APK. Not run on a device | GET /api/v1/agents, runs, approvals, health | Those four reads plus POST /api/v1/agents/runs | Actions run 48117730565 |
| Research | research | Compiled in the 0e30bb4 debug APK. Not run on a device | GET /api/v1/web/health | That read | Actions run 48121352018 |
| Quant Lab (Backtest, Data, Datasets, Liquidity, Regimes, Physics, Replay, Acquire, Live, Experiments, Reports, AMQI X) | quant, quant/{section} (M26) | Compiled in a local debug APK (CP-032 adds the Live section for M19 feeds; CP-033 adds Extends and Until, the catalogue and resolve; CP-036 adds Liquidity and Regimes; CP-037 adds the Replay player; CP-040 adds the Physics section, the Live feed price line with regime band and physics gauges, and direct section routes from the home screen's Market research card; CP-041 adds the Research target picker, per-target sources, Acquire target and Cross-check). Not run on a device | Real `/api/v1/discovery`, `/quant` and `/amqi` APIs | See `docs/QUANT_LAB.md` §10, §12, §13, §14, §15 and §16 | `FocusTest` (CP-041), `QuantApiTest`, `QuantCatalogueTest`, `ReplayTest`, `MicrostructureTest`, `MarketViewTest` (JVM, with real `/quant`, `/intelligence` and `/infinity` bodies); `QuantLabScreensTest` (Robolectric, CP-040) |
| Models | models | Pending | Empty registry | Model list later | None |
| Cognition | cognition | Pending | None | Experiment API later | None |
| Coding | coding | Pending | None | Patch API later | None |
| Workflows | workflows | Pending | None | Job API later | None |
| Memory | memory | Compiled in the f9e5ad0 debug APK. Not run on a device | GET /api/v1/memory/health and GET /api/v1/memory | Those reads | Actions run 48117730565 |
| Files | files | Pending | None | Upload later | None |
| AMQI X | amqi | Pending | Boundaries doc | Signal API later | None |
| System | system | Pending | Unprobed | Health/ready | None |
| Settings | settings | Pending | None | None | None |

No screen is marked functional. Home still reports that the backend was not checked.

# Screen registry

State after CP-057 (2026-12-16). "Restyled" means the screen uses the shared `ScreenHeader`/`TerminalPanel`/`ActionTile` primitives and tokens. Screens marked "theme only" inherit the unified dark palette and typography through `MaterialTheme` but keep their earlier raw layout and colours. See `docs/VISUAL_UNIVERSE_AUDIT.md` for the 30-item audit.

| Screen | Route | Status (CP-057) | Data source | Tests |
| --- | --- | --- | --- | --- |
| Command Center | home | Restyled: hero AI core from real backend/job state, focus, report tiles, Shortcuts, More/Settings | `/api/v1/health`, `/quant/command/summary`, focus and model selection APIs | `CommandUiTest`, `VisualUniverseUiTest`, `ShellStatusTest` |
| Command access | global sheet (top bar) | New: opens 17 real screens by name; free text calls `POST /api/v1/ai/chat`; busy, cancel, error keeps input, read-only answer | Local command list + `/ai/chat` | `VisualUniverseUiTest`, `AiChatApiTest` |
| More | more | Restyled action list | Static destination list | `CommandTabsTest` (tabs) |
| Dashboard (legacy) | dashboard | Restyled | Unprobed system status repository | `SystemSnapshotTest` (domain) |
| Quant Lab | quant, quant/{section} | Theme only; body NOT restyled (12 sections) | `/api/v1/discovery`, `/quant`, `/amqi` | `QuantApiTest`, `QuantLabScreensTest`, `MarketViewTest`, `ReplayTest`, `MicrostructureTest` |
| Lab | lab | Header restyled | `/quant/tests` | `CommandUiTest` |
| Improve | improve | Header restyled; live not enabled banner kept | `/infinity/improve/summary` | `CommandUiTest` |
| Knowledge Galaxy | infinity/graph | Infinity shell restyled; graph body not re-tuned | `/infinity/graph` | `InfinityScreensTest` |
| Infinity sections and pages | infinity/overview, discovery, research, evidence, activity, ideas, providers, finding, verification, idea, review, proposal, programs | Infinity shell header/rail restyled; inner tabs inherit theme only | Real Infinity, workflow, discovery and identity APIs | `InfinityScreensTest`, `IdeaLabScreensTest`, `LiveScreenTest` |
| Market Intelligence | intelligence | Theme only; body NOT restyled | `/api/v1/intelligence` | Network DTO tests (`IntelligenceApiTest`) |
| Trading Center | trading | Theme only; body NOT restyled; live trading hard-disabled | `/api/v1/trading`, read-only MT5 telemetry | `TradingApiTest` (DTO) |
| Security Center | security | Theme only; body NOT restyled | `/api/v1/security/*` | `SecurityApiTest` (DTO) |
| Agent Center | agents | Restyled | `/api/v1/agents`, runs, approvals, health | None specific (logic unchanged) |
| Memory Center | memory | Restyled | `/api/v1/memory/health`, `/api/v1/memory` | None specific (logic unchanged) |
| Research Center | research | Restyled | `/api/v1/web/health` | `ResearchApiTest` (DTO) |
| Engineering Center | coding | Restyled | `/api/v1/engineering` | `EngineeringApiTest` (DTO) |
| Workflows | workflows | Restyled | `/api/v1/workflow-*` | `WorkflowApiTest` (DTO) |
| Pending destinations | chat, models, cognition, files, amqi, system, settings (Remote) | Restyled pending card with explicit not-implemented status | None | None |
| Embedded gate, settings, data panels | embedded flavour | Existing; theme inherited; not rebuilt | Embedded backend bridge | `EmbeddedControllerTest`, `EmbeddedSetupScreenTest`, `DataPanelScreenTest`, `PhoneDataControllerTest`, `ProviderKeyVaultTest` |

Missing screens (no route or UI): AI Reasoning Center, Knowledge documents, standalone Risk Center, Walk-forward Lab, Experiment Archive/comparison, System Diagnostics, Market watchlist, Instrument detail, full OHLCV chart with crosshair/pan/zoom, Splash. Nothing is marked complete that is a pending card, theme-only or missing.

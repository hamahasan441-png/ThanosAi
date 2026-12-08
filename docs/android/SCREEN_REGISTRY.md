# Screen registry

| Screen | Route | Status | Data source | Required API | Tests |
| --- | --- | --- | --- | --- | --- |
| Home | home | Scaffolded | Unprobed repository | GET /api/v1/health later | Existing domain test |
| Chat | chat | Pending | None | Stream endpoint not defined | None |
| Agents | agents | Wired, not assembled here | GET /api/v1/agents, runs, approvals, health | Those four reads plus POST /api/v1/agents/runs | None in this environment |
| Research | research | Pending | None | Search later | None |
| Quant Lab | quant | Pending | None | Dukascopy/MT5 contract only | None |
| Models | models | Pending | Empty registry | Model list later | None |
| Cognition | cognition | Pending | None | Experiment API later | None |
| Coding | coding | Pending | None | Patch API later | None |
| Workflows | workflows | Pending | None | Job API later | None |
| Memory | memory | Wired, not assembled here | GET /api/v1/memory/health and GET /api/v1/memory | Those reads | None in this environment |
| Files | files | Pending | None | Upload later | None |
| AMQI X | amqi | Pending | Boundaries doc | Signal API later | None |
| System | system | Pending | Unprobed | Health/ready | None |
| Settings | settings | Pending | None | None | None |

No screen is marked functional. Home still reports that the backend was not checked.

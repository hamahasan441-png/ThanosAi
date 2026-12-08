# Dependency graph

Arrows mean "cannot be implemented honestly without". Phase 01 code dependencies are marked. The rest are design edges and are not imported in code.

```mermaid
flowchart TD
  android["01 Android"]
  ai["02 AI Core"]
  agents["03 Agents"]
  memory["04 Memory"]
  web["05 Web intelligence"]
  swe["06 Software engineering"]
  tools["07 Tools"]
  multi["08 Multimodal"]
  flow["09 Workflows"]
  quant["10 Quant lab"]
  amqi["11 AMQI X"]
  trade["12 Trading and MT5"]
  security["13 Security"]
  observe["14 Observability"]
  improve["15 Self-improvement"]
  api["Backend API"]
  pg["PostgreSQL"]
  redis["Redis"]
  qdrant["Qdrant planned"]

  android --> api
  android --> ai
  android --> security
  api --> security
  api --> observe
  ai --> security
  ai --> observe
  agents --> ai
  agents --> memory
  agents --> tools
  agents --> security
  memory --> pg
  memory --> qdrant
  memory --> security
  web --> agents
  web --> tools
  web --> security
  swe --> agents
  swe --> tools
  swe --> improve
  multi --> ai
  flow --> redis
  flow --> agents
  quant --> amqi
  trade --> quant
  trade --> security
  improve --> security
```

## Code that exists

- `android/app` depends on `domain`, `data`, `core:network`, `core:design`, and `feature:dashboard`.
- `data` depends on `domain`.
- `feature:dashboard` depends on `domain` and `core:design`.
- `core:network` has no project dependency. It is not called by the dashboard.
- `backend` does not import `ai`. The test suite imports `ai` from the repository root. That split keeps the API process free of provider code until a route exists.
- Compose starts Postgres and Redis and passes their URLs to the backend. The backend still boots if those URLs are unset.

## Communication boundaries

- Android to backend: versioned JSON under `/api/v1`. No call is made on the Phase 01 dashboard.
- Backend to models: not wired.
- Backend to Postgres: on-demand `SELECT 1` during readiness, plus Alembic when an operator runs it.
- Agents to tools: no channel yet. Future calls must pass the permission check in Module 13 before a tool runs.
- Quant research to live trading: no shared package. Do not add one that places orders.

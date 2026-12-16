# Phase 14 API security matrix

Updated for THANOS Infinity M24: the twenty `/infinity` routes of M1–M9 are included (M10 and M11 added none), plus the 25 M12 routes: 17 for the Idea Lab (`/infinity/ideas`, `/infinity/proposals`, `/infinity/suggestions`, `/infinity/agents`) and 8 for provider intelligence (`/ai/intelligence`), the M13 route `GET /infinity/compute`, the M14 route `GET /infinity/templates`, and the four M15 Strategy DNA routes (`POST` and `GET /infinity/strategies`, `GET /infinity/strategies/{dna_id}`, `GET /infinity/strategies/{dna_id}/package`), the six M16 self-improvement routes under `/infinity/improvements` (list, propose, detail, `evaluate`, `decision`, `patch`), the three read-only M17 observatory routes (`GET /observatory/snapshot`, `/observatory/feed` and `/observatory/stream`), the seven M19 live-feed routes under `/quant/feeds` (create, list, detail, `pause`, `resume`, `stop`, `snapshot`), and the three M20 routes: the read-only data catalogue and resolver (`GET /quant/catalogue`, `GET /quant/resolve`) and holdout retirement (`POST /infinity/holdouts/{holdout_id}/retire`, `research:write`, audited), the M21 physics profile (`POST /infinity/physics/profile`, `research:read`, compute, heavy bucket, audited), and the two M23 routes: the regime timeline (`POST /intelligence/regimes/timeline`) and microstructure (`POST /quant/microstructure`), both `research:read`, compute, heavy bucket, audited, and both reading only a dataset's research rows before any active Infinity holdout, and the five M24 routes: tick replay (`POST /quant/replays`, `research:write`, write, heavy bucket, audited; `GET /quant/replays`, `GET /quant/replays/{replay_id}` and `GET /quant/replays/{replay_id}/frames`, `research:read`, the frames in the heavy bucket) and measured costs (`POST /quant/costs`, `research:read`, compute, heavy bucket, audited). Replays are paper only, read only research rows, and a stored replay that a later holdout covers is withheld. After M24, the two model selection routes: `GET /ai/models/selection` (`system:read`) and `PUT /ai/models/selection/{provider}` (`agents:configure`, write, audited), which store model ids only, never a key. The "By area" table is now generated from the policy too; before this change it still showed the M11 counts for `/ai`, `/quant` and `/infinity`. M27 adds five `/quant` routes for the research focus and the cross-source check: `GET /quant/focus/options` and `GET /quant/focus` (`research:read`); `PUT /quant/focus` (`research:write`, write, audited; at most three pair/timeframe targets); `POST /quant/focus/{symbol}/acquire` (`research:write`, write, heavy bucket, audited; starts only data acquisition, never research); and `POST /quant/crosscheck` (`research:read`, compute, heavy bucket, audited; it compares stored datasets of different sources and the ECB reference rate, reads only research rows before any active holdout, and never blends sources). From M27 the tables below are written by `scripts/generate_security_matrix.py`, and CI runs it with `--check`.

This file is generated from `backend/app/security/route_policy.py`, the table the server enforces. A test (`test_route_inventory_equals_the_policy_table` in `backend/tests/test_phase14_api.py`) fails when a served route has no entry, or when an entry names no served route. Regenerate this file whenever the table changes.

## Totals

- **436 policy entries:** 435 served routes under `/api/v1` plus `/docs/oauth2-redirect`.
  - By auth: 429 `authenticated`, 6 `public`, 1 `bridge`.
  - By kind: 242 `read`, 40 `compute`, 105 `write`, 49 `admin`.
- **Public routes:**
  - `GET /health` and `GET /ready`;
  - `POST /identity/login`, which is rate-limited in the `auth` bucket;
  - the three OpenAPI documentation routes, which production does not serve.
- **Bridge route:** `POST /trading/mt5/bridge` accepts only a valid v2 signature from a known, unrevoked terminal key, from a trusted network.
- **Admin routes** need an `Idempotency-Key` header (428 without it).
- **Audit:** every `write` and `admin` route is audited, and every denial is audited on any route.

## Roles

| Role | Short |
| --- | --- |
| observer | Obs |
| researcher | Res |
| operator | Op |
| administrator | Adm |
| owner | Own |
| service token (only within its scopes) | svc |

`svc` is absent from a row when the permission is service-forbidden: `security:admin`, `identity:manage`, `governance:manage`, `trading:risk`, `trading:kill_release` or `engineering:approve`.

## Tests that hold this table true

- **Every authenticated route answers 401** with no credentials, a forged bearer token, HTTP Basic, or a session cookie (cookies are stripped); expired and revoked tokens are covered in `test_phase14_security.py` (`test_every_non_public_route_refuses_requests_without_a_valid_token`).
- **Every role is refused every permission it lacks.** More than 200 role/route denials are checked against this table (`test_role_matrix_denies_every_route_the_role_lacks`).
- **A route without a policy answers 403** `no_route_policy` (`test_a_route_without_a_policy_is_denied`).
- **Service tokens** cannot exceed their scopes or reach service-forbidden permissions (`test_service_tokens_follow_their_scope`).

## By area

| Area | Routes | Mutations (write/admin) | Admin (Idempotency-Key) |
| --- | --- | --- | --- |
| `/docs` | 3 | 0 | 0 |
| `/health` | 1 | 0 | 0 |
| `/ready` | 1 | 0 | 0 |
| `/ai` | 14 | 1 | 0 |
| `/market` | 1 | 0 | 0 |
| `/agents` | 12 | 5 | 2 |
| `/memory` | 16 | 8 | 3 |
| `/web` | 10 | 0 | 0 |
| `/engineering` | 34 | 17 | 6 |
| `/discovery` | 28 | 15 | 1 |
| `/intelligence` | 33 | 10 | 0 |
| `/workflow-system` | 1 | 0 | 0 |
| `/workflow-tasks` | 1 | 0 | 0 |
| `/workflows` | 7 | 3 | 2 |
| `/workflow-runs` | 6 | 2 | 1 |
| `/workflow-approvals` | 3 | 1 | 1 |
| `/workflow-schedules` | 4 | 2 | 2 |
| `/workflow-events` | 3 | 1 | 0 |
| `/workflow-subscriptions` | 3 | 2 | 2 |
| `/workflow-dead-letters` | 1 | 0 | 0 |
| `/quant` | 58 | 18 | 0 |
| `/amqi` | 24 | 8 | 0 |
| `/knowledge` | 9 | 1 | 0 |
| `/reasoning` | 1 | 0 | 0 |
| `/infinity` | 61 | 21 | 2 |
| `/observatory` | 3 | 0 | 0 |
| `/trading` | 46 | 14 | 9 |
| `/identity` | 18 | 12 | 5 |
| `/security` | 11 | 4 | 4 |
| `/audit` | 2 | 0 | 0 |
| `/incidents` | 4 | 1 | 1 |
| `/governance` | 9 | 4 | 4 |
| `/recovery` | 8 | 4 | 4 |

## Every route

| Method | Path | Auth | Permission | Kind | Rate | Audit | Allowed |
| --- | --- | --- | --- | --- | --- | --- | --- |
| GET | `/api/v1/openapi.json` | public | - | read | default | denials | anyone |
| GET | `/api/v1/docs` | public | - | read | default | denials | anyone |
| GET | `/docs/oauth2-redirect` | public | - | read | default | denials | anyone |
| GET | `/health` | public | - | read | default | denials | anyone |
| GET | `/ready` | public | - | read | default | denials | anyone |
| GET | `/ai/providers` | authenticated | system:read | read | default | denials | Obs Res Op Adm Own, svc |
| GET | `/ai/models` | authenticated | system:read | read | default | denials | Obs Res Op Adm Own, svc |
| GET | `/ai/models/selection` | authenticated | system:read | read | default | denials | Obs Res Op Adm Own, svc |
| PUT | `/ai/models/selection/{provider}` | authenticated | agents:configure | write | default | yes | Adm Own, svc |
| POST | `/ai/chat` | authenticated | ai:invoke | compute | heavy | yes | Res Adm Own, svc |
| POST | `/ai/chat/stream` | authenticated | ai:invoke | compute | heavy | yes | Res Adm Own, svc |
| GET | `/market/candles` | authenticated | system:read | read | default | denials | Obs Res Op Adm Own, svc |
| GET | `/agents` | authenticated | agents:read | read | default | denials | Obs Res Op Adm Own, svc |
| GET | `/agents/health` | authenticated | agents:read | read | default | denials | Obs Res Op Adm Own, svc |
| GET | `/agents/metrics` | authenticated | agents:read | read | default | denials | Obs Res Op Adm Own, svc |
| GET | `/agents/approvals` | authenticated | agents:read | read | default | denials | Obs Res Op Adm Own, svc |
| POST | `/agents/approvals/{approval_id}` | authenticated | agents:approve | admin | default | yes | Adm Own, svc |
| GET | `/agents/runs` | authenticated | agents:read | read | default | denials | Obs Res Op Adm Own, svc |
| POST | `/agents/runs` | authenticated | agents:run | write | heavy | yes | Res Adm Own, svc |
| GET | `/agents/runs/{run_id}` | authenticated | agents:read | read | default | denials | Obs Res Op Adm Own, svc |
| POST | `/agents/runs/{run_id}/cancel` | authenticated | agents:run | write | heavy | yes | Res Adm Own, svc |
| POST | `/agents/runs/{run_id}/retry` | authenticated | agents:run | write | heavy | yes | Res Adm Own, svc |
| GET | `/agents/{agent_id}` | authenticated | agents:read | read | default | denials | Obs Res Op Adm Own, svc |
| PUT | `/agents/{agent_id}` | authenticated | agents:configure | admin | default | yes | Adm Own, svc |
| GET | `/memory/health` | authenticated | memory:read | read | default | denials | Obs Res Op Adm Own, svc |
| GET | `/memory/stats` | authenticated | memory:read | read | default | denials | Obs Res Op Adm Own, svc |
| POST | `/memory/search` | authenticated | memory:read | compute | default | yes | Obs Res Op Adm Own, svc |
| POST | `/memory/rag` | authenticated | memory:read | compute | heavy | yes | Obs Res Op Adm Own, svc |
| POST | `/memory/sweep` | authenticated | memory:write | admin | default | yes | Res Adm Own, svc |
| POST | `/memory/export` | authenticated | memory:write | compute | heavy | yes | Res Adm Own, svc |
| POST | `/memory/import` | authenticated | memory:write | admin | default | yes | Res Adm Own, svc |
| POST | `/memory/edges` | authenticated | memory:write | write | default | yes | Res Adm Own, svc |
| GET | `/memory/graph` | authenticated | memory:read | read | default | denials | Obs Res Op Adm Own, svc |
| GET | `/memory` | authenticated | memory:read | read | default | denials | Obs Res Op Adm Own, svc |
| POST | `/memory` | authenticated | memory:write | write | default | yes | Res Adm Own, svc |
| GET | `/memory/{memory_id}` | authenticated | memory:read | read | default | denials | Obs Res Op Adm Own, svc |
| POST | `/memory/{memory_id}/archive` | authenticated | memory:write | write | default | yes | Res Adm Own, svc |
| DELETE | `/memory/{memory_id}` | authenticated | memory:write | admin | default | yes | Res Adm Own, svc |
| POST | `/memory/{memory_id}/promote` | authenticated | memory:write | write | default | yes | Res Adm Own, svc |
| POST | `/memory/{memory_id}/vectors` | authenticated | memory:write | write | default | yes | Res Adm Own, svc |
| GET | `/web/health` | authenticated | web:read | read | default | denials | Obs Res Op Adm Own, svc |
| POST | `/web/search` | authenticated | web:fetch | compute | heavy | yes | Res Adm Own, svc |
| POST | `/web/research` | authenticated | web:fetch | compute | heavy | yes | Res Adm Own, svc |
| POST | `/web/research/{research_id}/inspect` | authenticated | web:fetch | compute | heavy | yes | Res Adm Own, svc |
| GET | `/web/research/{research_id}/report` | authenticated | web:read | read | default | denials | Obs Res Op Adm Own, svc |
| POST | `/web/fetch` | authenticated | web:fetch | compute | heavy | yes | Res Adm Own, svc |
| POST | `/web/actions` | authenticated | web:fetch | compute | heavy | yes | Res Adm Own, svc |
| POST | `/web/github` | authenticated | web:fetch | compute | heavy | yes | Res Adm Own, svc |
| POST | `/web/monitors` | authenticated | web:fetch | compute | heavy | yes | Res Adm Own, svc |
| POST | `/web/monitors/{monitor_id}/check` | authenticated | web:fetch | compute | heavy | yes | Res Adm Own, svc |
| GET | `/engineering/health` | authenticated | engineering:read | read | default | denials | Obs Res Op Adm Own, svc |
| GET | `/engineering/agents` | authenticated | engineering:read | read | default | denials | Obs Res Op Adm Own, svc |
| GET | `/engineering/workflows` | authenticated | engineering:read | read | default | denials | Obs Res Op Adm Own, svc |
| GET | `/engineering/projects` | authenticated | engineering:read | read | default | denials | Obs Res Op Adm Own, svc |
| POST | `/engineering/projects` | authenticated | engineering:run | write | heavy | yes | Adm Own, svc |
| GET | `/engineering/projects/{project_id}` | authenticated | engineering:read | read | default | denials | Obs Res Op Adm Own, svc |
| DELETE | `/engineering/projects/{project_id}` | authenticated | engineering:run | admin | default | yes | Adm Own, svc |
| GET | `/engineering/projects/{project_id}/profile` | authenticated | engineering:read | read | default | denials | Obs Res Op Adm Own, svc |
| GET | `/engineering/projects/{project_id}/instructions` | authenticated | engineering:read | read | default | denials | Obs Res Op Adm Own, svc |
| POST | `/engineering/projects/{project_id}/index` | authenticated | engineering:run | write | heavy | yes | Adm Own, svc |
| GET | `/engineering/projects/{project_id}/query` | authenticated | engineering:read | read | default | denials | Obs Res Op Adm Own, svc |
| GET | `/engineering/projects/{project_id}/git` | authenticated | engineering:read | read | default | denials | Obs Res Op Adm Own, svc |
| GET | `/engineering/projects/{project_id}/dependencies` | authenticated | engineering:read | read | default | denials | Obs Res Op Adm Own, svc |
| POST | `/engineering/projects/{project_id}/review` | authenticated | engineering:run | write | heavy | yes | Adm Own, svc |
| POST | `/engineering/dependencies/assess` | authenticated | engineering:run | write | heavy | yes | Adm Own, svc |
| POST | `/engineering/plans` | authenticated | engineering:run | write | heavy | yes | Adm Own, svc |
| POST | `/engineering/runs` | authenticated | engineering:run | write | heavy | yes | Adm Own, svc |
| GET | `/engineering/runs` | authenticated | engineering:read | read | default | denials | Obs Res Op Adm Own, svc |
| GET | `/engineering/runs/{run_id}` | authenticated | engineering:read | read | default | denials | Obs Res Op Adm Own, svc |
| POST | `/engineering/runs/{run_id}/cancel` | authenticated | engineering:run | write | heavy | yes | Adm Own, svc |
| POST | `/engineering/runs/{run_id}/apply` | authenticated | engineering:approve | admin | default | yes | Adm Own |
| POST | `/engineering/runs/{run_id}/rollback` | authenticated | engineering:approve | admin | default | yes | Adm Own |
| GET | `/engineering/approvals` | authenticated | engineering:read | read | default | denials | Obs Res Op Adm Own, svc |
| POST | `/engineering/approvals/{approval_id}` | authenticated | engineering:approve | admin | default | yes | Adm Own |
| GET | `/engineering/workspaces` | authenticated | engineering:read | read | default | denials | Obs Res Op Adm Own, svc |
| POST | `/engineering/workspaces` | authenticated | engineering:run | write | heavy | yes | Adm Own, svc |
| GET | `/engineering/workspaces/{workspace_id}` | authenticated | engineering:read | read | default | denials | Obs Res Op Adm Own, svc |
| GET | `/engineering/workspaces/{workspace_id}/diff` | authenticated | engineering:read | read | default | denials | Obs Res Op Adm Own, svc |
| POST | `/engineering/workspaces/{workspace_id}/changes` | authenticated | engineering:run | write | heavy | yes | Adm Own, svc |
| POST | `/engineering/workspaces/{workspace_id}/reset` | authenticated | engineering:run | admin | default | yes | Adm Own, svc |
| DELETE | `/engineering/workspaces/{workspace_id}` | authenticated | engineering:run | admin | default | yes | Adm Own, svc |
| GET | `/engineering/workspaces/{workspace_id}/tests` | authenticated | engineering:read | read | default | denials | Obs Res Op Adm Own, svc |
| POST | `/engineering/workspaces/{workspace_id}/tests` | authenticated | engineering:run | write | heavy | yes | Adm Own, svc |
| POST | `/engineering/debug/analyze` | authenticated | engineering:run | write | heavy | yes | Adm Own, svc |
| GET | `/discovery/status` | authenticated | research:read | read | default | denials | Obs Res Op Adm Own, svc |
| GET | `/discovery/agents` | authenticated | research:read | read | default | denials | Obs Res Op Adm Own, svc |
| GET | `/discovery/datasets` | authenticated | research:read | read | default | denials | Obs Res Op Adm Own, svc |
| POST | `/discovery/datasets/csv` | authenticated | research:write | write | heavy | yes | Res Adm Own, svc |
| POST | `/discovery/datasets/synthetic` | authenticated | research:write | write | heavy | yes | Res Adm Own, svc |
| GET | `/discovery/datasets/{dataset_id}/{version}` | authenticated | research:read | read | default | denials | Obs Res Op Adm Own, svc |
| POST | `/discovery/datasets/resample` | authenticated | research:write | write | heavy | yes | Res Adm Own, svc |
| POST | `/discovery/chart` | authenticated | research:write | write | heavy | yes | Res Adm Own, svc |
| POST | `/discovery/patterns` | authenticated | research:write | write | heavy | yes | Res Adm Own, svc |
| GET | `/discovery/patterns/stored` | authenticated | research:read | read | default | denials | Obs Res Op Adm Own, svc |
| POST | `/discovery/causal` | authenticated | research:write | write | heavy | yes | Res Adm Own, svc |
| POST | `/discovery/backtests` | authenticated | research:write | write | heavy | yes | Res Adm Own, svc |
| POST | `/discovery/backtests/render` | authenticated | research:write | write | heavy | yes | Res Adm Own, svc |
| POST | `/discovery/replay` | authenticated | research:write | write | heavy | yes | Res Adm Own, svc |
| POST | `/discovery/adversarial` | authenticated | research:write | write | heavy | yes | Res Adm Own, svc |
| POST | `/discovery/portfolio` | authenticated | research:write | write | heavy | yes | Res Adm Own, svc |
| GET | `/discovery/negative` | authenticated | research:read | read | default | denials | Obs Res Op Adm Own, svc |
| GET | `/discovery/strategies` | authenticated | research:read | read | default | denials | Obs Res Op Adm Own, svc |
| GET | `/discovery/strategies/{version_id}` | authenticated | research:read | read | default | denials | Obs Res Op Adm Own, svc |
| GET | `/discovery/lineage/{strategy_id}` | authenticated | research:read | read | default | denials | Obs Res Op Adm Own, svc |
| POST | `/discovery/strategies/{version_id}/promote` | authenticated | research:write | admin | default | yes | Res Adm Own, svc |
| POST | `/discovery/cycles` | authenticated | research:write | write | heavy | yes | Res Adm Own, svc |
| GET | `/discovery/cycles` | authenticated | research:read | read | default | denials | Obs Res Op Adm Own, svc |
| GET | `/discovery/cycles/{cycle_id}` | authenticated | research:read | read | default | denials | Obs Res Op Adm Own, svc |
| POST | `/discovery/cycles/{cycle_id}/cancel` | authenticated | research:write | write | heavy | yes | Res Adm Own, svc |
| POST | `/discovery/cycles/{cycle_id}/resume` | authenticated | research:write | write | heavy | yes | Res Adm Own, svc |
| GET | `/discovery/experiments` | authenticated | research:read | read | default | denials | Obs Res Op Adm Own, svc |
| GET | `/discovery/audit` | authenticated | research:read | read | default | denials | Obs Res Op Adm Own, svc |
| GET | `/intelligence/status` | authenticated | research:read | read | default | denials | Obs Res Op Adm Own, svc |
| GET | `/intelligence/evidence-levels` | authenticated | research:read | read | default | denials | Obs Res Op Adm Own, svc |
| GET | `/intelligence/sessions` | authenticated | research:read | read | default | denials | Obs Res Op Adm Own, svc |
| POST | `/intelligence/research` | authenticated | research:write | write | heavy | yes | Res Adm Own, svc |
| POST | `/intelligence/autonomous/scan` | authenticated | research:write | write | heavy | yes | Res Adm Own, svc |
| POST | `/intelligence/autonomous/{action}` | authenticated | research:write | write | heavy | yes | Res Adm Own, svc |
| GET | `/intelligence/universe` | authenticated | research:read | read | default | denials | Obs Res Op Adm Own, svc |
| GET | `/intelligence/jobs` | authenticated | research:read | read | default | denials | Obs Res Op Adm Own, svc |
| GET | `/intelligence/jobs/{job_id}` | authenticated | research:read | read | default | denials | Obs Res Op Adm Own, svc |
| POST | `/intelligence/jobs/{job_id}/{action}` | authenticated | research:write | write | heavy | yes | Res Adm Own, svc |
| POST | `/intelligence/schedules` | authenticated | research:write | write | heavy | yes | Res Adm Own, svc |
| GET | `/intelligence/schedules` | authenticated | research:read | read | default | denials | Obs Res Op Adm Own, svc |
| POST | `/intelligence/schedules/{schedule_id}/{action}` | authenticated | research:write | write | heavy | yes | Res Adm Own, svc |
| POST | `/intelligence/acquire` | authenticated | data:acquire | write | heavy | yes | Res Adm Own, svc |
| GET | `/intelligence/profiles` | authenticated | research:read | read | default | denials | Obs Res Op Adm Own, svc |
| GET | `/intelligence/patterns` | authenticated | research:read | read | default | denials | Obs Res Op Adm Own, svc |
| GET | `/intelligence/patterns/{pattern_key}` | authenticated | research:read | read | default | denials | Obs Res Op Adm Own, svc |
| POST | `/intelligence/patterns/{pattern_key}/view` | authenticated | research:write | write | heavy | yes | Res Adm Own, svc |
| POST | `/intelligence/patterns/{pattern_key}/review` | authenticated | research:write | write | heavy | yes | Res Adm Own, svc |
| GET | `/intelligence/hypotheses` | authenticated | research:read | read | default | denials | Obs Res Op Adm Own, svc |
| GET | `/intelligence/relationships` | authenticated | research:read | read | default | denials | Obs Res Op Adm Own, svc |
| GET | `/intelligence/negative-knowledge` | authenticated | research:read | read | default | denials | Obs Res Op Adm Own, svc |
| GET | `/intelligence/rankings` | authenticated | research:read | read | default | denials | Obs Res Op Adm Own, svc |
| GET | `/intelligence/lineage/{kind}/{node_id}` | authenticated | research:read | read | default | denials | Obs Res Op Adm Own, svc |
| GET | `/intelligence/reports` | authenticated | research:read | read | default | denials | Obs Res Op Adm Own, svc |
| GET | `/intelligence/reports/{report_id}` | authenticated | research:read | read | default | denials | Obs Res Op Adm Own, svc |
| GET | `/intelligence/context/{instrument}` | authenticated | research:read | read | default | denials | Obs Res Op Adm Own, svc |
| POST | `/intelligence/chart` | authenticated | research:read | compute | heavy | yes | Obs Res Op Adm Own, svc |
| POST | `/intelligence/chart/html` | authenticated | research:read | compute | heavy | yes | Obs Res Op Adm Own, svc |
| POST | `/intelligence/replay` | authenticated | research:read | compute | heavy | yes | Obs Res Op Adm Own, svc |
| POST | `/intelligence/regimes/timeline` | authenticated | research:read | compute | heavy | yes | Obs Res Op Adm Own, svc |
| POST | `/intelligence/challenge` | authenticated | research:write | write | heavy | yes | Res Adm Own, svc |
| GET | `/intelligence/dashboard` | authenticated | research:read | read | default | denials | Obs Res Op Adm Own, svc |
| GET | `/workflow-system` | authenticated | workflow:read | read | default | denials | Obs Res Op Adm Own, svc |
| GET | `/workflow-tasks` | authenticated | workflow:read | read | default | denials | Obs Res Op Adm Own, svc |
| GET | `/workflows` | authenticated | workflow:read | read | default | denials | Obs Res Op Adm Own, svc |
| POST | `/workflows` | authenticated | workflow:define | admin | default | yes | Adm Own, svc |
| POST | `/workflows/validate` | authenticated | workflow:read | compute | default | yes | Obs Res Op Adm Own, svc |
| GET | `/workflows/{workflow_id}` | authenticated | workflow:read | read | default | denials | Obs Res Op Adm Own, svc |
| PUT | `/workflows/{workflow_id}` | authenticated | workflow:define | admin | default | yes | Adm Own, svc |
| POST | `/workflows/{workflow_id}/validate` | authenticated | workflow:read | compute | default | yes | Obs Res Op Adm Own, svc |
| POST | `/workflows/{workflow_id}/{action}` | authenticated | workflow:run | write | default | yes | Res Op Adm Own, svc |
| GET | `/workflow-runs` | authenticated | workflow:read | read | default | denials | Obs Res Op Adm Own, svc |
| GET | `/workflow-runs/{run_id}` | authenticated | workflow:read | read | default | denials | Obs Res Op Adm Own, svc |
| GET | `/workflow-runs/{run_id}/steps` | authenticated | workflow:read | read | default | denials | Obs Res Op Adm Own, svc |
| GET | `/workflow-runs/{run_id}/events` | authenticated | workflow:read | read | default | denials | Obs Res Op Adm Own, svc |
| POST | `/workflow-runs/{run_id}/steps/{step_id}/resolve` | authenticated | workflow:approve | admin | default | yes | Op Adm Own, svc |
| POST | `/workflow-runs/{run_id}/{action}` | authenticated | workflow:run | write | default | yes | Res Op Adm Own, svc |
| GET | `/workflow-approvals` | authenticated | workflow:read | read | default | denials | Obs Res Op Adm Own, svc |
| GET | `/workflow-approvals/{approval_id}` | authenticated | workflow:read | read | default | denials | Obs Res Op Adm Own, svc |
| POST | `/workflow-approvals/{approval_id}/{decision}` | authenticated | workflow:approve | admin | default | yes | Op Adm Own, svc |
| GET | `/workflow-schedules` | authenticated | workflow:read | read | default | denials | Obs Res Op Adm Own, svc |
| POST | `/workflow-schedules` | authenticated | workflow:define | admin | default | yes | Adm Own, svc |
| GET | `/workflow-schedules/{schedule_id}` | authenticated | workflow:read | read | default | denials | Obs Res Op Adm Own, svc |
| POST | `/workflow-schedules/{schedule_id}/{action}` | authenticated | workflow:define | admin | default | yes | Adm Own, svc |
| GET | `/workflow-events` | authenticated | workflow:read | read | default | denials | Obs Res Op Adm Own, svc |
| GET | `/workflow-events/{event_id}` | authenticated | workflow:read | read | default | denials | Obs Res Op Adm Own, svc |
| POST | `/workflow-events` | authenticated | workflow:run | write | default | yes | Res Op Adm Own, svc |
| GET | `/workflow-subscriptions` | authenticated | workflow:read | read | default | denials | Obs Res Op Adm Own, svc |
| POST | `/workflow-subscriptions` | authenticated | workflow:define | admin | default | yes | Adm Own, svc |
| POST | `/workflow-subscriptions/{subscription_id}/{action}` | authenticated | workflow:define | admin | default | yes | Adm Own, svc |
| GET | `/workflow-dead-letters` | authenticated | workflow:read | read | default | denials | Obs Res Op Adm Own, svc |
| GET | `/quant/status` | authenticated | research:read | read | default | denials | Obs Res Op Adm Own, svc |
| GET | `/quant/instruments` | authenticated | research:read | read | default | denials | Obs Res Op Adm Own, svc |
| GET | `/quant/instruments/{symbol}` | authenticated | research:read | read | default | denials | Obs Res Op Adm Own, svc |
| GET | `/quant/instruments/{symbol}/coverage` | authenticated | research:read | read | default | denials | Obs Res Op Adm Own, svc |
| GET | `/quant/providers` | authenticated | research:read | read | default | denials | Obs Res Op Adm Own, svc |
| GET | `/quant/providers/{provider_id}` | authenticated | research:read | read | default | denials | Obs Res Op Adm Own, svc |
| GET | `/quant/providers/{provider_id}/health` | authenticated | research:read | read | default | denials | Obs Res Op Adm Own, svc |
| POST | `/quant/acquisitions` | authenticated | data:acquire | write | heavy | yes | Res Adm Own, svc |
| GET | `/quant/acquisitions` | authenticated | research:read | read | default | denials | Obs Res Op Adm Own, svc |
| GET | `/quant/acquisitions/{acquisition_id}` | authenticated | research:read | read | default | denials | Obs Res Op Adm Own, svc |
| POST | `/quant/acquisitions/{acquisition_id}/cancel` | authenticated | data:acquire | write | heavy | yes | Res Adm Own, svc |
| POST | `/quant/acquisitions/{acquisition_id}/resume` | authenticated | data:acquire | write | heavy | yes | Res Adm Own, svc |
| POST | `/quant/feeds` | authenticated | data:acquire | write | heavy | yes | Res Adm Own, svc |
| GET | `/quant/feeds` | authenticated | research:read | read | default | denials | Obs Res Op Adm Own, svc |
| GET | `/quant/feeds/{feed_id}` | authenticated | research:read | read | default | denials | Obs Res Op Adm Own, svc |
| POST | `/quant/feeds/{feed_id}/pause` | authenticated | data:acquire | write | heavy | yes | Res Adm Own, svc |
| POST | `/quant/feeds/{feed_id}/resume` | authenticated | data:acquire | write | heavy | yes | Res Adm Own, svc |
| POST | `/quant/feeds/{feed_id}/stop` | authenticated | data:acquire | write | heavy | yes | Res Adm Own, svc |
| POST | `/quant/feeds/{feed_id}/snapshot` | authenticated | data:acquire | write | heavy | yes | Res Adm Own, svc |
| GET | `/quant/catalogue` | authenticated | research:read | read | default | denials | Obs Res Op Adm Own, svc |
| POST | `/quant/microstructure` | authenticated | research:read | compute | heavy | yes | Obs Res Op Adm Own, svc |
| GET | `/quant/resolve` | authenticated | research:read | read | default | denials | Obs Res Op Adm Own, svc |
| POST | `/quant/replays` | authenticated | research:write | write | heavy | yes | Res Adm Own, svc |
| GET | `/quant/replays` | authenticated | research:read | read | default | denials | Obs Res Op Adm Own, svc |
| GET | `/quant/replays/{replay_id}` | authenticated | research:read | read | default | denials | Obs Res Op Adm Own, svc |
| GET | `/quant/replays/{replay_id}/frames` | authenticated | research:read | read | heavy | denials | Obs Res Op Adm Own, svc |
| POST | `/quant/costs` | authenticated | research:read | compute | heavy | yes | Obs Res Op Adm Own, svc |
| GET | `/quant/focus/options` | authenticated | research:read | read | default | denials | Obs Res Op Adm Own, svc |
| GET | `/quant/focus` | authenticated | research:read | read | default | denials | Obs Res Op Adm Own, svc |
| PUT | `/quant/focus` | authenticated | research:write | write | default | yes | Res Adm Own, svc |
| POST | `/quant/focus/{symbol}/acquire` | authenticated | research:write | write | heavy | yes | Res Adm Own, svc |
| POST | `/quant/acquire-best` | authenticated | data:acquire | write | heavy | yes | Res Adm Own, svc |
| GET | `/quant/acquire-best/status` | authenticated | research:read | read | default | denials | Obs Res Op Adm Own, svc |
| POST | `/quant/crosscheck` | authenticated | research:read | compute | heavy | yes | Obs Res Op Adm Own, svc |
| POST | `/quant/tests` | authenticated | research:write | write | heavy | yes | Res Adm Own, svc |
| GET | `/quant/tests` | authenticated | research:read | read | default | denials | Obs Res Op Adm Own, svc |
| GET | `/quant/tests/{test_id}` | authenticated | research:read | read | default | denials | Obs Res Op Adm Own, svc |
| GET | `/quant/tests/{test_id}/report` | authenticated | research:read | read | default | denials | Obs Res Op Adm Own, svc |
| GET | `/quant/tests/{test_id}/trades` | authenticated | research:read | read | default | denials | Obs Res Op Adm Own, svc |
| POST | `/quant/tests/{test_id}/reproduce` | authenticated | research:write | compute | heavy | yes | Res Adm Own, svc |
| GET | `/quant/command/summary` | authenticated | research:read | read | default | denials | Obs Res Op Adm Own, svc |
| GET | `/quant/datasets` | authenticated | research:read | read | default | denials | Obs Res Op Adm Own, svc |
| GET | `/quant/datasets/{dataset_id}/{version}` | authenticated | research:read | read | default | denials | Obs Res Op Adm Own, svc |
| GET | `/quant/datasets/{dataset_id}/{version}/quality` | authenticated | research:read | read | default | denials | Obs Res Op Adm Own, svc |
| GET | `/quant/datasets/{dataset_id}/{version}/lineage` | authenticated | research:read | read | default | denials | Obs Res Op Adm Own, svc |
| GET | `/quant/datasets/{dataset_id}/{version}/coverage` | authenticated | research:read | read | default | denials | Obs Res Op Adm Own, svc |
| POST | `/quant/experiments` | authenticated | research:write | write | heavy | yes | Res Adm Own, svc |
| GET | `/quant/experiments` | authenticated | research:read | read | default | denials | Obs Res Op Adm Own, svc |
| GET | `/quant/experiments/{experiment_id}` | authenticated | research:read | read | default | denials | Obs Res Op Adm Own, svc |
| POST | `/quant/experiments/{experiment_id}/run` | authenticated | research:write | write | heavy | yes | Res Adm Own, svc |
| GET | `/quant/experiments/{experiment_id}/results` | authenticated | research:read | read | default | denials | Obs Res Op Adm Own, svc |
| GET | `/quant/experiments/{experiment_id}/reproducibility` | authenticated | research:read | read | default | denials | Obs Res Op Adm Own, svc |
| GET | `/quant/experiments/{experiment_id}/report` | authenticated | research:read | read | default | denials | Obs Res Op Adm Own, svc |
| GET | `/quant/runs/{run_id}` | authenticated | research:read | read | default | denials | Obs Res Op Adm Own, svc |
| POST | `/quant/runs/{run_id}/cancel` | authenticated | research:write | write | heavy | yes | Res Adm Own, svc |
| POST | `/quant/comparisons` | authenticated | research:write | write | heavy | yes | Res Adm Own, svc |
| GET | `/quant/comparisons/{comparison_id}` | authenticated | research:read | read | default | denials | Obs Res Op Adm Own, svc |
| POST | `/quant/multimarket` | authenticated | research:write | write | heavy | yes | Res Adm Own, svc |
| GET | `/amqi/status` | authenticated | research:read | read | default | denials | Obs Res Op Adm Own, svc |
| GET | `/amqi/policy` | authenticated | research:read | read | default | denials | Obs Res Op Adm Own, svc |
| GET | `/amqi/opportunities` | authenticated | research:read | read | default | denials | Obs Res Op Adm Own, svc |
| POST | `/amqi/programs` | authenticated | research:write | write | heavy | yes | Res Adm Own, svc |
| GET | `/amqi/programs` | authenticated | research:read | read | default | denials | Obs Res Op Adm Own, svc |
| GET | `/amqi/programs/{program_id}` | authenticated | research:read | read | default | denials | Obs Res Op Adm Own, svc |
| POST | `/amqi/programs/{program_id}/pause` | authenticated | research:write | write | heavy | yes | Res Adm Own, svc |
| POST | `/amqi/programs/{program_id}/resume` | authenticated | research:write | write | heavy | yes | Res Adm Own, svc |
| POST | `/amqi/programs/{program_id}/cancel` | authenticated | research:write | write | heavy | yes | Res Adm Own, svc |
| GET | `/knowledge/catalog` | authenticated | research:read | read | default | denials | Obs Res Op Adm Own, svc |
| GET | `/knowledge/catalog/{entry_id}` | authenticated | research:read | read | default | denials | Obs Res Op Adm Own, svc |
| GET | `/knowledge/documents` | authenticated | research:read | read | default | denials | Obs Res Op Adm Own, svc |
| POST | `/knowledge/documents` | authenticated | research:write | write | default | yes | Res Adm Own, svc |
| GET | `/knowledge/documents/{doc_id}` | authenticated | research:read | read | default | denials | Obs Res Op Adm Own, svc |
| GET | `/knowledge/documents/{doc_id}/history` | authenticated | research:read | read | default | denials | Obs Res Op Adm Own, svc |
| GET | `/knowledge/contradictions` | authenticated | research:read | read | default | denials | Obs Res Op Adm Own, svc |
| GET | `/knowledge/outdated` | authenticated | research:read | read | default | denials | Obs Res Op Adm Own, svc |
| POST | `/knowledge/fundamentals/available` | authenticated | research:read | compute | default | yes | Obs Res Op Adm Own, svc |
| POST | `/reasoning/analyze` | authenticated | research:read | compute | default | yes | Obs Res Op Adm Own, svc |
| GET | `/amqi/knowledge` | authenticated | research:read | read | default | denials | Obs Res Op Adm Own, svc |
| GET | `/amqi/knowledge/{record_id}` | authenticated | research:read | read | default | denials | Obs Res Op Adm Own, svc |
| GET | `/amqi/hypotheses/{hypothesis_id}/transitions` | authenticated | research:read | read | default | denials | Obs Res Op Adm Own, svc |
| GET | `/amqi/lifecycle` | authenticated | research:read | read | default | denials | Obs Res Op Adm Own, svc |
| GET | `/amqi/trials` | authenticated | research:read | read | default | denials | Obs Res Op Adm Own, svc |
| GET | `/amqi/decisions` | authenticated | research:read | read | default | denials | Obs Res Op Adm Own, svc |
| GET | `/amqi/genomes/similar` | authenticated | research:read | read | default | denials | Obs Res Op Adm Own, svc |
| POST | `/amqi/time-machine` | authenticated | research:write | write | heavy | yes | Res Adm Own, svc |
| GET | `/amqi/synthetic/scenarios` | authenticated | research:read | read | default | denials | Obs Res Op Adm Own, svc |
| POST | `/amqi/synthetic` | authenticated | research:write | write | heavy | yes | Res Adm Own, svc |
| GET | `/amqi/calibration` | authenticated | research:read | read | default | denials | Obs Res Op Adm Own, svc |
| GET | `/amqi/experiments` | authenticated | research:read | read | default | denials | Obs Res Op Adm Own, svc |
| GET | `/amqi/experiments/{experiment_id}` | authenticated | research:read | read | default | denials | Obs Res Op Adm Own, svc |
| POST | `/amqi/experiments/{experiment_id}/reproduce` | authenticated | research:write | write | heavy | yes | Res Adm Own, svc |
| POST | `/amqi/narrate` | authenticated | research:write | write | heavy | yes | Res Adm Own, svc |
| GET | `/infinity/status` | authenticated | research:read | read | default | denials | Obs Res Op Adm Own, svc |
| POST | `/infinity/cycles` | authenticated | research:write | write | heavy | yes | Res Adm Own, svc |
| GET | `/infinity/cycles` | authenticated | research:read | read | default | denials | Obs Res Op Adm Own, svc |
| GET | `/infinity/compute` | authenticated | research:read | read | default | denials | Obs Res Op Adm Own, svc |
| GET | `/infinity/templates` | authenticated | research:read | read | default | denials | Obs Res Op Adm Own, svc |
| POST | `/infinity/physics/profile` | authenticated | research:read | compute | heavy | yes | Obs Res Op Adm Own, svc |
| GET | `/infinity/questions` | authenticated | research:read | read | default | denials | Obs Res Op Adm Own, svc |
| GET | `/infinity/hypotheses` | authenticated | research:read | read | default | denials | Obs Res Op Adm Own, svc |
| GET | `/infinity/records/{record_id}` | authenticated | research:read | read | default | denials | Obs Res Op Adm Own, svc |
| GET | `/infinity/search` | authenticated | research:read | read | default | denials | Obs Res Op Adm Own, svc |
| GET | `/infinity/contradictions` | authenticated | research:read | read | default | denials | Obs Res Op Adm Own, svc |
| GET | `/infinity/as-of` | authenticated | research:read | read | default | denials | Obs Res Op Adm Own, svc |
| GET | `/infinity/meta/performance` | authenticated | research:read | read | default | denials | Obs Res Op Adm Own, svc |
| POST | `/infinity/meta/allocation` | authenticated | research:write | compute | default | yes | Res Adm Own, svc |
| POST | `/infinity/verifications` | authenticated | research:write | write | heavy | yes | Res Adm Own, svc |
| GET | `/infinity/verifications` | authenticated | research:read | read | default | denials | Obs Res Op Adm Own, svc |
| GET | `/infinity/verifications/{run_id}` | authenticated | research:read | read | default | denials | Obs Res Op Adm Own, svc |
| POST | `/infinity/verifications/{report_id}/reproduce` | authenticated | research:write | write | heavy | yes | Res Adm Own, svc |
| POST | `/infinity/calibrations` | authenticated | research:write | write | heavy | yes | Res Adm Own, svc |
| GET | `/infinity/calibrations` | authenticated | research:read | read | default | denials | Obs Res Op Adm Own, svc |
| POST | `/infinity/programs` | authenticated | research:write | write | heavy | yes | Res Adm Own, svc |
| GET | `/infinity/programs` | authenticated | research:read | read | default | denials | Obs Res Op Adm Own, svc |
| GET | `/infinity/programs/{program_id}` | authenticated | research:read | read | default | denials | Obs Res Op Adm Own, svc |
| POST | `/infinity/programs/{program_id}/pause` | authenticated | research:write | write | default | yes | Res Adm Own, svc |
| POST | `/infinity/programs/{program_id}/resume` | authenticated | research:write | write | default | yes | Res Adm Own, svc |
| POST | `/infinity/programs/{program_id}/stop` | authenticated | research:write | write | default | yes | Res Adm Own, svc |
| POST | `/infinity/programs/{program_id}/step` | authenticated | research:write | compute | heavy | yes | Res Adm Own, svc |
| POST | `/infinity/holdouts` | authenticated | research:write | write | default | yes | Res Adm Own, svc |
| POST | `/infinity/holdouts/{holdout_id}/retire` | authenticated | research:write | write | default | yes | Res Adm Own, svc |
| GET | `/infinity/holdouts` | authenticated | research:read | read | default | denials | Obs Res Op Adm Own, svc |
| GET | `/infinity/holdouts/{holdout_id}` | authenticated | research:read | read | default | denials | Obs Res Op Adm Own, svc |
| POST | `/infinity/strategies` | authenticated | research:write | compute | heavy | yes | Res Adm Own, svc |
| GET | `/infinity/strategies` | authenticated | research:read | read | default | denials | Obs Res Op Adm Own, svc |
| GET | `/infinity/strategies/{dna_id}` | authenticated | research:read | read | default | denials | Obs Res Op Adm Own, svc |
| GET | `/infinity/strategies/{dna_id}/package` | authenticated | research:read | read | default | denials | Obs Res Op Adm Own, svc |
| POST | `/infinity/focus-run` | authenticated | research:write | write | heavy | yes | Res Adm Own, svc |
| GET | `/infinity/graph` | authenticated | research:read | read | default | denials | Obs Res Op Adm Own, svc |
| GET | `/infinity/improve/summary` | authenticated | research:read | read | default | denials | Obs Res Op Adm Own, svc |
| GET | `/observatory/snapshot` | authenticated | research:read | read | default | denials | Obs Res Op Adm Own, svc |
| GET | `/observatory/feed` | authenticated | research:read | read | default | denials | Obs Res Op Adm Own, svc |
| GET | `/observatory/stream` | authenticated | research:read | read | default | denials | Obs Res Op Adm Own, svc |
| GET | `/infinity/improvements` | authenticated | research:read | read | default | denials | Obs Res Op Adm Own, svc |
| POST | `/infinity/improvements` | authenticated | research:write | write | default | yes | Res Adm Own, svc |
| GET | `/infinity/improvements/{proposal_id}` | authenticated | research:read | read | default | denials | Obs Res Op Adm Own, svc |
| POST | `/infinity/improvements/{proposal_id}/evaluate` | authenticated | engineering:run | compute | heavy | yes | Adm Own, svc |
| POST | `/infinity/improvements/{proposal_id}/decision` | authenticated | engineering:approve | admin | default | yes | Adm Own |
| GET | `/infinity/improvements/{proposal_id}/patch` | authenticated | research:read | read | default | yes | Obs Res Op Adm Own, svc |
| GET | `/infinity/ideas` | authenticated | research:read | read | default | denials | Obs Res Op Adm Own, svc |
| POST | `/infinity/ideas` | authenticated | research:write | write | default | yes | Res Adm Own, svc |
| GET | `/infinity/ideas/{idea_id}` | authenticated | research:read | read | default | denials | Obs Res Op Adm Own, svc |
| GET | `/infinity/ideas/{idea_id}/history` | authenticated | research:read | read | default | denials | Obs Res Op Adm Own, svc |
| POST | `/infinity/ideas/{idea_id}/versions` | authenticated | research:write | write | default | yes | Res Adm Own, svc |
| POST | `/infinity/ideas/{idea_id}/decisions` | authenticated | research:write | write | default | yes | Res Adm Own, svc |
| POST | `/infinity/ideas/{idea_id}/interpretations` | authenticated | research:write | compute | default | yes | Res Adm Own, svc |
| POST | `/infinity/ideas/{idea_id}/hypotheses` | authenticated | research:write | compute | default | yes | Res Adm Own, svc |
| POST | `/infinity/ideas/{idea_id}/hypotheses/{candidate_id}/formalize` | authenticated | research:write | write | default | yes | Res Adm Own, svc |
| POST | `/infinity/ideas/{idea_id}/reviews` | authenticated | research:write | write | heavy | yes | Res Adm Own, svc |
| GET | `/infinity/ideas/{idea_id}/reviews/{session_id}` | authenticated | research:read | read | default | denials | Obs Res Op Adm Own, svc |
| POST | `/infinity/ideas/{idea_id}/proposals` | authenticated | research:write | write | default | yes | Res Adm Own, svc |
| GET | `/infinity/proposals` | authenticated | research:read | read | default | denials | Obs Res Op Adm Own, svc |
| GET | `/infinity/proposals/{proposal_id}` | authenticated | research:read | read | default | denials | Obs Res Op Adm Own, svc |
| POST | `/infinity/proposals/{proposal_id}/decision` | authenticated | research:write | admin | heavy | yes | Res Adm Own, svc |
| POST | `/infinity/suggestions` | authenticated | research:write | write | default | yes | Res Adm Own, svc |
| GET | `/infinity/agents` | authenticated | research:read | read | default | denials | Obs Res Op Adm Own, svc |
| GET | `/ai/intelligence/providers` | authenticated | system:read | read | default | denials | Obs Res Op Adm Own, svc |
| POST | `/ai/intelligence/route` | authenticated | system:read | compute | default | yes | Obs Res Op Adm Own, svc |
| POST | `/ai/intelligence/discovery` | authenticated | ai:invoke | compute | heavy | yes | Res Adm Own, svc |
| POST | `/ai/intelligence/probes` | authenticated | ai:invoke | compute | heavy | yes | Res Adm Own, svc |
| POST | `/ai/intelligence/compare` | authenticated | ai:invoke | compute | heavy | yes | Res Adm Own, svc |
| GET | `/ai/intelligence/benchmark-dataset` | authenticated | system:read | read | default | denials | Obs Res Op Adm Own, svc |
| POST | `/ai/intelligence/benchmarks` | authenticated | ai:invoke | compute | heavy | yes | Res Adm Own, svc |
| GET | `/ai/intelligence/benchmarks/{run_id}` | authenticated | system:read | read | default | denials | Obs Res Op Adm Own, svc |
| GET | `/trading/status` | authenticated | trading:read | read | default | denials | Obs Res Op Adm Own, svc |
| GET | `/trading/mt5/status` | authenticated | trading:read | read | default | denials | Obs Res Op Adm Own, svc |
| POST | `/trading/mt5/bridge` | bridge | - | write | bridge | denials | MT5 terminal key (v2) |
| POST | `/trading/mt5/connect` | authenticated | trading:mt5_admin | admin | default | yes | Adm Own, svc |
| POST | `/trading/mt5/disconnect` | authenticated | trading:mt5_admin | admin | default | yes | Adm Own, svc |
| POST | `/trading/mt5/requests` | authenticated | trading:mt5_admin | admin | default | yes | Adm Own, svc |
| GET | `/trading/mt5/terminals/{terminal_id}` | authenticated | trading:read | read | default | denials | Obs Res Op Adm Own, svc |
| GET | `/trading/mt5/account` | authenticated | trading:read | read | default | denials | Obs Res Op Adm Own, svc |
| GET | `/trading/mt5/symbols` | authenticated | trading:read | read | default | denials | Obs Res Op Adm Own, svc |
| GET | `/trading/mt5/positions` | authenticated | trading:read | read | default | denials | Obs Res Op Adm Own, svc |
| GET | `/trading/mt5/market-data` | authenticated | trading:read | read | default | denials | Obs Res Op Adm Own, svc |
| GET | `/trading/mt5/messages` | authenticated | trading:read | read | default | denials | Obs Res Op Adm Own, svc |
| GET | `/trading/strategies` | authenticated | trading:read | read | default | denials | Obs Res Op Adm Own, svc |
| POST | `/trading/strategies` | authenticated | trading:strategy | write | heavy | yes | Res Adm Own, svc |
| GET | `/trading/strategies/{version}` | authenticated | trading:read | read | default | denials | Obs Res Op Adm Own, svc |
| GET | `/trading/strategies/{version}/eligibility` | authenticated | trading:read | read | default | denials | Obs Res Op Adm Own, svc |
| GET | `/trading/strategies/{version}/versions` | authenticated | trading:read | read | default | denials | Obs Res Op Adm Own, svc |
| POST | `/trading/strategies/{version}/evaluate` | authenticated | trading:strategy | write | heavy | yes | Res Adm Own, svc |
| GET | `/trading/experiments` | authenticated | trading:read | read | default | denials | Obs Res Op Adm Own, svc |
| POST | `/trading/experiments/{experiment_id}/replay` | authenticated | trading:strategy | write | heavy | yes | Res Adm Own, svc |
| GET | `/trading/holdout/reservations` | authenticated | trading:read | read | default | yes | Obs Res Op Adm Own, svc |
| POST | `/trading/holdout/reservations/{reservation_id}/compromise` | authenticated | trading:governance | admin | default | yes | Own, svc |
| GET | `/trading/capabilities` | authenticated | trading:read | read | default | denials | Obs Res Op Adm Own, svc |
| GET | `/trading/symbols` | authenticated | trading:read | read | default | denials | Obs Res Op Adm Own, svc |
| POST | `/trading/symbols` | authenticated | trading:mt5_admin | admin | default | yes | Adm Own, svc |
| GET | `/trading/paper/accounts` | authenticated | trading:read | read | default | denials | Obs Res Op Adm Own, svc |
| POST | `/trading/paper/accounts` | authenticated | trading:paper | admin | default | yes | Op Adm Own, svc |
| GET | `/trading/paper/positions` | authenticated | trading:read | read | default | denials | Obs Res Op Adm Own, svc |
| GET | `/trading/paper/orders` | authenticated | trading:read | read | default | denials | Obs Res Op Adm Own, svc |
| GET | `/trading/paper/trades` | authenticated | trading:read | read | default | denials | Obs Res Op Adm Own, svc |
| GET | `/trading/paper/accounts/{account_id}` | authenticated | trading:read | read | default | denials | Obs Res Op Adm Own, svc |
| POST | `/trading/paper/accounts/{account_id}/review` | authenticated | trading:paper | write | default | yes | Op Adm Own, svc |
| POST | `/trading/paper/accounts/{account_id}/{action}` | authenticated | trading:paper | admin | default | yes | Op Adm Own, svc |
| GET | `/trading/paper/accounts/{account_id}/positions` | authenticated | trading:read | read | default | denials | Obs Res Op Adm Own, svc |
| GET | `/trading/paper/accounts/{account_id}/orders` | authenticated | trading:read | read | default | denials | Obs Res Op Adm Own, svc |
| GET | `/trading/paper/accounts/{account_id}/trades` | authenticated | trading:read | read | default | denials | Obs Res Op Adm Own, svc |
| GET | `/trading/trades/{trade_id}` | authenticated | trading:read | read | default | denials | Obs Res Op Adm Own, svc |
| GET | `/trading/risk/profiles` | authenticated | trading:read | read | default | denials | Obs Res Op Adm Own, svc |
| POST | `/trading/risk/profiles` | authenticated | trading:risk | admin | default | yes | Own |
| POST | `/trading/risk/evaluate` | authenticated | trading:read | compute | default | yes | Obs Res Op Adm Own, svc |
| GET | `/trading/risk/exposure` | authenticated | trading:read | read | default | denials | Obs Res Op Adm Own, svc |
| GET | `/trading/kill-switch` | authenticated | trading:read | read | default | denials | Obs Res Op Adm Own, svc |
| POST | `/trading/kill-switch` | authenticated | trading:kill | admin | default | yes | Op Adm Own, svc |
| POST | `/trading/execution/simulate` | authenticated | trading:simulate | compute | heavy | yes | Res Op Adm Own, svc |
| GET | `/trading/journal` | authenticated | trading:read | read | default | denials | Obs Res Op Adm Own, svc |
| GET | `/trading/protocol` | authenticated | trading:read | read | default | denials | Obs Res Op Adm Own, svc |
| POST | `/identity/login` | public | - | write | auth | denials | anyone |
| POST | `/identity/logout` | authenticated | self | write | default | yes | any signed-in identity |
| GET | `/identity/me` | authenticated | self | read | default | denials | any signed-in identity |
| POST | `/identity/password` | authenticated | self | write | auth | yes | any signed-in identity |
| POST | `/identity/mfa/enroll` | authenticated | self | write | auth | yes | any signed-in identity |
| POST | `/identity/mfa/confirm` | authenticated | self | write | auth | yes | any signed-in identity |
| POST | `/identity/mfa/disable` | authenticated | self | write | auth | yes | any signed-in identity |
| GET | `/identity/sessions` | authenticated | self | read | default | denials | any signed-in identity |
| POST | `/identity/sessions/{session_id}/revoke` | authenticated | self | write | default | yes | any signed-in identity |
| GET | `/identity/roles` | authenticated | system:read | read | default | denials | Obs Res Op Adm Own, svc |
| GET | `/identity/users` | authenticated | identity:manage | read | default | yes | Adm Own |
| POST | `/identity/users` | authenticated | identity:manage | admin | default | yes | Adm Own |
| GET | `/identity/users/{user_id}` | authenticated | identity:manage | read | default | yes | Adm Own |
| POST | `/identity/users/{user_id}/role` | authenticated | identity:manage | admin | default | yes | Adm Own |
| POST | `/identity/users/{user_id}/status` | authenticated | identity:manage | admin | default | yes | Adm Own |
| GET | `/identity/service-tokens` | authenticated | identity:manage | read | default | yes | Adm Own |
| POST | `/identity/service-tokens` | authenticated | identity:manage | admin | default | yes | Adm Own |
| POST | `/identity/service-tokens/{token_id}/revoke` | authenticated | identity:manage | admin | default | yes | Adm Own |
| GET | `/security/overview` | authenticated | security:read | read | default | denials | Op Adm Own, svc |
| GET | `/security/routes` | authenticated | security:read | read | default | denials | Op Adm Own, svc |
| GET | `/security/config` | authenticated | security:read | read | default | denials | Op Adm Own, svc |
| POST | `/security/config/snapshot` | authenticated | security:admin | admin | default | yes | Own |
| GET | `/security/providers` | authenticated | security:read | read | default | denials | Op Adm Own, svc |
| GET | `/security/workers` | authenticated | security:read | read | default | denials | Op Adm Own, svc |
| POST | `/security/keys/rewrap` | authenticated | security:admin | admin | default | yes | Own |
| GET | `/security/events` | authenticated | security:read | read | default | denials | Op Adm Own, svc |
| GET | `/security/mt5/keys` | authenticated | security:read | read | default | denials | Op Adm Own, svc |
| POST | `/security/mt5/keys` | authenticated | trading:mt5_admin | admin | default | yes | Adm Own, svc |
| POST | `/security/mt5/keys/{kid}/revoke` | authenticated | trading:mt5_admin | admin | default | yes | Adm Own, svc |
| GET | `/audit` | authenticated | audit:read | read | default | yes | Adm Own, svc |
| GET | `/audit/verify` | authenticated | audit:read | read | default | yes | Adm Own, svc |
| GET | `/incidents` | authenticated | incidents:read | read | default | denials | Op Adm Own, svc |
| GET | `/incidents/summary` | authenticated | incidents:read | read | default | denials | Op Adm Own, svc |
| GET | `/incidents/{incident_id}` | authenticated | incidents:read | read | default | denials | Op Adm Own, svc |
| POST | `/incidents/{incident_id}/{action}` | authenticated | incidents:manage | admin | default | yes | Op Adm Own, svc |
| GET | `/governance/agents` | authenticated | governance:read | read | default | denials | Obs Res Op Adm Own, svc |
| GET | `/governance/agents/{agent_id}` | authenticated | governance:read | read | default | denials | Obs Res Op Adm Own, svc |
| PUT | `/governance/agents/{agent_id}` | authenticated | governance:manage | admin | default | yes | Own |
| POST | `/governance/agents/{agent_id}/grants` | authenticated | governance:manage | admin | default | yes | Own |
| POST | `/governance/grants/{grant_id}/revoke` | authenticated | governance:manage | admin | default | yes | Own |
| POST | `/governance/kill` | authenticated | governance:kill | admin | default | yes | Op Adm Own, svc |
| GET | `/governance/usage` | authenticated | governance:read | read | default | denials | Obs Res Op Adm Own, svc |
| GET | `/governance/trading` | authenticated | governance:read | read | default | denials | Obs Res Op Adm Own, svc |
| POST | `/governance/trading/check` | authenticated | governance:read | compute | default | yes | Obs Res Op Adm Own, svc |
| GET | `/recovery/actions` | authenticated | recovery:read | read | default | denials | Op Adm Own, svc |
| GET | `/recovery/runs` | authenticated | recovery:read | read | default | denials | Op Adm Own, svc |
| POST | `/recovery/actions/{action_id}/run` | authenticated | recovery:read | admin | default | yes | Op Adm Own, svc |
| GET | `/recovery/health` | authenticated | recovery:read | read | default | denials | Op Adm Own, svc |
| GET | `/recovery/backups` | authenticated | recovery:read | read | default | denials | Op Adm Own, svc |
| POST | `/recovery/backups` | authenticated | backup:run | admin | default | yes | Adm Own, svc |
| POST | `/recovery/backups/{backup_id}/verify` | authenticated | backup:run | admin | default | yes | Adm Own, svc |
| POST | `/recovery/backups/{backup_id}/restore-test` | authenticated | backup:run | admin | default | yes | Adm Own, svc |

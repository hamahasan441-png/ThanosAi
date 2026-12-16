# API contracts

Base path: `/api/v1`. Versioning is the path prefix. Breaking changes require `/api/v2` or a compatible field addition. Do not remove or rename a field in v1 once a client depends on it. Phase 01 has no external client calling these routes yet; the Android app does not.

## Errors

```json
{
  "error": {
    "code": "not_found",
    "message": "Not Found",
    "request_id": "..."
  }
}
```

Validation uses code `validation_error`, HTTP 422, and a `details` array of `loc`, `msg`, and `type`. The raw input is not echoed. Application errors use `AppError`.

`X-Request-ID` is accepted when it matches `[A-Za-z0-9._-]{1,64}`. Otherwise the server generates one. The response always sends the header.

## Authentication

None. Do not send a bearer token; nothing checks it. The next authenticated route must reject missing credentials. It must not default to a demo user.

## Implemented routes

### `GET /api/v1/health`

Query `verbose` is an optional boolean.

```json
{"status": "ok", "service": "thanos-ai", "version": "0.1.0", "environment": null}
```

`environment` is set only when `verbose=true`. It is the app environment name, never a URL.

### `GET /api/v1/ready`

```json
{"status": "ready", "checks": {"config": "ok", "database": "not_configured"}}
```

`database` is `not_configured`, `ok`, or `unavailable`. HTTP 503 when `status` is `not_ready`. `ready` with `not_configured` means the process is up and no database was configured. It does not mean PostgreSQL is healthy.

## Streaming draft, not implemented

A test asserts `POST /api/v1/ai/completions` is not registered.

When Module 02 grows a real adapter, token streaming is SSE:

- Request: `POST /api/v1/ai/completions`
- `Accept: text/event-stream`
- Event `chunk`, data `{"delta": "...", "done": false}`
- Final event `done` with usage metadata that came from the provider, or nulls if the provider omitted usage
- Errors use the JSON error object before the stream starts. A mid-stream failure is an SSE event named `error`, then close.

WebSocket is not the token channel (ADR 006).

## OpenAPI

`/api/v1/openapi.json` and `/api/v1/docs` describe the implemented routes. Swagger UI is not an authentication bypass because those routes are public liveness checks. Revisit when private routes exist: docs should not become an open admin panel.

## Phase 03 AI and market routes

`GET /api/v1/ai/providers` — configuration flags only. `live_tested` is false. No secrets.

`GET /api/v1/ai/models` — registered models. Empty when no provider has both its credential and a model list (the owner's choice or `THANOS_*_MODELS`).

`GET /api/v1/ai/models/selection` (CP-038, `system:read`) — per provider:
- `models`: the ids in use;
- `source`: `selection` (chosen by the owner), `settings` (`THANOS_<PROVIDER>_MODELS`) or null;
- `credential`: `set`, `missing` or `not_required`. The key itself is never returned.

The response also has `configurable` (false when `THANOS_MODEL_SELECTION_PATH` is unset) and `max_models` (20).

`PUT /api/v1/ai/models/selection/{provider}` (CP-038, `agents:configure`, write, audited) — body `{models: [id, ...]}`. It replaces that provider's chosen list; an empty list clears it, and the settings list applies again.
- An id is 1–100 characters of letters, digits and `. _ : / @ + -`; at most 20 per provider.
- 404 `unknown_provider`; 409 `model_selection_not_configured`; 422 `invalid_model_selection`.
- The response is the same as the GET.

`POST /api/v1/ai/intelligence/discovery` lists a provider's models when only its key is set (CP-038). A listed model does not route until it is chosen.

`POST /api/v1/ai/chat` — body `{model, messages, strategy, task, requires_vision}`.
- HTTP 409 `provider_not_configured` or `no_eligible_model` when nothing can be called.
- HTTP 402 when a known estimate exceeds `THANOS_MAX_REQUEST_COST_USD`.
- HTTP 429 `provider_rate_limited`, with `Retry-After`, when the provider rate limited the request or every eligible provider is still in the wait it asked for. Such a provider is not called again before that wait ends (CP-038).
- HTTP 502 on other provider failures.

The assistant text is the provider payload, never a local placeholder.

**Rate limits (CP-038).** Every 429 or 503 that knows the wait sends `Retry-After` in seconds, and the same value as `error.details.retry_after_s`. This covers the API limiter (`rate_limited`), search (`rate_limited`, `search_rate_limited`) and chat (`provider_rate_limited`).

`POST /api/v1/ai/chat/stream` — `text/event-stream` with `routing.completed`, `response.delta`, `response.completed`, `response.failed`. HTTP 409 when streaming is not declared for the selected model.

`GET /api/v1/market/candles?symbol=&day=YYYY-MM-DD&limit=` — historical Dukascopy minutes for an allowlisted symbol. HTTP 502 when the archive does not return a file. No synthetic candles.

## Phase 04 agent routes

These routes are unauthenticated, like the rest of v1. They do not return system instructions.

`GET /api/v1/agents` — definitions. `health` is `defined`. `langgraph` is `not_installed`. `instantiated` is 0.

`GET /api/v1/agents/health` — orchestrator, in-process workers, queue `not_configured`, state `memory` or `file`, `mt5` `reserved_denied`, `live_trading` false.

`GET /api/v1/agents/metrics` — counts from the process store. Not a tracing system.

`GET /api/v1/agents/{agent_id}` — one definition. `instructions_exposed` is false.

`PUT /api/v1/agents/{agent_id}` — body is only `model_strategy`. Extra fields, including `allowed_tools`, are HTTP 422. Permissions do not change.

`POST /api/v1/agents/runs` — body `{objective, idempotency_key?}`. HTTP 200 with the run. `status=failed` and `final=null` when the model gateway has no provider. That is not a successful answer. HTTP 429 when the store holds 30 runs.

`GET /api/v1/agents/runs` and `GET /api/v1/agents/runs/{run_id}` — stored runs. Unknown id is HTTP 404 `unknown_run`.

`POST /api/v1/agents/runs/{run_id}/cancel` — only `waiting_approval` or `running`. A finished run is HTTP 409.

`POST /api/v1/agents/runs/{run_id}/retry` — only a failed task marked retryable, and only once. Otherwise HTTP 409.

`GET /api/v1/agents/approvals` — pending and decided approvals. `approver_authenticated` is false.

`POST /api/v1/agents/approvals/{approval_id}` — body `{decision: approve|reject, approver}`. Approve still does not delete a file. The task error becomes `tool_not_implemented`.

## Phase 05 memory routes

`GET /api/v1/memory/health` works when the store is unset and returns `store=not_configured`. Writes then return HTTP 409 `memory_not_configured`.

`owner_id` is required on data routes and is not an authenticated identity. See `docs/MEMORY_API.md`. RAG with `generate=true` and no provider returns `answer: null`.

## Phase 06 web routes

`GET /api/v1/web/health` reports `search=not_configured` when no Brave key and no keyless provider is set, and `playwright=not_installed`.
- Otherwise `search` names the providers in order, for example `duckduckgo,wikipedia,openalex`.
- `search_providers` gives each one's `cooldown_s` (CP-038), and `searches_per_hour` the per-owner limit.

`POST /api/v1/web/search` with no provider returns HTTP 409 `search_not_configured`. It does not include hits.
- Otherwise it returns `{provider, cached, hits, fallback}`. `fallback` lists the providers skipped, with their codes (`cooling_down`, `search_rate_limited`, `search_blocked`, `search_failed`, `no_hits`), or is null.
- 429 `rate_limited` above the per-owner window; 429 `search_rate_limited` when every provider is rate limited; 502 `search_failed` when every provider failed. A 429 carries `Retry-After`.

`POST /api/v1/web/fetch` reads one public URL or refuses it. Redirects are not followed. See `docs/WEB_INTELLIGENCE.md`.

## Phase 07 engineering routes

Prefix `/api/v1/engineering`. Not authenticated. Errors use the standard envelope with the engine's code (for example `outside_roots` 403, `project_not_found` 404, `workspace_busy` 409, `program_not_allowed` 403, `delete_requires_approval` 403, `source_dirty` 409, `patch_conflict` 409). See `docs/SOFTWARE_ENGINEERING_ENGINE.md`.

| Method and path | Purpose |
| --- | --- |
| `GET /health` | roots configured, sandbox runtime and availability, model caller, memory, run statuses, allowed programs |
| `GET /agents` | the 20 engineering agents and their schemas. `provider` is null |
| `GET /workflows` | workflows A–J with stages |
| `GET /projects`, `POST /projects {path}` | list; register a git repository under `THANOS_ENGINEERING_ROOTS` (201) |
| `GET /projects/{id}`, `DELETE /projects/{id}` | details with HEAD, branch, dirty count; unregister (files untouched) |
| `GET /projects/{id}/profile` | repository intelligence |
| `GET /projects/{id}/instructions` | AGENTS.md / CLAUDE.md wrapped as untrusted |
| `POST /projects/{id}/index?refresh=` | build or reuse the Python index; includes `stale` |
| `GET /projects/{id}/query?kind=&q=` | `search`, `impact`, `definitions`, `callers`, `tests_for` (need `q`), `cycles`, `duplicates`, `dead_code`, `routes`, `models` |
| `GET /projects/{id}/git` | status, branches, log. Read only |
| `GET /projects/{id}/dependencies` | dependency inventory |
| `POST /projects/{id}/review {operations}` | validate and review operations against the source without writing |
| `POST /dependencies/assess` | checklist record with OSV advisories and optional GitHub metadata. `approved` and `installed` are always false |
| `POST /plans` | deterministic plan; no model call |
| `POST /runs` (202), `GET /runs`, `GET /runs/{id}` | start, list, poll |
| `POST /runs/{id}/cancel` | stop; kills labelled containers |
| `POST /runs/{id}/apply`, `POST /runs/{id}/rollback` | open an `apply_to_source` or `rollback_source` approval |
| `GET /approvals?pending=`, `POST /approvals/{id} {decision, approver}` | list; decide |
| `GET /workspaces`, `POST /workspaces {project_id}` (201) | list; create a clone |
| `GET /workspaces/{id}`, `GET /workspaces/{id}/diff` | details with usage; diff from the base commit |
| `POST /workspaces/{id}/changes {operations, allow_delete}` | operator edits after static review; a critical finding returns `applied: false` |
| `POST /workspaces/{id}/reset`, `DELETE /workspaces/{id}` | discard changes; remove the clone |
| `GET /workspaces/{id}/tests`, `POST /workspaces/{id}/tests {suite_id, targets, timeout_seconds}` | discover; run one suite in the sandbox and return a Test Evidence Record |
| `POST /debug/analyze {project_id?, output}` | failure parse and ranked hypotheses |

A Test Evidence Record has `status` in `passed`, `failed`, `not_run`, `timeout`, `error`. `not_run` is returned whenever the sandbox is unavailable. `coverage` is `not_measured`.

## Phase 08 discovery routes

Prefix `/api/v1/discovery`. See `docs/DISCOVERY_ENGINE.md`.

| Route | Result |
| --- | --- |
| `GET /status`, `GET /agents` | configuration, limits, steps; the ten agents and their steps |
| `GET /datasets`, `GET /datasets/{id}/{version}` | list; manifest with quality report and lineage |
| `POST /datasets/csv` (201), `POST /datasets/synthetic` (201), `POST /datasets/resample` | import (quality-assessed, rejected versions stored); labelled synthetic walk; derived timeframe |
| `POST /chart`, `POST /patterns`, `GET /patterns/stored` | pattern records with evidence; stored patterns |
| `POST /causal` | relations graded `none`/`association`/`predictive`/`causal_candidate`, with assumptions |
| `POST /backtests` | backtest, DNA registration, experiment record; `chart` plus `chart_matches_records` |
| `POST /backtests/render`, `POST /replay` | offline HTML; step-wise frames from the same simulator |
| `POST /adversarial`, `POST /portfolio` | adversarial report with `report_hash`; allocations and risk |
| `GET /negative`, `GET /strategies`, `GET /strategies/{version_id}`, `GET /lineage/{strategy_id}` | negative knowledge search; DNA, status history, lineage |
| `POST /strategies/{version_id}/promote {status, approver, reason}` | human transition; `live` → 403 `live_trading_disabled` |
| `POST /cycles` (202), `GET /cycles`, `GET /cycles/{id}`, `POST /cycles/{id}/cancel`, `POST /cycles/{id}/resume` | sixteen-step loop with checkpoints |
| `GET /experiments`, `GET /audit` | append-only records |

Errors:

| Code | Status | When |
| --- | --- | --- |
| `research_not_configured` | 503 | no data path is set |
| `dataset_rejected` | 422 | the dataset failed the quality gate |
| `dataset_too_large` | 413 | the dataset exceeds the size limit |
| `invalid_research_request` | 400 | any other invalid request |

NaN and infinity are returned as `null`.

## Phase 09 intelligence routes

Prefix `/api/v1/intelligence`. See `docs/CHART_INTELLIGENCE.md`.

| Route | Result |
| --- | --- |
| `GET /status`, `GET /evidence-levels`, `GET /sessions` | orchestrator state and limits; ladder levels and rules; session conventions |
| `POST /research` (201) | manual 11-step job `{dataset_id, version, depth, objectives, timeframes, compare_with, horizon}`; `created=false` when the same config is already queued, running or paused |
| `POST /autonomous/scan` (201), `POST /autonomous/{start\|stop\|pause\|resume}`, `GET /universe` | scan job (include/exclude, ≤ 50 instruments); worker control; available datasets |
| `GET /jobs`, `GET /jobs/{id}`, `POST /jobs/{id}/{pause\|resume\|cancel}` | jobs with stage, progress, checkpoint, error; transitions checked |
| `POST /schedules` (201), `GET /schedules`, `POST /schedules/{id}/{enable\|disable}` | interval ≥ 300 s |
| `POST /acquire` (201) | Dukascopy acquisition job; allowlisted symbol, 1..400 days |
| `GET /profiles`, `GET /patterns`, `GET /patterns/{key}`, `POST /patterns/{key}/view` | stored profiles; pattern evaluations; one pattern with lineage and approvals; chart view of its occurrences |
| `POST /patterns/{key}/review` (201) | records `approved_for_integration_review` by a named actor; refused for synthetic data or evidence below `walk_forward_validated` |
| `GET /hypotheses`, `GET /negative-knowledge` | hypotheses with tests; what not to retest |
| `GET /relationships[?history=true]` | latest study per pair (or all) with `status` (`current`/`needs_revalidation`); never causal |
| `GET /rankings` | seven lists with criteria and the disclaimer "research priority, not a trading opportunity" |
| `GET /lineage/{kind}/{id}` | ancestry and descendants |
| `GET /reports`, `GET /reports/{id}?format=json\|md\|html` | 19-section hashed reports |
| `GET /context/{instrument}` | advisory research context; `live_execution: "refused"` |
| `POST /chart`, `POST /chart/html`, `POST /replay`, `POST /challenge` | annotated chart payload with `events_hash`; offline HTML; point-in-time frames (≤ 3000 bars); adversarial challenge |
| `GET /dashboard` | sections `A_overview` … `I_knowledge` |

Errors:

| Code | Status | When |
| --- | --- | --- |
| `research_not_configured` | 503 | no data path is set |
| `job_not_found`, `pattern_not_found`, `report_not_found` | 404 | unknown id |
| `dataset_rejected` | 422 | the dataset failed the quality gate |
| `live_trading_disabled` | 403 | a live request reached the research interface |
| `invalid_research_request` | 400 | any other invalid request, including a refused job transition or lineage link |

## Phase 10 workflow routes

Prefix `/api/v1`. See `docs/WORKFLOW_ENGINE.md`. Application errors may carry a `details` object (for example the validation report of a refused definition).

| Route | Result |
| --- | --- |
| `GET /workflow-system`, `GET /workflow-tasks` | database, queue (`redis` with length/pending, `unavailable`, or `not_configured`), workers with heartbeat age, counts by status, outbox backlog, open dead letters, pending approvals, `authenticated: false`, `live_trading: "disabled"`; task declarations |
| `GET /workflows`, `POST /workflows` (201), `POST /workflows/validate` | list; create version 1; validate a draft without saving (`valid`, `errors`, `warnings`, `order`) |
| `GET /workflows/{id}[?version=n]`, `PUT /workflows/{id}`, `POST /workflows/{id}/validate` | one version with `content_hash` and definition; a new version only when the hash changes (`changed`); revalidate the stored version against today's registry |
| `POST /workflows/{id}/execute\|enable\|disable` | execute takes `{inputs, version}` and an optional `Idempotency-Key` header; returns `{run, created}` |
| `GET /workflow-runs[?workflow_id&status&limit&offset]`, `GET /workflow-runs/{id}`, `GET /workflow-runs/{id}/steps`, `GET /workflow-runs/{id}/events` | runs with `step_counts`; steps with attempts; events and stored transitions |
| `POST /workflow-runs/{id}/pause\|resume\|cancel` | `{actor, reason}`; transitions checked |
| `POST /workflow-runs/{id}/steps/{step}/resolve` | trusted networks only; `{outcome: completed\|failed\|retry, operator, note, output}` for a step whose outcome is uncertain |
| `GET /workflow-approvals[?status&run_id]`, `GET /workflow-approvals/{id}`, `POST /workflow-approvals/{id}/approve\|reject` | decisions from trusted networks only; `{approver, note, action_hash}`; approver stored as `unauthenticated:<name>@<ip>` |
| `GET /workflow-schedules`, `POST /workflow-schedules` (201), `GET /workflow-schedules/{id}`, `POST /workflow-schedules/{id}/enable\|disable` | `once`, `interval` (≥ 60 s) or `cron` with an IANA time zone and `missed_policy` `skip`\|`run_once`; get includes run history |
| `GET /workflow-events[?run_id&type&limit]`, `POST /workflow-events` (201), `GET /workflow-events/{id}` | typed events; POST publishes only `workflow.signal.*`, from trusted networks |
| `GET /workflow-subscriptions`, `POST /workflow-subscriptions` (201), `POST /workflow-subscriptions/{id}/enable\|disable` | event type or `workflow.signal.*` glob, filter, inputs from `$event.*`, `max_per_hour` |
| `GET /workflow-dead-letters` | messages that exceeded five deliveries or could not be handled |

Errors:

| Code | Status | When |
| --- | --- | --- |
| `workflows_not_configured` | 503 | neither `THANOS_WORKFLOW_URL` nor `THANOS_DATABASE_URL` is set |
| `untrusted_client` | 403 | an approval decision, resolve or signal from outside loopback and `THANOS_WORKFLOW_TRUSTED_NETWORKS` |
| `unknown_workflow`, `unknown_version`, `unknown_execution`, `unknown_step`, `unknown_approval`, `unknown_schedule`, `unknown_event`, `unknown_subscription`, `unknown_action` | 404 | unknown id or action |
| `invalid_definition`, `invalid_inputs`, `invalid_output`, `secret_in_inputs`, `id_mismatch`, `bad_decision`, `bad_outcome`, `bad_schedule`, `invalid_event`, `event_type`, `invalid_subscription`, `rate` | 422 | refused input |
| `workflow_exists`, `workflow_disabled`, `definition_invalid_now`, `idempotency_conflict`, `call_depth`, `cannot_pause`, `cannot_resume`, `cannot_cancel`, `approval_not_pending`, `stale_approval`, `not_uncertain`, `conflict` | 409 | state does not allow it |

## Phase 11 quant routes

Prefix `/api/v1/quant`. The full table and error codes are in `docs/QUANT_LAB.md` section 7.

- Reads:
  - `status`;
  - `instruments[/{symbol}[/coverage]]`;
  - `providers[/{id}[/health]]`;
  - `acquisitions[/{id}]`;
  - `datasets[/{id}/{v}[/quality|/lineage|/coverage]]`;
  - `experiments[/{id}[/results|/reproducibility|/report]]`;
  - `runs/{id}`;
  - `comparisons/{id}`.
- Writes:
  - `POST acquisitions` (202);
  - `POST acquisitions/{id}/cancel|resume`;
  - `POST experiments` (201);
  - `POST experiments/{id}/run` (202);
  - `POST runs/{id}/cancel`;
  - `POST comparisons` (201);
  - `POST multimarket`.
- Acquisition and run controls answer 403 `untrusted_client` outside loopback and `THANOS_WORKFLOW_TRUSTED_NETWORKS`.
- A refused dataset gate answers 422 `dataset_gate_failed` with `details.items`, one entry per dataset.
- Without `THANOS_RESEARCH_DATA_PATH` the lab answers 503 `quant_not_configured`. Static instrument metadata stays readable.
- Later routes on the same prefix: `feeds` (M19, M20), `catalogue` and `resolve` (M20), `microstructure` (M23), `replays[/{id}[/frames]]` and `costs` (M24). See `docs/QUANT_LAB.md` §12 to §15 and `docs/PHASE14_API_SECURITY_MATRIX.md`.

## Phase 12 AMQI X routes

Prefix `/api/v1/amqi`. Details are in `docs/AMQI_X.md`, section 8.

- Reads:
  - `status`, `policy`, `opportunities`;
  - `programs[/{id}]`;
  - `knowledge[/{id}]`;
  - `hypotheses/{id}/transitions`;
  - `lifecycle`, `trials`, `decisions`, `genomes/similar`;
  - `synthetic/scenarios`, `calibration`;
  - `experiments[/{id}]`: every study run, failed ones included (404 `unknown_experiment`).
- Writes:
  - `POST programs` (202);
  - `POST programs/{id}/pause|resume|cancel`;
  - `POST time-machine`;
  - `POST synthetic` (only a trusted client may set `save`);
  - `POST narrate`;
  - `POST experiments/{id}/reproduce`: trusted-only, runs one study in the request, answers a verdict (`reproduced`, `not_reproduced`, `code_changed`, `data_changed`) and 409 `amqi_rejected` for an unknown id.
- Program create and controls answer 403 `untrusted_client` outside loopback and `THANOS_WORKFLOW_TRUSTED_NETWORKS`.
  - 429 `too_many_programs` above `THANOS_AMQI_MAX_PROGRAMS` active programs.
  - 503 without the workflow engine.
  - 409 `amqi_rejected` for a control the program state does not allow.
- `narrate` answers:
  - 409 `amqi_narration_disabled` in `full_offline`, or when no provider and model are selected;
  - 409 `amqi_provider_mismatch` when the registry would route elsewhere;
  - 502 when the gateway reports a different route.
  The model is never switched.
- Without `THANOS_RESEARCH_DATA_PATH`, `status` answers `not_configured` and the data routes answer 503 `amqi_not_configured`.

## Phase 13 trading routes

Prefix `/api/v1/trading` (46 routes). Details are in `docs/TRADING.md`; the bridge envelope is in `docs/MT5_BRIDGE_PROTOCOL.md`. **There is no order route to any broker.** `status` always reports `live_trading: "disabled"` and `mode: "paper_only"`.

- Reads:
  - `status`, `capabilities`, `symbols`, `protocol`;
  - `mt5/status`, `mt5/terminals/{id}`, `mt5/account`, `mt5/symbols`, `mt5/positions` (broker positions, read-only), `mt5/market-data`, `mt5/messages`;
  - `strategies[/{version}]`, `strategies/{version}/eligibility|versions`;
  - `experiments`, `holdout/reservations`;
  - `paper/accounts[/{id}]`, `paper/accounts/{id}/positions|orders|trades`, and the aggregates `paper/positions|orders|trades`;
  - `trades/{trade_id}` (the full event history);
  - `risk/profiles`, `risk/exposure?account_id=`;
  - `kill-switch`, `journal` (entries plus hash-chain integrity).
- Writes (403 `untrusted_client` outside loopback and `THANOS_WORKFLOW_TRUSTED_NETWORKS`):
  - `POST mt5/connect|disconnect` (pair or unpair a terminal) and `POST mt5/requests` (bars, ticks, symbol or depth, answered by the EA);
  - `POST strategies` (register a package, 422 `invalid_package` with `reasons`), `POST strategies/{version}/evaluate` (runs the ladder in the request), `POST experiments/{id}/replay`;
  - `POST holdout/reservations/{id}/compromise`;
  - `POST symbols` (operator-declared spec, with a reason);
  - `POST paper/accounts`, `POST paper/accounts/{id}/start|pause|resume|stop` (404 `unknown_action` for anything else), `POST paper/accounts/{id}/review`;
  - `POST risk/profiles` (422 `invalid_risk_profile`), `POST risk/evaluate`;
  - `POST kill-switch` (`scope` global|account|strategy, `target`, `engaged`, `reason`);
  - `POST execution/simulate`.
- Bridge: `POST mt5/bridge` takes the raw signed body with `X-Thanos-Signature: hex(HMAC-SHA256(secret, body))`.
  - It must come from a trusted network.
  - Errors: 503 `bridge_not_configured`, 401 `bad_signature`, 403 `not_paired`, 404 `unknown_terminal`, 400 `malformed` or `protocol_mismatch`, 413 `too_large`, 409 `unknown_session`.
- Other errors:
  - 409 `trading_rejected` (a ladder, account or limit refusal) and 409 `invalid_transition`;
  - 422 `dataset_rejected`;
  - 404 `unknown_dataset`, `unknown_strategy`, `unknown_account`, `unknown_trade`, `unknown_reservation`;
  - 400 `invalid_request`.
- Without `THANOS_RESEARCH_DATA_PATH`, `status` answers `not_configured` and the other routes answer 503 `trading_not_configured`. Without the workflow engine, paper accounts cannot start.
- No response carries the bridge secret, a broker password, an account login (only an HMAC hash) or a terminal path.

## Earlier web boundary (superseded)

Before Phase 06, `GET /api/v1/web/health` returned `search=not_implemented` and there was no search route. Phase 06 replaced that; see the Phase 06 section above.




## Master Plan v1 routes (CP-055)

All are under `/api/v1`, authenticated by the route policy, and loopback-only by existing policy where applicable:

- `POST /quant/acquire-best` (202), `GET /quant/acquire-best/status` — source ranker plan/acquisition.
- `POST /quant/tests` (202; body `instrument`, `timeframe`, `window`, optional `strategy_ref` or `idea_candidate_id`, `risk_per_trade`, `assumptions`, `depth`, `origin`) — requires a research focus; errors: 409 `no_research_focus` (`details.cta = set_focus`), 409 `outside_research_focus`, 400 `invalid_strategy`, 409 `formalize_first`, 409 `no_source`.
- `GET /quant/tests`, `GET /quant/tests/{test_id}`, `GET /quant/tests/{test_id}/report` (report body at top level plus `test_id`, `report_id`), `GET /quant/tests/{test_id}/trades`, `POST /quant/tests/{test_id}/reproduce` — report is write-once; reproduce returns `{same, deterministic_hash, original_deterministic_hash, ...}`.
- `GET /quant/command/summary` — focus, stored counts, newest reports, `not_live = true`.
- `POST /infinity/focus-run` (202) — idempotent composite for focus targets.
- `GET /infinity/graph?filter=robust|rejected|user|system&limit=200` — deterministic nodes/edges/contradictions.
- `GET /infinity/improve/summary` — failures, negative knowledge, eligible parents, open proposals, mutation permission.
- `POST /infinity/programs` now needs a research focus (409 `no_research_focus`, `details.cta = set_focus`).

## Market science knowledge and reasoning routes (CP-056)

All are under `/api/v1`, authenticated by the route policy and listed in `docs/PHASE14_API_SECURITY_MATRIX.md` (436 entries). No route places orders or enables live trading.

- `GET /knowledge/catalog?domain=&data_source=&status=` — nine-domain catalogue (version `1.0`, 112 entries), `indicator_groups`, `data_sources`, `epistemic_statuses`, `catalog_hash`. Unknown domain → 400 `invalid_request`.
- `GET /knowledge/catalog/{entry_id}` — `{version, entry}`; unknown id → 404 `unknown_entry`.
- `GET /knowledge/documents?as_of=&domain=&kind=&evidence_quality=&q=&include_outdated=&include_superseded=&limit=` — point-in-time listing/search (`limit` 1–500). Needs `THANOS_KNOWLEDGE_PATH`; without it → 503 `knowledge_not_configured`.
- `POST /knowledge/documents` — append a validated version of a document (same `doc_id` increments `version`). Returns `{document, contradictions, stored, notice}`. Errors: 400 `invalid_document`, `invalid_request`,   `source_required`, `available_before_published`, `unknown_superseded_document`; 500 `corrupt_log` (hash chain broken).
- `GET /knowledge/documents/{doc_id}?as_of=` — active version at `as_of` plus `versions` count; 404 `unknown_document` when no version was available then.
- `GET /knowledge/documents/{doc_id}/history` — all stored versions (including future-available ones); 404 `unknown_document`.
- `GET /knowledge/contradictions?as_of=&doc_id=` — explicit `contradicts` relationships and conflicting claims among active non-superseded documents.
- `GET /knowledge/outdated?as_of=` — documents superseded or past `review_after`.
- `POST /knowledge/fundamentals/available` — body `{observations, decision_time}` only; returns schema `thanos.fundamentals_point_in_time.v1` with `available`, `excluded_not_yet_available`, `invalid`, `counts`. A usable observation has `available_at <= decision_time`.
- `POST /reasoning/analyze` — body fields `observation` plus optional `context`, `evidence`, `hypotheses`, `probability`, `as_of`; returns schema `thanos.reasoning.v1` with the 11 sections in order, `autonomous_questions`, `excluded_lookahead_evidence`, `not_trading_advice: true`, `live_execution: "refused"`, `deterministic_hash` and `reasoning_hash`. Decisions are `observe_only`, `hypothesis_open`, `hypothesis_supported`, `hypothesis_rejected` or `insufficient_evidence`; `trading_instruction` is always false. Errors: 400 `invalid_input`, `invalid_observation`, `invalid_hypothesis`, `invalid_evidence`, `invalid_probability`, `future_calibration_evidence`, `validation_ref_required`.
- `POST /quant/tests` reports and `GET /quant/tests/{test_id}/report` include the new metrics `annualized_return`, `calmar`, `max_consecutive_wins` and `slippage_cost` (plus `costs.slippage_cost` and per-trade `slippage_cost`).

# Workflow and automation engine (Module 09)

Phase 10 (prompt 10/15) implements Module 09. Code: `ai/workflows/` (13 modules), `backend/app/services/workflow_runtime.py`, `backend/app/api/v1/workflows.py`, `backend/app/workers/main.py`, Alembic `0005_workflows`. Tests: `backend/tests/test_phase10.py`, `test_phase10_api.py`, `test_phase10_infra.py`.

Status: IMPLEMENTED. Not VERIFIED: no device test, no Compose run (no Docker daemon in the authoring environment), and no authentication exists (Module 13).

## What it will not do

The registry refuses any task that declares one of these permissions: `trading`, `order_execution`, `broker_settings`, `shell`, `code_execution`, `source_write`, `git_push`, `security_policy`. No such task exists. A definition is JSON data, never code: it names registered task ids, and the engine never imports a module or evaluates an expression from a definition. Conditions use a fixed operator table. Live trading stays hard-disabled. `engineering.review` returns a preview only; it does not apply, commit or push. The worker container has no Docker socket and runs with the sandbox disabled.

## Definitions

A definition has an id, name, input schema, steps (at most 100), outputs, a default retry policy and limits (`max_concurrent_steps`, `deadline_s`, default 86 400 s). Each save that changes the canonical JSON creates a new immutable version with a SHA-256 `content_hash`. An unchanged save does not create a version. Running executions keep the version they started with.

Step types:

| Type | Behaviour |
| --- | --- |
| `task` | Runs a registered task with resolved inputs. |
| `condition` | Evaluates `op(left, right)` from a fixed table and activates one branch; the other branch is skipped. |
| `parallel` | Activates several branches at once. |
| `join` | Waits for its dependencies (`join_mode` `all` or `any`). |
| `delay` | Waits `delay_s` (at most 7 days) without holding a worker. |
| `approval` | Creates an approval bound to the action hash and waits. |
| `emit_event` | Publishes a `workflow.signal.<name>` event only. |
| `workflow_call` | Starts a child execution. Self-calls and cycles are refused; depth is at most 3. |

Validation (`validation.py`) reports structured errors: duplicate ids, missing dependencies, cycles, type-field misuse, unknown tasks and inputs, missing required inputs, unreachable steps, references to steps that are not ancestors, malformed references, and secret-looking input keys. References are `$input.x`, `$steps.<id>.output.x` and `$steps.<id>.status`; `$$` escapes a literal dollar. Inputs are limited to 64 KiB, outputs to 256 KiB, nesting to 8 levels. Keys that look like secrets are redacted in stored payloads.

## Tasks

Each task declares its id, input and output schema, permissions, timeout, whether it is retryable and idempotent, whether it requires approval, and its external access. Registered tasks are adapters over existing engines:

| Task | Engine | Notes |
| --- | --- | --- |
| `data.map` | none | Reshapes values. |
| `agents.run` | Module 03 orchestrator | Fails closed without a provider (`provider.unavailable`). |
| `web.search`, `web.fetch` | Module 05 | Unconfigured search is `not_configured`, not success. Fetch keeps the SSRF guard. |
| `memory.search` | Module 04 | Read only. |
| `memory.add` | Module 04 | Requires approval; not idempotent. |
| `engineering.debug`, `engineering.review` | Module 06 | Read-only debug and a review preview. |
| `discovery.cycle` | Phase 08 discovery | Pending/poll with a deterministic cycle id. |
| `intelligence.research`, `intelligence.scan` | Phase 09 orchestrator | Submit, then poll the job. |

Capabilities that are not configured in a process make their tasks fail with `not_configured`.

## Execution and state

PostgreSQL (or SQLite for local tests) is authoritative. Every row uses optimistic concurrency (`row_version`); conflicts retry. Executions and steps follow explicit transition tables (`state_machine.py`), and each transition is stored in `wf_transitions`, which refuses update and delete.

Work is queued through a transactional outbox (`wf_outbox`). A relay publishes rows to Redis Streams (`thanos:wf:tasks`, consumer group `thanos-workers`). Without Redis, workers claim outbox rows directly from the database. Message handlers are idempotent, so a message delivered twice does no harm.

Workers register, heartbeat every 10 s, claim steps with a 60 s lease that is extended while the task runs, and acknowledge after the result is stored. A message delivered more than 5 times is dead-lettered. If Redis fails, the worker publishes `system.health.degraded`, switches to direct mode, and returns to Redis when it answers again.

Reconcile runs every 15 s. It handles:

- Expired leases. An idempotent task is retried. A non-idempotent task is failed with `outcome_uncertain`, and its execution goes to `recovery_required` until an operator resolves the step (`completed`, `failed` or `retry`, with a note).
- Due retries, delays and polls.
- Stale queued steps.
- Stalled executions.
- Expired approvals.
- Lost workers.

## Retries and idempotency

Failures are classified. Transient classes are `connection`, `timeout`, `unavailable`, `rate_limit`, `queue`, `database` and `worker_lost`; others include `invalid_input`, `contract`, `not_configured`, `rejected` and `internal`. An unknown exception is `internal` and is not retried. Only the classes in the step's `retry_on` are retried, with exponential backoff, jitter over the upper half, and a floor at any `retry_after` the task returned. `Idempotency-Key` on execute returns the existing run for 7 days.

## Approvals

An approval stores an `action_hash` over the execution, content hash, step, attempt, task, resolved inputs and approval spec. A decision that sends a different hash, or arrives after the action changed, is refused as stale. Decisions are accepted only from loopback or `THANOS_WORKFLOW_TRUSTED_NETWORKS`. The approver is stored as `unauthenticated:<name>@<ip>`. This is not authentication: Module 13 must replace it before the API leaves a trusted network.

## Scheduler

Schedule kinds are `once`, `interval` (at least 60 s) and `cron`, which is a 5-field expression evaluated in an IANA time zone. In a DST gap, a nonexistent local time is skipped. In a DST overlap, an ambiguous time fires once. A due time is claimed with a unique `(schedule_id, due_at)` row, so two workers cannot both fire it. Each run uses the idempotency key `schedule:<id>:<due>`. Missed runs follow `skip` or `run_once` with a 120 s grace period. A new schedule owes no runs from before its creation.

## Events

The bus has typed events: `workflow.*`, `approval.*`, `agent.task.completed`, `research.job.*`, `engineering.review.completed`, `provider.unavailable`, `system.health.degraded`, and `workflow.signal.*`. Each type has required payload fields. Subscriptions start a workflow when an event matches the subscription's type and filter. Event ids are deterministic, and a delivery is unique per (event, subscription).

Loop prevention refuses:

- chains of depth 3 or more;
- a workflow triggering itself;
- more than `max_per_hour` starts per subscription.

## API

All endpoints are under `/api/v1`. They return 503 `workflows_not_configured` when neither `THANOS_WORKFLOW_URL` nor `THANOS_DATABASE_URL` is set; the workflow tables use `THANOS_WORKFLOW_URL` when it is set, otherwise the main database.

- System:
  - `GET workflow-system`
  - `GET workflow-tasks`
- Workflows:
  - `GET/POST workflows`
  - `POST workflows/validate`
  - `GET/PUT workflows/{id}`
  - `POST workflows/{id}/validate`
  - `POST workflows/{id}/execute|enable|disable`
- Runs:
  - `GET workflow-runs`
  - `GET workflow-runs/{id}`
  - `GET workflow-runs/{id}/steps`
  - `GET workflow-runs/{id}/events`
  - `POST workflow-runs/{id}/steps/{step}/resolve` (trusted networks only)
  - `POST workflow-runs/{id}/pause|resume|cancel`
- Approvals:
  - `GET workflow-approvals`
  - `GET workflow-approvals/{id}`
  - `POST workflow-approvals/{id}/approve|reject` (trusted networks only)
- Schedules:
  - `GET/POST workflow-schedules`
  - `GET workflow-schedules/{id}`
  - `POST workflow-schedules/{id}/enable|disable`
- Events:
  - `GET workflow-events`
  - `POST workflow-events` (signals; trusted networks only)
  - `GET workflow-events/{id}`
- Subscriptions:
  - `GET/POST workflow-subscriptions`
  - `POST workflow-subscriptions/{id}/enable|disable`
- `GET workflow-dead-letters`

## Running it

The API creates tables itself on SQLite. On PostgreSQL, run `alembic upgrade head` first.

Start a worker with `python -m app.workers.main`. It needs `THANOS_WORKFLOW_URL` (or `THANOS_DATABASE_URL`), and `THANOS_REDIS_URL` if Redis is used. It exits with code 2 when neither database URL is configured, and stops cleanly on SIGTERM.

Compose adds a `worker` service. Redis is configured with AOF (`appendfsync everysec`) on a named volume. Without AOF, a Redis restart can lose stream entries. Reconcile republishes stale queued work, so that loss is recovered, though delayed.

The Android Workflows screen shows:

- system, queue and worker status;
- pending approvals, with approve and reject;
- definitions, with Run;
- runs, with steps, pause, resume and cancel;
- schedules.

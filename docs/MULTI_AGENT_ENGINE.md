# Multi-agent engine

Phase 04. Base commit before this work: `14a9e76`.

## What this is

THANOS owns planning, permissions, tool calls, approvals, and run history. Agent definitions are data. A definition is not a process. The orchestrator creates tasks for one run and drops them when the run finishes.

LangGraph stays `SELECTED_FOR_LATER_PHASE` and `installed=false`. It is not imported. Phase 03.5 required a pin, a startup test, and a license NOTICE before any install. Those were not added. The control plane is `ai/agents/`.

## What a run does

1. A deterministic planner classifies the objective. It does not call a model.
2. Tasks are pending, blocked, or approval-gated before any model call.
3. A model task calls `complete_chat` through `GatewayCaller`.
4. If no provider is configured, the task error is `provider_not_configured`, the run status is `failed`, and `final` is null.
5. Agent output is stored with trust `agent`. A later task sees it only inside `<untrusted_content>` in the user message. It is never copied into the system message.
6. `consensus` is `unresolved` when completed outputs differ, otherwise `not_claimed`. The value `agreed` is not produced.

## Left out

- LangGraph, LiteLLM, Qdrant, Playwright, Langfuse, Optuna, and every other Phase 03.5 candidate. None were installed.
- MT5 orders. Tool `mt5.orders` is `DENIED`. The words of the reserved slot are in every agent instruction. There is no endpoint, login, or password.
- Live trading. The settings flag still refuses to boot.
- Dukascopy fetches from the orchestrator. Quant objectives are `dataset_required`. No price is loaded or invented.
- Browser navigation, shell execution, experiment runs, and file deletion. Approval of `files.delete` still returns `tool_not_implemented`.
- Redis workers. Runs finish inside the HTTP request. Cancel applies to `waiting_approval`, not to an in-flight model call.
- Authenticated approvers. `approver_authenticated` is always false.
- Long-term memory. Workspace items live on the run only.
- A claim that Android was assembled. The Agent Center calls the API. Gradle was not run in the authoring environment.

## Limits

`Limits` caps task count, graph depth, one replan, parallel fan-out, duration, and retries. A retry reruns a retryable model failure and tasks that were blocked only because that dependency failed. `provider_not_configured` is not retryable. Duration expiry cancels pending tasks and does not call the model.

State is memory unless `THANOS_AGENT_STATE_PATH` is set. That file is JSON for restart of the same schema. It is not Postgres.

## API

See `docs/API_CONTRACTS.md`. Instructions are not returned. A body that tries to send `allowed_tools` is HTTP 422 because the update schema forbids extra fields.

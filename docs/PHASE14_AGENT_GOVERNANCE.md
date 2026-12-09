# Phase 14 agent governance

Every agent and every workflow task is a governed identity. It starts with the declared ceiling of what it may do. An owner can narrow that ceiling. Nobody can widen it beyond what the code declares, and no agent, task, grant or policy can ever obtain a prohibited operation.

## Identities

| Identity | Where it is declared | Identity string |
| --- | --- | --- |
| Phase 04 catalogue agents (orchestrator, researcher, critic and others) | `ai/agents/catalog.py`, as converted by `catalogue_policies()` | `agent:<agent_id>` |
| Phase 07 engineering agents | Phase 07 engineering agents are catalogue agents. They reach the sandbox only through the engineering service, whose routes need `engineering:run` or `engineering:approve`. | `agent:<agent_id>` |
| Phase 10 workflow tasks (including AMQI, quant and trading tasks) | Task registry `permissions`, as converted by `task_policies()` | `agent:task:<task_id>` |

A policy (`AgentPolicy` in `backend/app/security/agents.py`) has these fields:

| Field | Meaning |
| --- | --- |
| `operations` | The operations the identity may perform. |
| `tools` | The tools it may use. |
| `data_sources` | The data it may read. |
| `access` | `read`, or `read_write`, where writes are scoped to the identity's own run or account. |
| `network` | `none`, `provider_only` or `public_http_readonly`. |
| `calls_per_day` and `seconds_per_day` | Daily budgets. |
| `timeout_s` and `max_retries` | Per-call limits. |
| `workflow_types` | The workflow types the identity may run. |
| `approvals` | The approvals it requires. |

The default is read-only.

## Prohibited operations

These are defined in `ai/core/governance.py`. No policy, grant or role can hold one of them, and the check refuses them before it looks anything up:

- `files.access`, `files.delete`
- `shell.exec`, `code.execute`
- `package.install`
- `security.modify`, `permissions.modify`, `secrets.read`
- `trading.live`, `trading.live_permission`, `mt5.orders`
- `kill_switch.bypass`, `strategy.promote_live`
- `audit.disable`
- `self_grant`

A tool call to any of these (`tool:<op>`) is refused in the same way.

## Where the check runs

`AgentRegistry.check(agent_id, operation, context)` implements the `Governor` protocol. The engines in `ai/` accept a governor without importing the backend.

1. **Before every model call** by a Phase 04 agent: `ai/agents/engine.py`, operation `model.call`.
2. **Before an approved tool invocation**: `ai/agents/engine.py`, operation `tool:<tool_id>`.
3. **At every workflow step claim** (`ai/workflows/engine.py`, operation `workflow.task`). This covers the first start, a resume after a pause, a retry, and reassignment after a lost lease. A grant revoked or a kill switch engaged mid-run therefore stops the next step. A denied step fails with `permission_denied` and the run follows its normal failure path.

The check runs in this order. The first failure refuses, and every result is audited.

1. A prohibited operation answers `prohibited`, and the incident kind is `agent_prohibited` (high).
2. An identity without a declared policy answers `no_policy`.
3. A published policy whose stored hash does not match its body answers `policy_integrity`, and the incident kind is `audit_integrity` (critical). It fails closed: falling back to the declared ceiling would widen what an owner narrowed.
4. An engaged global or per-agent kill switch answers `global_kill` or `agent_kill`.
5. An operation outside the policy, with no active unexpired grant, answers `not_permitted`.
6. A daily call or seconds budget that is used up answers `budget_exhausted`.

Denials are counted separately and do not use up the budget.

## Changing a policy

- **`PUT /api/v1/governance/agents/{id}`** (`governance:manage`, owner only, idempotent, with a reason). It publishes a new version.
  - The new version can only narrow the declared ceiling. Operations, tools, data sources and approvals are intersected, and the numeric limits take the minimum.
  - The version is hashed and takes effect immediately.
- **`POST /api/v1/governance/agents/{id}/grants`** gives a temporary capability.
  - Only a human can grant one: an agent identity cannot grant to itself or to another identity.
  - The grant needs an expiry and a reason.
  - It can never name a prohibited operation.
  - `POST /governance/grants/{id}/revoke` ends it at once.
- **`POST /api/v1/governance/kill`** works at two scopes: global, or per agent.
  - Engaging needs `governance:kill`. Operators have it.
  - Releasing needs `governance:manage`, which only the owner has.
  - Every change raises a `kill_switch_change` event.

## Model output is untrusted

The provider guard (`backend/app/security/provider_guard.py`) handles model traffic in both directions:

- **Outbound.** Every prompt is redacted. Secret-shaped values are masked before they leave, and credentials are never part of a prompt.
- **Inbound.** A tool call that a model proposes is only a proposal.
  - It is validated against the agent's tool allowlist and the tool's argument schema.
  - Unknown or missing arguments, wrong types and prohibited operations are refused.
  - Nothing in the guard executes the proposal.
  - A proposal that names a grant, a role or a policy change is refused. Those exist only as human API calls.
- **Retrieved text.** Web pages, memories and documents are wrapped as untrusted (`wrap_untrusted`, from Phase 05) before they reach a prompt.
- **Circuit breakers.** Each provider has one: closed, then open after repeated failures, then half-open after a cool-down. Routing falls back to the next candidate whose breaker is closed. `provider.reset_breakers` is a recovery action.

## Trading governance

The separate engine in `research/trading/governance.py` runs immediately before a paper account is created, started, resumed or stepped. It recomputes every check from stored records:

- the request is paper only;
- the package hash;
- eligibility and the ladder history, with evidence;
- provenance;
- the risk profile and its hash;
- the instrument and the exposure limits;
- kill switches;
- for MT5 feeds, freshness and terminal identity;
- an authenticated non-model actor;
- journal integrity.

`GET /api/v1/governance/trading` shows the state, and `POST /api/v1/governance/trading/check` runs the check without acting.

## What an agent can never do

These limits hold by construction, and tests check each one:

- Enable live trading. No permission, operation, setting or route exists for it (see `test_no_agent_task_or_bridge_message_can_place_an_order` and `test_source_tree_has_no_order_execution_path`).
- Grant itself anything (`self_grant`, and agent actors refused at `/grants`).
- Read secrets. `secrets.read` is prohibited, and outbound redaction applies.
- Modify security policy, permissions or audit.
- Run a shell or install packages outside the Phase 07 sandbox, which humans start through the engineering API.

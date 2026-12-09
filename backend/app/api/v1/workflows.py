"""Workflow and automation API (Phase 10).

Definitions are data: steps name registered tasks; no code, shell command or
module path is accepted. Task steps run in the worker process, not here.

Since Phase 14 every route needs an authenticated identity with the route's
permission, and approvals and resolutions are recorded under that identity.
With THANOS_AUTH_MODE=disabled (local development only) the Phase 10 rule
remains: decisions are accepted only from loopback or
THANOS_WORKFLOW_TRUSTED_NETWORKS, and the name in the request is recorded as
``unauthenticated:<name>@<address>``: it identifies, it does not authenticate.
"""

from __future__ import annotations

import ipaddress
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from fastapi import APIRouter, Header, Query, Request
from pydantic import BaseModel, ConfigDict, Field

from ai.workflows.engine import EngineError
from ai.workflows.queue import QueueUnavailable
from app.core.errors import AppError
from app.services.workflow_runtime import WorkflowRuntime

router = APIRouter()

NAME = Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_.@-]+$")


@contextmanager
def _guard() -> Iterator[None]:
    try:
        yield
    except EngineError as exc:
        raise AppError(exc.code, exc.message, exc.status_code, exc.details or None) from exc


def _rt(request: Request) -> WorkflowRuntime:
    rt = getattr(request.app.state, "workflows", None)
    if rt is None:
        raise AppError(
            "workflows_not_configured",
            "Workflows need THANOS_WORKFLOW_URL or THANOS_DATABASE_URL.",
            503,
        )
    return rt


def _kick(rt: WorkflowRuntime, value: dict[str, Any]) -> dict[str, Any]:
    rt.kick()
    return value


def _client(request: Request) -> str:
    """The acting identity: the authenticated principal, else the address."""
    principal = getattr(request.state, "principal", None)
    if principal is not None and principal.kind not in ("insecure_dev", "anonymous"):
        return principal.id
    return request.client.host if request.client else "unknown"


def _trusted(request: Request, what: str = "approvals and recovery decisions are") -> str:
    """Return who may make a consequential decision.

    With authentication enforced (Phase 14) the route policy has already
    authorized an identity, and that identity is the actor: the caller's
    network address grants nothing. With authentication disabled (local
    development and the legacy tests only) the Phase 10 loopback or
    THANOS_WORKFLOW_TRUSTED_NETWORKS restriction still applies. The MT5
    bridge is not a person: its HMAC signature authenticates each message,
    and the network restriction stays as a second layer in every mode."""
    principal = getattr(request.state, "principal", None)
    if principal is not None and principal.kind not in ("insecure_dev", "anonymous", "bridge"):
        return principal.id
    host = request.client.host if request.client else "unknown"
    try:
        addr = ipaddress.ip_address(host)
    except ValueError as exc:
        raise AppError("untrusted_client", "the caller address is not trusted", 403) from exc
    nets = request.app.state.settings.workflow_trusted_networks
    allowed = addr.is_loopback or any(
        addr in ipaddress.ip_network(n.strip(), strict=False) for n in nets.split(",") if n.strip()
    )
    if not allowed:
        raise AppError(
            "untrusted_client",
            f"{what} accepted only from loopback or "
            "THANOS_WORKFLOW_TRUSTED_NETWORKS until authentication exists (Module 13)",
            403,
        )
    return host


# ------------------------------------------------------------------ models
class ExecuteIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    inputs: dict[str, Any] = Field(default_factory=dict)
    version: int | None = Field(default=None, ge=1)


class DecisionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    approver: str = NAME
    note: str = Field(default="", max_length=2000)
    # The action hash the approver was shown; a mismatch is refused as stale.
    action_hash: str | None = Field(default=None, min_length=64, max_length=64)


class ResolveIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    outcome: str = Field(pattern="^(completed|failed|retry)$")
    operator: str = NAME
    note: str = Field(min_length=1, max_length=2000)
    output: dict[str, Any] | None = None


class ControlIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    actor: str = NAME
    reason: str = Field(default="", max_length=500)


class ScheduleIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=120)
    workflow_id: str = Field(min_length=1, max_length=64)
    version: int | None = Field(default=None, ge=1)
    kind: str = Field(pattern="^(once|interval|cron)$")
    cron: str | None = Field(default=None, max_length=120)
    interval_s: float | None = Field(default=None, gt=0, le=366 * 86_400)
    run_at: float | None = None
    timezone: str = Field(default="UTC", max_length=64)
    start_at: float | None = None
    end_at: float | None = None
    missed_policy: str = Field(default="skip", pattern="^(skip|run_once)$")
    inputs: dict[str, Any] = Field(default_factory=dict)
    enabled: bool = True


class SubscriptionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=120)
    event_type: str = Field(min_length=3, max_length=96)
    workflow_id: str = Field(min_length=1, max_length=64)
    version: int | None = Field(default=None, ge=1)
    filter: dict[str, Any] = Field(default_factory=dict)
    inputs: dict[str, Any] = Field(default_factory=dict)
    max_per_hour: int = Field(default=60, ge=1, le=600)
    enabled: bool = True


class SignalIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    type: str = Field(min_length=3, max_length=96)
    payload: dict[str, Any] = Field(default_factory=dict)
    source: str = NAME
    correlation_id: str = Field(default="", max_length=64)


# ------------------------------------------------------------------ system
@router.get("/workflow-system")
def system(request: Request) -> dict[str, Any]:
    rt = _rt(request)
    queue: dict[str, Any] = {"mode": "not_configured"}
    if rt.queue is not None:
        try:
            queue = {"mode": "redis", **rt.queue.info()}
        except QueueUnavailable as exc:
            queue = {"mode": "redis", "status": "unavailable", "reason": str(exc)}
    with _guard():
        status = rt.engine.system_status()
    return {
        "status": "configured",
        "database": rt.backend,
        "queue": queue,
        "authenticated": False,
        "live_trading": "disabled",
        **status,
    }


def _decider(request: Request, claimed: str) -> str:
    """Who is recorded on an approval or resolution. An authenticated
    principal is recorded as itself; the free-text name in the body is kept
    only in local development, labelled unauthenticated with the address."""
    who = _trusted(request)
    principal = getattr(request.state, "principal", None)
    if principal is not None and principal.kind not in ("insecure_dev", "anonymous", "bridge"):
        return who
    return f"unauthenticated:{claimed}@{who}"


@router.get("/workflow-tasks")
def tasks(request: Request) -> dict[str, Any]:
    return {"tasks": _rt(request).registry.describe()}


# ------------------------------------------------------------- definitions
@router.get("/workflows")
def list_workflows(request: Request) -> dict[str, Any]:
    with _guard():
        return {"workflows": _rt(request).engine.list_workflows()}


@router.post("/workflows", status_code=201)
def create_workflow(body: dict[str, Any], request: Request) -> dict[str, Any]:
    with _guard():
        return _rt(request).engine.create_workflow(body, f"api@{_client(request)}")


@router.post("/workflows/validate")
def validate_draft(body: dict[str, Any], request: Request) -> dict[str, Any]:
    with _guard():
        return _rt(request).engine.validate_definition(body)


@router.get("/workflows/{workflow_id}")
def get_workflow(
    workflow_id: str, request: Request, version: int | None = Query(default=None, ge=1)
) -> dict[str, Any]:
    with _guard():
        return _rt(request).engine.get_workflow(workflow_id, version)


@router.put("/workflows/{workflow_id}")
def update_workflow(workflow_id: str, body: dict[str, Any], request: Request) -> dict[str, Any]:
    """Editing never changes a stored version: a changed definition becomes
    the next version, an identical one changes nothing."""
    with _guard():
        return _rt(request).engine.update_workflow(workflow_id, body, f"api@{_client(request)}")


@router.post("/workflows/{workflow_id}/validate")
def validate_stored(
    workflow_id: str, request: Request, version: int | None = Query(default=None, ge=1)
) -> dict[str, Any]:
    """Re-validate a stored version against this deployment's task registry."""
    with _guard():
        rt = _rt(request)
        stored = rt.engine.get_workflow(workflow_id, version)
        return {"version": stored["version"], **rt.engine.validate_definition(stored["definition"])}


@router.post("/workflows/{workflow_id}/{action}")
def workflow_action(
    workflow_id: str,
    action: str,
    request: Request,
    body: ExecuteIn | None = None,
    idempotency_key: str | None = Header(default=None, max_length=160),
) -> dict[str, Any]:
    rt = _rt(request)
    with _guard():
        if action == "enable":
            return rt.engine.set_enabled(workflow_id, True)
        if action == "disable":
            return rt.engine.set_enabled(workflow_id, False)
        if action == "execute":
            payload = body or ExecuteIn()
            run, created = rt.engine.start(
                workflow_id,
                payload.inputs,
                version=payload.version,
                idempotency_key=idempotency_key,
                actor=f"api@{_client(request)}",
            )
            rt.kick()
            return {"run": run, "created": created}
    raise AppError("unknown_action", "action must be execute, enable or disable", 404)


# ---------------------------------------------------------------- runs
@router.get("/workflow-runs")
def list_runs(
    request: Request,
    workflow_id: str | None = None,
    status: str | None = None,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> dict[str, Any]:
    with _guard():
        return {"runs": _rt(request).engine.list_executions(workflow_id, status, limit, offset)}


@router.get("/workflow-runs/{run_id}")
def get_run(run_id: str, request: Request) -> dict[str, Any]:
    with _guard():
        return _rt(request).engine.execution(run_id)


@router.get("/workflow-runs/{run_id}/steps")
def run_steps(run_id: str, request: Request) -> dict[str, Any]:
    with _guard():
        return {"steps": _rt(request).engine.steps(run_id)}


@router.get("/workflow-runs/{run_id}/events")
def run_events(run_id: str, request: Request) -> dict[str, Any]:
    rt = _rt(request)
    with _guard():
        rt.engine.execution(run_id)
        return {
            "events": rt.engine.list_events(execution_id=run_id, limit=500),
            "transitions": rt.engine.transitions(run_id),
        }


@router.post("/workflow-runs/{run_id}/steps/{step_id}/resolve")
def resolve_step(run_id: str, step_id: str, body: ResolveIn, request: Request) -> dict[str, Any]:
    actor = _decider(request, body.operator)
    with _guard():
        rt = _rt(request)
        return _kick(
            rt,
            rt.engine.resolve_step(
                run_id,
                step_id,
                body.outcome,
                actor,
                body.output,
                body.note,
            ),
        )


@router.post("/workflow-runs/{run_id}/{action}")
def run_action(
    run_id: str, action: str, request: Request, body: ControlIn | None = None
) -> dict[str, Any]:
    rt = _rt(request)
    actor = f"{(body.actor if body else 'api')}@{_client(request)}"
    with _guard():
        if action == "pause":
            return rt.engine.pause(run_id, actor)
        if action == "resume":
            return _kick(rt, rt.engine.resume(run_id, actor))
        if action == "cancel":
            return _kick(rt, rt.engine.cancel(run_id, actor, body.reason if body else ""))
    raise AppError("unknown_action", "action must be pause, resume or cancel", 404)


# ------------------------------------------------------------- approvals
@router.get("/workflow-approvals")
def list_approvals(
    request: Request,
    status: str | None = Query(default="pending", max_length=16),
    run_id: str | None = None,
) -> dict[str, Any]:
    with _guard():
        return {"approvals": _rt(request).engine.list_approvals(status or None, run_id)}


@router.get("/workflow-approvals/{approval_id}")
def get_approval(approval_id: str, request: Request) -> dict[str, Any]:
    with _guard():
        return _rt(request).engine.approval(approval_id)


@router.post("/workflow-approvals/{approval_id}/{decision}")
def decide(approval_id: str, decision: str, body: DecisionIn, request: Request) -> dict[str, Any]:
    if decision not in ("approve", "reject"):
        raise AppError("unknown_action", "decision must be approve or reject", 404)
    actor = _decider(request, body.approver)
    with _guard():
        rt = _rt(request)
        return _kick(
            rt,
            rt.engine.decide(
                approval_id,
                decision,
                actor,
                body.note,
                body.action_hash,
            ),
        )


# -------------------------------------------------------------- schedules
@router.get("/workflow-schedules")
def list_schedules(request: Request) -> dict[str, Any]:
    with _guard():
        return {"schedules": _rt(request).scheduler.list()}


@router.post("/workflow-schedules", status_code=201)
def create_schedule(body: ScheduleIn, request: Request) -> dict[str, Any]:
    with _guard():
        return _rt(request).scheduler.create(
            name=body.name,
            workflow_id=body.workflow_id,
            version=body.version,
            kind=body.kind,
            cron_expr=body.cron,
            interval_s=body.interval_s,
            run_at=body.run_at,
            timezone_name=body.timezone,
            start_at=body.start_at,
            end_at=body.end_at,
            missed_policy=body.missed_policy,
            inputs=body.inputs,
            enabled=body.enabled,
        )


@router.get("/workflow-schedules/{schedule_id}")
def get_schedule(schedule_id: str, request: Request) -> dict[str, Any]:
    with _guard():
        return _rt(request).scheduler.get(schedule_id)


@router.post("/workflow-schedules/{schedule_id}/{action}")
def schedule_action(schedule_id: str, action: str, request: Request) -> dict[str, Any]:
    if action not in ("enable", "disable"):
        raise AppError("unknown_action", "action must be enable or disable", 404)
    with _guard():
        return _rt(request).scheduler.set_enabled(schedule_id, action == "enable")


# ------------------------------------------------------------------ events
@router.get("/workflow-events")
def list_events(
    request: Request,
    type: str | None = Query(default=None, max_length=96),
    run_id: str | None = None,
    limit: int = Query(default=100, ge=1, le=500),
) -> dict[str, Any]:
    with _guard():
        return {"events": _rt(request).engine.list_events(run_id, type, limit)}


@router.get("/workflow-events/{event_id}")
def get_event(event_id: str, request: Request) -> dict[str, Any]:
    with _guard():
        return _rt(request).engine.event(event_id)


@router.post("/workflow-events", status_code=201)
def publish_signal(body: SignalIn, request: Request) -> dict[str, Any]:
    host = _trusted(request)
    with _guard():
        rt = _rt(request)
        return _kick(
            rt,
            rt.engine.emit_signal(
                body.type, body.payload, f"api:{body.source}@{host}", body.correlation_id
            ),
        )


@router.get("/workflow-subscriptions")
def list_subscriptions(request: Request) -> dict[str, Any]:
    with _guard():
        return {"subscriptions": _rt(request).engine.list_subscriptions()}


@router.post("/workflow-subscriptions", status_code=201)
def create_subscription(body: SubscriptionIn, request: Request) -> dict[str, Any]:
    with _guard():
        return _rt(request).engine.create_subscription(**body.model_dump())


@router.post("/workflow-subscriptions/{subscription_id}/{action}")
def subscription_action(subscription_id: str, action: str, request: Request) -> dict[str, Any]:
    if action not in ("enable", "disable"):
        raise AppError("unknown_action", "action must be enable or disable", 404)
    with _guard():
        return _rt(request).engine.set_subscription_enabled(subscription_id, action == "enable")


@router.get("/workflow-dead-letters")
def dead_letters(request: Request) -> dict[str, Any]:
    with _guard():
        return {"dead_letters": _rt(request).engine.dead_letters()}

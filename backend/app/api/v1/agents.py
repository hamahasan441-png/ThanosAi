from typing import Literal

from fastapi import APIRouter, Request
from pydantic import BaseModel, ConfigDict, Field

from ai.agents.engine import Orchestrator, OrchestratorError
from ai.agents.protocol import Run
from app.core.errors import AppError

router = APIRouter(prefix="/agents")


class RunIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    objective: str = Field(min_length=1, max_length=8000)
    idempotency_key: str | None = Field(default=None, max_length=80)


class StrategyIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    model_strategy: Literal[
        "quality",
        "cost",
        "speed",
        "balanced",
        "reasoning",
        "coding",
        "research",
        "multimodal",
        "user",
        "automatic",
    ]


class DecisionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    decision: Literal["approve", "reject"]
    approver: str = Field(default="local-operator", max_length=80)


def _engine(request: Request) -> Orchestrator:
    return request.app.state.agents


def _guard(exc: OrchestratorError) -> None:
    raise AppError(exc.code, str(exc), status_code=exc.status_code) from exc


def _run_body(run: Run) -> dict[str, object]:
    return {
        "run_id": run.run_id,
        "correlation_id": run.correlation_id,
        "objective": run.objective,
        "mode": run.mode,
        "strategy_reason": run.strategy_reason,
        "status": run.status,
        "consensus": run.consensus,
        "final": run.final,
        "created_at": run.created_at,
        "replanned": run.replanned,
        "tasks": [
            {
                "task_id": task.task_id,
                "agent_id": task.agent_id,
                "status": task.status,
                "kind": task.kind,
                "depends_on": list(task.depends_on),
                "error": task.error,
                "output": task.output,
                "model": task.model,
                "provider": task.provider,
                "strategy": task.strategy,
                "attempts": task.attempts,
                "approval_id": task.approval_id,
                "risk": task.risk,
            }
            for task in run.tasks
        ],
        "messages": run.messages,
        "artifacts": [
            {"item_id": item.item_id, "trust": item.trust, "text": item.text}
            for item in run.workspace
        ],
    }


@router.get("")
def list_agents(request: Request) -> dict[str, object]:
    engine = _engine(request)
    return {
        "agents": engine.list_agents(),
        "count": len(engine.list_agents()),
        "langgraph": "not_installed",
        "instantiated": 0,
    }


@router.get("/health")
def agents_health(request: Request) -> dict[str, object]:
    engine = _engine(request)
    return {
        "orchestrator": "ok",
        "workers": "in_process",
        "queue": "not_configured",
        "state": "file" if engine.store.path else "memory",
        "tool_gateway": "ok",
        "approval": "ok",
        "langgraph": "not_installed",
        "live_trading": False,
        "mt5": "reserved_denied",
    }


@router.get("/metrics")
def agents_metrics(request: Request) -> dict[str, object]:
    return _engine(request).metrics()


@router.get("/approvals")
def list_approvals(request: Request) -> dict[str, object]:
    rows = []
    for approval in _engine(request).store.approvals.values():
        rows.append(
            {
                "approval_id": approval.approval_id,
                "run_id": approval.run_id,
                "task_id": approval.task_id,
                "agent_id": approval.agent_id,
                "tool_id": approval.tool_id,
                "params": approval.params,
                "reason": approval.reason,
                "status": approval.status,
                "expires_at": approval.expires_at,
                "approver": approval.approver,
                "approver_authenticated": approval.approver_authenticated,
            }
        )
    return {"approvals": rows}


@router.post("/approvals/{approval_id}")
def decide_approval(approval_id: str, body: DecisionIn, request: Request) -> dict[str, object]:
    try:
        who = getattr(request.state, "principal", None)
        authed = who is not None and who.kind == "user"
        approval = _engine(request).decide(
            approval_id,
            body.decision,
            who.id if authed else body.approver,
            authenticated=authed,
        )
    except OrchestratorError as exc:
        _guard(exc)
        raise
    return {
        "approval_id": approval.approval_id,
        "status": approval.status,
        "approver_authenticated": approval.approver_authenticated,
        "tool_id": approval.tool_id,
        "params": approval.params,
    }


@router.get("/runs")
def list_runs(request: Request) -> dict[str, object]:
    runs = [_run_body(run) for run in _engine(request).store.runs.values()]
    return {"runs": runs}


@router.post("/runs")
async def start_run(body: RunIn, request: Request) -> dict[str, object]:
    try:
        run = await _engine(request).start(body.objective, idempotency_key=body.idempotency_key)
    except OrchestratorError as exc:
        _guard(exc)
        raise
    return _run_body(run)


@router.get("/runs/{run_id}")
def get_run(run_id: str, request: Request) -> dict[str, object]:
    run = _engine(request).store.runs.get(run_id)
    if run is None:
        raise AppError("unknown_run", "run was not found", status_code=404)
    return _run_body(run)


@router.post("/runs/{run_id}/cancel")
def cancel_run(run_id: str, request: Request) -> dict[str, object]:
    try:
        run = _engine(request).cancel(run_id)
    except OrchestratorError as exc:
        _guard(exc)
        raise
    return _run_body(run)


@router.post("/runs/{run_id}/retry")
async def retry_run(run_id: str, request: Request) -> dict[str, object]:
    try:
        run = await _engine(request).retry(run_id)
    except OrchestratorError as exc:
        _guard(exc)
        raise
    return _run_body(run)


@router.get("/{agent_id}")
def get_agent(agent_id: str, request: Request) -> dict[str, object]:
    for agent in _engine(request).list_agents():
        if agent["id"] == agent_id:
            return {"agent": agent, "instructions_exposed": False}
    raise AppError("unknown_agent", "agent is not defined", status_code=404)


@router.put("/{agent_id}")
def update_agent(agent_id: str, body: StrategyIn, request: Request) -> dict[str, object]:
    try:
        updated = _engine(request).set_strategy(agent_id, body.model_strategy)
    except OrchestratorError as exc:
        _guard(exc)
        raise
    return updated

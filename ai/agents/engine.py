"""In-process orchestrator. LangGraph is not imported. Model text is never invented here."""

from __future__ import annotations

import asyncio
import time
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Protocol

from ai.agents.catalog import AGENTS, by_id
from ai.agents.planner import build_plan
from ai.agents.protocol import (
    Approval,
    ProtocolError,
    Run,
    Task,
    WorkspaceItem,
    make_message,
    utc_now,
)
from ai.agents.store import RunStore
from ai.agents.tools import ToolError, invoke
from ai.core.governance import GovernanceDenied, Governor
from ai.core.prompts import wrap_untrusted

ALLOWED_STRATEGIES = frozenset(
    {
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
    }
)
_RUN_CAP = 30
_APPROVAL_TTL = timedelta(minutes=15)


class AgentModelError(Exception):
    def __init__(self, code: str, message: str, *, retryable: bool) -> None:
        super().__init__(message)
        self.code = code
        self.retryable = retryable


class OrchestratorError(Exception):
    def __init__(self, code: str, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.code = code
        self.status_code = status_code


class ModelCaller(Protocol):
    async def complete(
        self,
        *,
        agent_id: str,
        strategy: str,
        messages: list[dict[str, str]],
    ) -> dict[str, object]:
        """Return provider, model, content, and strategy from a real completion."""


@dataclass(frozen=True)
class Limits:
    max_tasks: int = 8
    max_depth: int = 3
    max_planning_iterations: int = 1
    max_parallel: int = 3
    max_duration_seconds: float = 120
    max_retries: int = 1


class Orchestrator:
    def __init__(
        self,
        store: RunStore,
        caller: ModelCaller,
        limits: Limits | None = None,
        governor: Governor | None = None,
    ) -> None:
        self.store = store
        # Phase 14: checked immediately before each model call and tool call.
        self.governor = governor
        self.caller = caller
        self.limits = limits or Limits()
        self._strategies: dict[str, str] = {}
        self._catalog = by_id()

    def list_agents(self) -> list[dict[str, object]]:
        rows = []
        for agent in AGENTS:
            rows.append(
                {
                    "id": agent.agent_id,
                    "name": agent.name,
                    "description": agent.description,
                    "role": agent.role,
                    "capabilities": list(agent.capabilities),
                    "allowed_tools": list(agent.allowed_tools),
                    "model_strategy": self._strategies.get(
                        agent.agent_id, agent.model_strategy
                    ),
                    "memory_policy": agent.memory_policy,
                    "health": "defined",
                    "instantiated": False,
                }
            )
        return rows

    def set_strategy(self, agent_id: str, strategy: str) -> dict[str, object]:
        if agent_id not in self._catalog:
            raise OrchestratorError("unknown_agent", "agent is not defined", 404)
        if strategy not in ALLOWED_STRATEGIES:
            raise OrchestratorError("bad_strategy", "model strategy is not allowed")
        self._strategies[agent_id] = strategy
        return {"id": agent_id, "model_strategy": strategy, "permissions_changed": False}

    async def start(self, objective: str, *, idempotency_key: str | None = None) -> Run:
        with self.store._lock:
            if idempotency_key:
                existing = self.store.idempotency.get(idempotency_key)
                if existing is not None:
                    return self.store.runs[existing]
            if len(self.store.runs) >= _RUN_CAP and not self._evict_finished():
                raise OrchestratorError("run_limit", "run store is full of active runs", 429)
        try:
            mode, reason, tasks = build_plan(objective, max_tasks=self.limits.max_tasks)
        except ProtocolError as exc:
            raise OrchestratorError(exc.code, str(exc)) from exc
        self._check_depth(tasks)
        run = Run(
            run_id=uuid.uuid4().hex[:16],
            correlation_id=uuid.uuid4().hex[:16],
            objective=objective.strip(),
            mode=mode,
            strategy_reason=reason,
            status="running",
            tasks=tasks,
            idempotency_key=idempotency_key,
            created_at=utc_now(),
            consensus="not_claimed",
        )
        run.workspace.append(WorkspaceItem(f"ws-{run.run_id}-user", "user", run.objective))
        for task in tasks:
            if task.status == "blocked" and task.blocked_reason:
                run.messages.append(
                    make_message(
                        message_id=uuid.uuid4().hex[:12],
                        sender="supervisor",
                        receiver=task.agent_id,
                        task_id=task.task_id,
                        message_type="failure",
                        correlation_id=run.correlation_id,
                        payload=task.blocked_reason,
                    )
                )
        with self.store._lock:
            self.store.runs[run.run_id] = run
            if idempotency_key:
                self.store.idempotency[idempotency_key] = run.run_id
            self.store.save()
        await self._drive(run)
        with self.store._lock:
            self.store.save()
        return run

    async def retry(self, run_id: str) -> Run:
        run = self._require(run_id)
        eligible = [
            task
            for task in run.tasks
            if task.status == "failed"
            and task.retryable
            and task.attempts <= self.limits.max_retries
        ]
        if not eligible:
            raise OrchestratorError("nothing_to_retry", "no retryable task", 409)
        if run.replanned:
            raise OrchestratorError("plan_limit", "replanning already used", 409)
        retry_ids = {task.task_id for task in eligible}
        for task in eligible:
            task.status = "pending"
            task.error = None
            task.retryable = False
        for task in run.tasks:
            if task.status == "blocked" and task.error == "dependency_failed":
                if any(dep in retry_ids for dep in task.depends_on):
                    task.status = "pending"
                    task.error = None
        run.replanned = True
        run.status = "running"
        await self._drive(run)
        with self.store._lock:
            self.store.save()
        return run

    def cancel(self, run_id: str) -> Run:
        run = self._require(run_id)
        if run.status not in {"waiting_approval", "running"}:
            raise OrchestratorError("not_cancellable", "run is already finished", 409)
        for task in run.tasks:
            if task.status in {"pending", "waiting_approval"}:
                task.status = "cancelled"
                task.error = "cancelled"
                run.messages.append(
                    make_message(
                        message_id=uuid.uuid4().hex[:12],
                        sender="supervisor",
                        receiver=task.agent_id,
                        task_id=task.task_id,
                        message_type="cancellation",
                        correlation_id=run.correlation_id,
                        payload="cancelled",
                    )
                )
        for approval in self.store.approvals.values():
            if approval.run_id == run.run_id and approval.status == "pending":
                approval.status = "cancelled"
        run.status = "cancelled"
        run.final = None
        with self.store._lock:
            self.store.save()
        return run

    def decide(
        self, approval_id: str, decision: str, approver: str, *, authenticated: bool = False
    ) -> Approval:
        approval = self.store.approvals.get(approval_id)
        if approval is None:
            raise OrchestratorError("unknown_approval", "approval was not found", 404)
        if approval.status != "pending":
            raise OrchestratorError("approval_not_pending", "approval is not pending", 409)
        if _expired(approval.expires_at):
            approval.status = "expired"
            self._fail_task(approval, "approval_expired")
            with self.store._lock:
                self.store.save()
            raise OrchestratorError("approval_expired", "approval expired", 409)
        if decision not in {"approve", "reject"}:
            raise OrchestratorError("bad_decision", "decision must be approve or reject")
        approval.approver = approver.strip() or "local-operator"
        approval.approver_authenticated = authenticated
        run = self._require(approval.run_id)
        task = _find_task(run, approval.task_id)
        if decision == "reject":
            approval.status = "rejected"
            task.status = "failed"
            task.error = "approval_rejected"
            task.retryable = False
            run.status = "failed"
            run.final = None
        else:
            approval.status = "approved"
            try:
                if self.governor is not None:
                    self.governor.check(
                        approval.agent_id,
                        f"tool:{approval.tool_id}",
                        {"run_id": run.run_id, "resource": approval.approval_id},
                    )
                result = invoke(approval.tool_id, approved=True)
            except ToolError as exc:
                result = {"ok": False, "error": exc.code}
            except GovernanceDenied as exc:
                result = {"ok": False, "error": f"governance_denied:{exc.code}"}
            task.status = "failed"
            task.error = str(result.get("error") or "tool_not_implemented")
            task.retryable = False
            run.status = "failed"
            run.final = None
            run.workspace.append(
                WorkspaceItem(
                    f"ws-{approval.approval_id}",
                    "tool",
                    f"{approval.tool_id}:{task.error}",
                )
            )
        with self.store._lock:
            self.store.save()
        return approval

    def metrics(self) -> dict[str, object]:
        tasks = [task for run in self.store.runs.values() for task in run.tasks]
        return {
            "runs": len(self.store.runs),
            "active": sum(
                1
                for run in self.store.runs.values()
                if run.status in {"running", "waiting_approval"}
            ),
            "completed": sum(1 for run in self.store.runs.values() if run.status == "completed"),
            "failed": sum(1 for run in self.store.runs.values() if run.status == "failed"),
            "blocked": sum(1 for run in self.store.runs.values() if run.status == "blocked"),
            "tasks": len(tasks),
            "retries": sum(1 for task in tasks if task.attempts > 1),
            "langgraph": "not_installed",
            "queue": "not_configured",
        }

    def _evict_finished(self) -> bool:
        """Drop the oldest finished run. Active runs and their approvals stay."""
        finished = [
            run
            for run in self.store.runs.values()
            if run.status not in {"running", "waiting_approval"}
        ]
        if not finished:
            return False
        oldest = min(finished, key=lambda run: run.created_at)
        del self.store.runs[oldest.run_id]
        for key in [k for k, v in self.store.idempotency.items() if v == oldest.run_id]:
            del self.store.idempotency[key]
        for approval_id in [
            k for k, v in self.store.approvals.items() if v.run_id == oldest.run_id
        ]:
            del self.store.approvals[approval_id]
        return True

    def _require(self, run_id: str) -> Run:
        run = self.store.runs.get(run_id)
        if run is None:
            raise OrchestratorError("unknown_run", "run was not found", 404)
        return run

    def _check_depth(self, tasks: list[Task]) -> None:
        depths: dict[str, int] = {}

        def depth(task: Task) -> int:
            if task.task_id in depths:
                return depths[task.task_id]
            if not task.depends_on:
                depths[task.task_id] = 1
                return 1
            parent = max(depth(_find_in(tasks, item)) for item in task.depends_on)
            depths[task.task_id] = parent + 1
            return depths[task.task_id]

        for task in tasks:
            if depth(task) > self.limits.max_depth:
                raise OrchestratorError("depth_limit", "plan is deeper than the limit")

    async def _drive(self, run: Run) -> None:
        started = time.monotonic()
        while True:
            if time.monotonic() - started >= self.limits.max_duration_seconds:
                for task in run.tasks:
                    if task.status == "pending":
                        task.status = "cancelled"
                        task.error = "duration_exceeded"
                break
            ready = _ready(run.tasks)[: self.limits.max_parallel]
            if not ready:
                break
            await asyncio.gather(*(self._execute(run, task) for task in ready))
        _close(run)

    async def _execute(self, run: Run, task: Task) -> None:
        task.status = "running"
        task.attempts += 1
        run.messages.append(
            make_message(
                message_id=uuid.uuid4().hex[:12],
                sender="supervisor",
                receiver=task.agent_id,
                task_id=task.task_id,
                message_type="task_assignment",
                correlation_id=run.correlation_id,
                payload=task.description,
            )
        )
        if task.kind == "approval":
            self._open_approval(run, task)
            return
        if task.kind != "model":
            task.status = "blocked"
            task.error = task.blocked_reason or "not_executable"
            return
        agent = self._catalog[task.agent_id]
        if self.governor is not None:
            try:
                self.governor.check(
                    task.agent_id,
                    "model.call",
                    {"run_id": run.run_id, "correlation_id": run.correlation_id},
                )
            except GovernanceDenied as exc:
                task.status = "failed"
                task.error = f"governance_denied:{exc.code}"
                task.retryable = False
                return
        messages = _model_messages(run, task, agent.instructions)
        strategy = self._strategies.get(task.agent_id, agent.model_strategy)
        try:
            result = await asyncio.wait_for(
                self.caller.complete(agent_id=task.agent_id, strategy=strategy, messages=messages),
                timeout=task.timeout_seconds,
            )
        except AgentModelError as exc:
            task.status = "failed"
            task.error = exc.code
            task.retryable = exc.retryable
            run.messages.append(
                make_message(
                    message_id=uuid.uuid4().hex[:12],
                    sender=task.agent_id,
                    receiver="supervisor",
                    task_id=task.task_id,
                    message_type="failure",
                    correlation_id=run.correlation_id,
                    payload=exc.code,
                )
            )
            return
        except (TimeoutError, asyncio.TimeoutError):
            # Python 3.10 raises asyncio.TimeoutError, which is not the builtin.
            task.status = "failed"
            task.error = "timeout"
            task.retryable = True
            return
        content = str(result.get("content") or "").strip()
        if not content:
            task.status = "failed"
            task.error = "empty_model_output"
            task.retryable = False
            return
        task.output = content
        task.model = _text(result.get("model"))
        task.provider = _text(result.get("provider"))
        task.strategy = _text(result.get("strategy")) or strategy
        task.status = "completed"
        run.workspace.append(WorkspaceItem(f"ws-{run.run_id}-{task.task_id}", "agent", content))
        run.messages.append(
            make_message(
                message_id=uuid.uuid4().hex[:12],
                sender=task.agent_id,
                receiver="supervisor",
                task_id=task.task_id,
                message_type="result",
                correlation_id=run.correlation_id,
                payload="result recorded",
            )
        )

    def _open_approval(self, run: Run, task: Task) -> None:
        approval = Approval(
            approval_id=uuid.uuid4().hex[:16],
            run_id=run.run_id,
            task_id=task.task_id,
            agent_id=task.agent_id,
            tool_id="files.delete",
            params={"action": "files.delete", "target": "unspecified", "implemented": False},
            reason="Delete is not implemented. Approval cannot remove a file in this phase.",
            status="pending",
            expires_at=(datetime.now(timezone.utc) + _APPROVAL_TTL)
            .replace(microsecond=0)
            .isoformat(),
        )
        self.store.approvals[approval.approval_id] = approval
        task.approval_id = approval.approval_id
        task.status = "waiting_approval"
        run.messages.append(
            make_message(
                message_id=uuid.uuid4().hex[:12],
                sender=task.agent_id,
                receiver="supervisor",
                task_id=task.task_id,
                message_type="approval_request",
                correlation_id=run.correlation_id,
                payload=approval.approval_id,
            )
        )

    def _fail_task(self, approval: Approval, code: str) -> None:
        run = self._require(approval.run_id)
        task = _find_task(run, approval.task_id)
        task.status = "failed"
        task.error = code
        run.status = "failed"
        run.final = None


def _ready(tasks: list[Task]) -> list[Task]:
    by_task = {task.task_id: task for task in tasks}
    ready: list[Task] = []
    for task in tasks:
        if task.status != "pending":
            continue
        failed_dep = False
        waiting = False
        for dep_id in task.depends_on:
            dep = by_task[dep_id]
            if dep.status == "completed":
                continue
            if dep.status in {"failed", "blocked", "cancelled"}:
                failed_dep = True
            else:
                waiting = True
        if failed_dep:
            task.status = "blocked"
            task.error = "dependency_failed"
            continue
        if not waiting:
            ready.append(task)
    return ready


def _close(run: Run) -> None:
    statuses = {task.status for task in run.tasks}
    disagree = _disagreement(run)
    run.consensus = "unresolved" if disagree else "not_claimed"
    if run.consensus == "agreed":
        run.consensus = "not_claimed"
    if "waiting_approval" in statuses:
        run.status = "waiting_approval"
        run.final = None
        return
    if "failed" in statuses:
        run.status = "failed"
        run.final = None
        return
    if statuses == {"completed"}:
        run.status = "completed"
        parts = [task.output for task in run.tasks if task.output]
        run.final = "\n\n".join(parts) if parts else None
        return
    if statuses <= {"blocked", "cancelled"}:
        run.status = "blocked" if "blocked" in statuses else "cancelled"
        run.final = None
        return
    run.status = "incomplete"
    run.final = None


def _disagreement(run: Run) -> bool:
    outputs = [task.output.strip().lower() for task in run.tasks if task.output]
    return len(outputs) >= 2 and len(set(outputs)) > 1


def _model_messages(run: Run, task: Task, instructions: str) -> list[dict[str, str]]:
    user_parts = [run.objective]
    by_task = {item.task_id: item for item in run.tasks}
    for dep_id in task.depends_on:
        output = by_task[dep_id].output
        if output:
            user_parts.append(wrap_untrusted(output))
    return [
        {"role": "system", "content": instructions},
        {"role": "user", "content": "\n".join(user_parts)},
    ]


def _find_task(run: Run, task_id: str) -> Task:
    return _find_in(run.tasks, task_id)


def _find_in(tasks: list[Task], task_id: str) -> Task:
    for task in tasks:
        if task.task_id == task_id:
            return task
    raise OrchestratorError("unknown_task", "task was not found", 404)


def _expired(expires_at: str) -> bool:
    expiry = datetime.fromisoformat(expires_at)
    if expiry.tzinfo is None:
        expiry = expiry.replace(tzinfo=timezone.utc)
    return datetime.now(timezone.utc) >= expiry


def _text(value: object) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None

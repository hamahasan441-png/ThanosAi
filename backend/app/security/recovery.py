"""Recovery Registry: the only self-healing actions THANOS may take.

Each action is allowlisted here with a policy (the permission to run it by
hand), whether it is idempotent, a timeout, a maximum number of runs per hour,
and its safe failure state. Every run is recorded (``sec_recovery_runs``),
audited and visible on the dashboard. A failed run opens an incident.

No action changes security, permissions or authentication, disables audit,
modifies code, installs software, runs a shell, changes trading rules or
deletes evidence. ``FORBIDDEN_EFFECTS`` lists them and a test checks that no
action declares one. Retention purges remove only replay-protection and
idempotency records past their window: not audit, events or evidence.
"""

from __future__ import annotations

import json
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from sqlalchemy import delete, select

from app.security.store import SecIdempotency, SecNonce, SecRecoveryRun, SecurityStore, canonical

FORBIDDEN_EFFECTS = (
    "security_config",
    "permissions",
    "authentication",
    "audit_disable",
    "code_change",
    "software_install",
    "shell",
    "trading_rules",
    "evidence_delete",
)


@dataclass(frozen=True)
class RecoveryAction:
    id: str
    description: str
    permission: str
    idempotent: bool
    timeout_s: float
    max_per_hour: int
    safe_failure: str
    effects: tuple[str, ...]
    run: Callable[[], dict[str, Any]]
    auto_every_s: float | None = None  # run by the worker on this period

    def view(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "description": self.description,
            "permission": self.permission,
            "idempotent": self.idempotent,
            "timeout_s": self.timeout_s,
            "max_per_hour": self.max_per_hour,
            "safe_failure": self.safe_failure,
            "effects": list(self.effects),
            "automatic_every_s": self.auto_every_s,
        }


class RecoveryRefused(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


class RecoveryRegistry:
    def __init__(
        self,
        store: SecurityStore,
        *,
        audit: Callable[..., Any] | None = None,
        monitor: Any = None,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.store = store
        self.audit = audit
        self.monitor = monitor
        self.clock = clock
        self.actions: dict[str, RecoveryAction] = {}
        self._last_auto: dict[str, float] = {}
        self._running: set[str] = set()
        self._lock = threading.Lock()

    def register(self, action: RecoveryAction) -> None:
        bad = set(action.effects) & set(FORBIDDEN_EFFECTS)
        if bad:
            raise ValueError(f"{action.id} declares forbidden effects: {sorted(bad)}")
        if not action.idempotent:
            # Self-healing never repeats a non-idempotent operation blindly.
            raise ValueError(f"{action.id} must be idempotent to be a recovery action")
        self.actions[action.id] = action

    def list(self) -> list[dict[str, Any]]:
        return [a.view() for a in self.actions.values()]

    def runs(self, limit: int = 100, action: str | None = None) -> list[dict[str, Any]]:
        with self.store.tx() as s:
            q = select(SecRecoveryRun)
            if action:
                q = q.where(SecRecoveryRun.action == action)
            return [
                {
                    "id": r.id,
                    "action": r.action,
                    "status": r.status,
                    "attempt": r.attempt,
                    "actor": r.actor,
                    "started_at": r.started_at,
                    "finished_at": r.finished_at,
                    "detail": json.loads(r.detail),
                }
                for r in s.scalars(
                    q.order_by(SecRecoveryRun.started_at.desc()).limit(min(limit, 500))
                )
            ]

    def run(self, action_id: str, actor: str) -> dict[str, Any]:
        a = self.actions.get(action_id)
        if a is None:
            raise RecoveryRefused(
                "unknown_action", f"{action_id} is not an allowlisted recovery action"
            )
        now = self.clock()
        recent = self.store.count(
            SecRecoveryRun,
            SecRecoveryRun.action == action_id,
            SecRecoveryRun.started_at >= now - 3600,
        )
        if recent >= a.max_per_hour:
            raise RecoveryRefused(
                "rate_bounded", f"{action_id} already ran {recent} times this hour"
            )
        with self._lock:
            if action_id in self._running:
                raise RecoveryRefused("already_running", f"{action_id} is running")
            self._running.add(action_id)
        try:
            return self._run(a, actor, recent + 1, now)
        finally:
            with self._lock:
                self._running.discard(action_id)

    def _run(self, a: RecoveryAction, actor: str, attempt: int, now: float) -> dict[str, Any]:
        with self.store.tx() as s:
            row = SecRecoveryRun(
                action=a.id, status="running", attempt=attempt, actor=actor[:120], started_at=now
            )
            s.add(row)
            s.flush()
            run_id = row.id
        box: dict[str, Any] = {}

        def target() -> None:
            try:
                box["result"] = a.run()
            except Exception as exc:  # recorded below; never re-raised into the worker loop
                box["error"] = f"{type(exc).__name__}: {str(exc)[:300]}"

        t = threading.Thread(target=target, name=f"recovery-{a.id}", daemon=True)
        t.start()
        t.join(a.timeout_s)
        if t.is_alive():
            # The thread cannot be killed. The outcome is unknown until it ends;
            # the action is idempotent, so a later run reconciles it.
            status, detail = "outcome_uncertain", {"error": f"timed out after {a.timeout_s}s"}
        elif "error" in box:
            status, detail = "failed", {"error": box["error"], "safe_state": a.safe_failure}
        else:
            status, detail = "succeeded", {"result": box.get("result", {})}
        with self.store.tx() as s:
            r = s.get(SecRecoveryRun, run_id)
            assert r is not None
            r.status, r.finished_at, r.detail = status, self.clock(), canonical(detail)[:20000]
        if self.audit is not None:
            self.audit(
                actor=actor,
                actor_type="worker" if actor.startswith("worker") else "user",
                action=f"recovery.{a.id}",
                resource=run_id,
                decision="allow" if status == "succeeded" else "error",
                reason=status,
                detail=detail,
            )
        if status != "succeeded" and self.monitor is not None:
            self.monitor.record("recovery_failed", subject=a.id, actor=actor, detail=detail)
        return {"id": run_id, "action": a.id, "status": status, "attempt": attempt, **detail}

    def run_due(self, actor: str) -> list[dict[str, Any]]:
        """Automatic actions whose period elapsed (called by the worker loop)."""
        now = self.clock()
        out = []
        for a in self.actions.values():
            if a.auto_every_s is None or now - self._last_auto.get(a.id, 0.0) < a.auto_every_s:
                continue
            self._last_auto[a.id] = now
            try:
                out.append(self.run(a.id, actor))
            except RecoveryRefused as exc:
                out.append({"action": a.id, "status": "skipped", "reason": exc.code})
        return out


# ------------------------------------------------------------------ actions
def purge_replay_records(
    store: SecurityStore, clock: Callable[[], float] = time.time
) -> dict[str, Any]:
    """Idempotency records older than 24 h and nonces older than one hour.
    Neither is evidence: they only exist to refuse replays inside a window."""
    now = clock()
    with store.tx() as s:
        a = s.execute(
            delete(SecIdempotency).where(SecIdempotency.created_at < now - 86400)
        ).rowcount
        b = s.execute(delete(SecNonce).where(SecNonce.at < now - 3600)).rowcount
    return {"idempotency_purged": a or 0, "nonces_purged": b or 0}


def stuck_report(engine: Any, factor: float = 3.0) -> dict[str, Any]:
    """Read-only: running steps whose lease keeps being extended far beyond
    the step timeout, and executions past their deadline."""
    from ai.workflows.storage import ExecutionRow, StepRow

    now = engine.clock()
    with engine.store.tx() as s:
        running = s.scalars(select(StepRow).where(StepRow.status == "running")).all()
        long_running = [
            {
                "execution_id": r.execution_id,
                "step_id": r.step_id,
                "running_s": round(now - r.updated_at, 1),
            }
            for r in running
            if now - r.updated_at > factor * 120
        ]
        overdue = s.scalars(
            select(ExecutionRow.id).where(
                ExecutionRow.status.in_(("running", "waiting", "retrying")),
                ExecutionRow.deadline_at < now,
            )
        ).all()
    return {
        "long_running_steps": long_running[:100],
        "executions_past_deadline": list(overdue)[:100],
    }

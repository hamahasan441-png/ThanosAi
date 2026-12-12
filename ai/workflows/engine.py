"""Workflow execution engine.

All state lives in the database. Every change is a compare-and-swap on the
row's ``row_version``; a writer that loses gets ``StaleDataError`` and
retries from a fresh read, so two workers can never both claim a step and
two advancers can never both act on the same snapshot. Messages (advance,
step, event) are written to the outbox in the same transaction as the state
change that needs them, and every handler is idempotent, so a message may be
delivered more than once.
"""

from __future__ import annotations

import hashlib
import logging
import random
import threading
import time
import uuid
from dataclasses import dataclass
from typing import Any

from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from sqlalchemy.orm.exc import StaleDataError

from ai.core.governance import GovernanceDenied, Governor
from ai.workflows import events as bus
from ai.workflows.context import (
    MAX_INPUT_BYTES,
    MAX_OUTPUT_BYTES,
    ExecutionContext,
    PayloadError,
    check_payload,
    evaluate,
    redact,
    sensitive_keys,
)
from ai.workflows.contracts import (
    ApprovalSpec,
    RetryPolicy,
    StepDef,
    WorkflowSpec,
    canonical,
    check_fields,
    content_hash,
)
from ai.workflows.registry import Completed, Pending, TaskRegistry, TaskSpec
from ai.workflows.retries import Failure, backoff, should_retry
from ai.workflows.state_machine import (
    STEP_TERMINAL,
    WORKFLOW_TERMINAL,
    check_step,
    check_workflow,
)
from ai.workflows.storage import (
    ApprovalRow,
    AttemptRow,
    DeadLetterRow,
    DefinitionRow,
    DeliveryRow,
    EventRow,
    ExecutionRow,
    HeartbeatRow,
    IdempotencyRow,
    OutboxRow,
    StepRow,
    Store,
    SubscriptionRow,
    TransitionRow,
    VersionRow,
    WorkerRow,
    dumps,
    loads,
)
from ai.workflows.validation import (
    MAX_CALL_DEPTH,
    SIGNAL_EVENT,
    ancestors,
    topo_order,
    validate,
)

log = logging.getLogger("thanos.workflows")

LEASE_S = 60.0
STALE_QUEUED_S = 60.0
STALE_EXECUTION_S = 120.0
DEFAULT_DEADLINE_S = 86_400
IDEMPOTENCY_TTL_S = 7 * 86_400
HEARTBEAT_S = 10.0
MAX_REF_BYTES = 16 * 1024
_FAILED = frozenset({"failed", "timed_out", "cancelled"})
_ACTIVE_EX = ("queued", "running", "waiting", "waiting_approval", "retrying")


class EngineError(Exception):
    def __init__(
        self,
        code: str,
        message: str,
        status_code: int = 400,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code
        self.details = details or {}


@dataclass
class Claim:
    row_id: str
    execution_id: str
    step_id: str
    attempt: int
    polls: int
    poll: bool
    task: TaskSpec
    inputs: dict[str, Any]
    ctx: ExecutionContext
    policy: RetryPolicy
    call_timeout_s: float
    attempt_id: int
    worker_id: str


def _hash(data: Any) -> str:
    return hashlib.sha256(canonical(data).encode()).hexdigest()


class WorkflowEngine:
    def __init__(
        self,
        store: Store,
        registry: TaskRegistry,
        *,
        clock: Any = time.time,
        rng: random.Random | None = None,
        lease_s: float = LEASE_S,
        governor: Governor | None = None,
    ) -> None:
        self.store = store
        self.registry = registry
        # Phase 14: every claim (first run, retry, resume, reassignment to
        # another worker) asks the governor first; a denial fails the step.
        self.governor = governor
        self.clock = clock
        self.rng = rng or random.Random()
        self.lease_s = lease_s
        self._specs: dict[tuple[str, int], WorkflowSpec] = {}
        self._anc: dict[tuple[str, int], dict[str, set[str]]] = {}
        self._cache_lock = threading.Lock()

    # ------------------------------------------------------------ helpers
    def _retry(self, fn: Any, attempts: int = 8) -> Any:
        for i in range(attempts):
            try:
                return fn()
            except StaleDataError:
                time.sleep(0.005 * (i + 1) + self.rng.random() * 0.01)
        raise EngineError("conflict", "the record kept changing; try again", 409)

    def _load_spec(self, s: Session, wid: str, version: int | None = None) -> WorkflowSpec | None:
        if version is None:
            d = s.get(DefinitionRow, wid)
            if d is None:
                return None
            version = d.latest_version
        key = (wid, version)
        with self._cache_lock:
            cached = self._specs.get(key)
        if cached is not None:
            return cached
        row = s.get(VersionRow, f"{wid}@{version}")
        if row is None:
            return None
        spec = WorkflowSpec.model_validate_json(row.spec)
        if content_hash(spec) != row.content_hash:
            raise EngineError("integrity", f"stored {wid}@{version} does not match its hash", 500)
        with self._cache_lock:
            self._specs[key] = spec
            self._anc[key] = ancestors(spec.steps)
        return spec

    def _ancestors(self, ex: ExecutionRow) -> dict[str, set[str]]:
        with self._cache_lock:
            return self._anc[(ex.workflow_id, ex.version)]

    def _resolver(self, s: Session) -> Any:
        return lambda wid, version: self._load_spec(s, wid, version)

    def _wf(self, s: Session, ex: ExecutionRow, new: str, reason: str, worker: str) -> None:
        check_workflow(ex.status, new)
        s.add(
            TransitionRow(
                execution_id=ex.id,
                step_id=None,
                kind="workflow",
                old=ex.status,
                new=new,
                at=self.clock(),
                reason=redact(reason, 400),
                worker_id=worker[:80],
                correlation_id=ex.correlation_id,
                attempt=0,
            )
        )
        ex.status = new
        ex.updated_at = self.clock()

    def _st(
        self, s: Session, ex: ExecutionRow, row: StepRow, new: str, reason: str, worker: str
    ) -> None:
        check_step(row.status, new)
        s.add(
            TransitionRow(
                execution_id=ex.id,
                step_id=row.step_id,
                kind="step",
                old=row.status,
                new=new,
                at=self.clock(),
                reason=redact(reason, 400),
                worker_id=worker[:80],
                correlation_id=ex.correlation_id,
                attempt=row.attempt,
            )
        )
        row.status = new
        row.updated_at = self.clock()
        if new in STEP_TERMINAL:
            row.finished_at = self.clock()
            row.lease_owner = None
            row.lease_expires_at = None

    def _outbox(self, s: Session, kind: str, ref: str) -> None:
        s.add(OutboxRow(kind=kind, ref=ref, created_at=self.clock(), attempts=0))

    def _ctx(
        self,
        ex: ExecutionRow,
        sd: StepDef | None,
        row: StepRow | None,
        rows: dict[str, StepRow],
    ) -> ExecutionContext:
        visible = self._ancestors(ex)[sd.id] if sd is not None else set(rows)
        return ExecutionContext(
            workflow_id=ex.workflow_id,
            version=ex.version,
            execution_id=ex.id,
            correlation_id=ex.correlation_id,
            inputs=loads(ex.inputs) or {},
            steps={
                k: {"status": rows[k].status, "output": loads(rows[k].output)}
                for k in visible
                if k in rows
            },
            step_id=sd.id if sd else "",
            attempt=row.attempt if row else 0,
            deadline_at=ex.deadline_at,
            approval_id=row.approval_id if row else None,
            external_ref=loads(row.external_ref) if row else None,
            idempotency_key=f"{row.id}:{row.attempt}" if row else ex.id,
        )

    def _fail_step(
        self,
        s: Session,
        ex: ExecutionRow,
        row: StepRow,
        category: str,
        message: str,
        worker: str,
        *,
        uncertain: bool = False,
        status: str = "failed",
    ) -> None:
        row.error = dumps({"category": category, "message": redact(message)})
        row.outcome_uncertain = uncertain
        self._st(s, ex, row, status, f"{category}: {message}", worker)

    # --------------------------------------------------------- definitions
    def validate_definition(self, raw: Any) -> dict[str, Any]:
        with self.store.tx() as s:
            spec, report = validate(raw, self.registry, self._resolver(s))
        out = report.as_dict()
        if spec is not None:
            out["content_hash"] = content_hash(spec)
        return out

    def _add_version(
        self, s: Session, spec: WorkflowSpec, version: int, actor: str, now: float
    ) -> None:
        s.add(
            VersionRow(
                id=f"{spec.id}@{version}",
                workflow_id=spec.id,
                version=version,
                content_hash=content_hash(spec),
                spec=dumps(spec.model_dump(mode="json")),
                created_by=actor[:120],
                created_at=now,
            )
        )

    def _checked(self, s: Session, raw: Any) -> WorkflowSpec:
        spec, report = validate(raw, self.registry, self._resolver(s))
        if spec is None:
            raise EngineError(
                "invalid_definition",
                "the workflow definition failed validation",
                422,
                report.as_dict(),
            )
        return spec

    def create_workflow(self, raw: Any, actor: str) -> dict[str, Any]:
        try:
            with self.store.tx() as s:
                spec = self._checked(s, raw)
                if s.get(DefinitionRow, spec.id) is not None:
                    raise EngineError("workflow_exists", f"workflow {spec.id} exists", 409)
                now = self.clock()
                s.add(
                    DefinitionRow(
                        id=spec.id,
                        name=spec.name,
                        description=spec.description,
                        enabled=True,
                        latest_version=1,
                        created_at=now,
                        updated_at=now,
                    )
                )
                self._add_version(s, spec, 1, actor, now)
        except IntegrityError as exc:
            raise EngineError("workflow_exists", "workflow exists", 409) from exc
        return self.get_workflow(spec.id)

    def update_workflow(self, wid: str, raw: Any, actor: str) -> dict[str, Any]:
        """Store a new immutable version when the content changed."""
        if not isinstance(raw, dict) or raw.get("id", wid) != wid:
            raise EngineError("id_mismatch", "the definition id must match the URL", 422)
        raw = {**raw, "id": wid}

        def run() -> bool:
            with self.store.tx() as s:
                d = s.get(DefinitionRow, wid)
                if d is None:
                    raise EngineError("unknown_workflow", f"no workflow {wid}", 404)
                spec = self._checked(s, raw)
                latest = s.get(VersionRow, f"{wid}@{d.latest_version}")
                if latest is not None and latest.content_hash == content_hash(spec):
                    return False
                now = self.clock()
                d.latest_version += 1
                d.name = spec.name
                d.description = spec.description
                d.updated_at = now
                self._add_version(s, spec, d.latest_version, actor, now)
                return True

        try:
            changed = self._retry(run)
        except IntegrityError as exc:
            raise EngineError("conflict", "a concurrent edit stored this version", 409) from exc
        out = self.get_workflow(wid)
        out["changed"] = changed
        return out

    def set_enabled(self, wid: str, enabled: bool) -> dict[str, Any]:
        def run() -> None:
            with self.store.tx() as s:
                d = s.get(DefinitionRow, wid)
                if d is None:
                    raise EngineError("unknown_workflow", f"no workflow {wid}", 404)
                d.enabled = enabled
                d.updated_at = self.clock()

        self._retry(run)
        return self.get_workflow(wid)

    def get_workflow(self, wid: str, version: int | None = None) -> dict[str, Any]:
        with self.store.tx() as s:
            d = s.get(DefinitionRow, wid)
            if d is None:
                raise EngineError("unknown_workflow", f"no workflow {wid}", 404)
            versions = s.scalars(
                select(VersionRow).where(VersionRow.workflow_id == wid).order_by(VersionRow.version)
            ).all()
            chosen = version or d.latest_version
            row = next((v for v in versions if v.version == chosen), None)
            if row is None:
                raise EngineError("unknown_version", f"{wid} has no version {chosen}", 404)
            return {
                **self._definition_dict(d),
                "version": row.version,
                "content_hash": row.content_hash,
                "definition": loads(row.spec),
                "versions": [
                    {
                        "version": v.version,
                        "content_hash": v.content_hash,
                        "created_at": v.created_at,
                        "created_by": v.created_by,
                    }
                    for v in versions
                ],
            }

    @staticmethod
    def _definition_dict(d: DefinitionRow) -> dict[str, Any]:
        return {
            "id": d.id,
            "name": d.name,
            "description": d.description,
            "enabled": d.enabled,
            "latest_version": d.latest_version,
            "created_at": d.created_at,
            "updated_at": d.updated_at,
        }

    def list_workflows(self, limit: int = 200) -> list[dict[str, Any]]:
        with self.store.tx() as s:
            rows = s.scalars(select(DefinitionRow).order_by(DefinitionRow.id).limit(limit)).all()
            return [self._definition_dict(d) for d in rows]

    # ----------------------------------------------------------- executions
    def start(
        self,
        workflow_id: str,
        inputs: dict[str, Any] | None,
        *,
        version: int | None = None,
        idempotency_key: str | None = None,
        trigger: str = "manual",
        trigger_ref: str = "",
        actor: str = "api",
    ) -> tuple[dict[str, Any], bool]:
        for _ in range(3):
            try:
                with self.store.tx() as s:
                    ex, created = self._start_in(
                        s,
                        workflow_id,
                        inputs or {},
                        version=version,
                        key=f"execute:{idempotency_key}" if idempotency_key else None,
                        trigger=trigger,
                        trigger_ref=trigger_ref,
                        actor=actor,
                    )
                    ex_id = ex.id
                return self.execution(ex_id), created
            except IntegrityError:
                # A concurrent request with the same key won; read its result.
                continue
        raise EngineError("conflict", "concurrent start with the same idempotency key", 409)

    def _start_in(
        self,
        s: Session,
        workflow_id: str,
        inputs: dict[str, Any],
        *,
        version: int | None,
        key: str | None,
        trigger: str,
        trigger_ref: str,
        actor: str,
        parent: ExecutionRow | None = None,
        parent_step: str | None = None,
        chain_depth: int = 0,
        correlation_id: str | None = None,
    ) -> tuple[ExecutionRow, bool]:
        """Every check runs before the first insert, so a refusal leaves the
        caller's transaction untouched."""
        now = self.clock()
        request = _hash({"workflow": workflow_id, "version": version, "inputs": inputs})
        if key:
            seen = s.get(IdempotencyRow, key)
            if seen is not None and seen.expires_at > now:
                if seen.request_hash != request:
                    raise EngineError(
                        "idempotency_conflict",
                        "this idempotency key was used for a different request",
                        409,
                    )
                ex = s.get(ExecutionRow, seen.result_ref)
                if ex is not None:
                    return ex, False
        d = s.get(DefinitionRow, workflow_id)
        if d is None:
            raise EngineError("unknown_workflow", f"no workflow {workflow_id}", 404)
        if not d.enabled:
            raise EngineError("workflow_disabled", f"workflow {workflow_id} is disabled", 409)
        v = version or d.latest_version
        spec = self._load_spec(s, workflow_id, v)
        if spec is None:
            raise EngineError("unknown_version", f"{workflow_id} has no version {v}", 404)
        # The registry can change between deployments; re-check before running.
        _, report = validate(spec.model_dump(mode="json"), self.registry, self._resolver(s))
        if not report.valid:
            raise EngineError(
                "definition_invalid_now",
                "the stored definition no longer validates against this deployment",
                409,
                report.as_dict(),
            )
        try:
            clean = check_fields(spec.input_schema, inputs, "inputs")
            check_payload(clean, limit=MAX_INPUT_BYTES, what="inputs")
        except (ValueError, PayloadError) as exc:
            raise EngineError("invalid_inputs", str(exc), 422) from exc
        if sensitive_keys(clean):
            raise EngineError("secret_in_inputs", "inputs carry credential-like keys", 422)
        depth = (parent.depth + 1) if parent is not None else 0
        if depth > MAX_CALL_DEPTH:
            raise EngineError("call_depth", "workflow_call nesting is too deep", 409)
        seen = s.get(IdempotencyRow, key) if key else None
        if seen is not None:
            s.delete(seen)
            s.flush()
        ex_id = "wfx_" + uuid.uuid4().hex[:24]
        corr = correlation_id or uuid.uuid4().hex[:16]
        deadline = now + float(spec.limits.deadline_s or DEFAULT_DEADLINE_S)
        if parent is not None:
            deadline = min(deadline, parent.deadline_at)
        ex = ExecutionRow(
            id=ex_id,
            workflow_id=workflow_id,
            version=v,
            content_hash=content_hash(spec),
            status="created",
            inputs=dumps(clean),
            correlation_id=corr,
            idempotency_key=key,
            trigger=trigger,
            trigger_ref=trigger_ref[:200],
            parent_execution_id=parent.id if parent is not None else None,
            parent_step_id=parent_step,
            depth=depth,
            chain_depth=chain_depth,
            advance_count=0,
            created_at=now,
            deadline_at=deadline,
            updated_at=now,
        )
        s.add(ex)
        for sd in spec.steps:
            s.add(
                StepRow(
                    id=f"{ex_id}:{sd.id}",
                    execution_id=ex_id,
                    step_id=sd.id,
                    step_type=sd.type,
                    status="pending",
                    attempt=0,
                    polls=0,
                    outcome_uncertain=False,
                    updated_at=now,
                )
            )
        s.add(
            TransitionRow(
                execution_id=ex_id,
                step_id=None,
                kind="workflow",
                old="none",
                new="created",
                at=now,
                reason=f"{trigger} by {actor}"[:400],
                worker_id=actor[:80],
                correlation_id=corr,
                attempt=0,
            )
        )
        self._wf(s, ex, "queued", "accepted", actor)
        if key:
            s.add(
                IdempotencyRow(
                    key=key,
                    scope=key.split(":", 1)[0],
                    request_hash=request,
                    result_ref=ex_id,
                    created_at=now,
                    expires_at=now + IDEMPOTENCY_TTL_S,
                )
            )
        bus.publish(
            s,
            "workflow.created",
            {"workflow_id": workflow_id, "execution_id": ex_id, "version": v, "trigger": trigger},
            source=f"workflow:{workflow_id}",
            correlation_id=corr,
            now=now,
            execution_id=ex_id,
            chain_depth=chain_depth,
            event_id=f"evt_{ex_id}:created",
        )
        self._outbox(s, "advance", ex_id)
        return ex, True

    # -------------------------------------------------------------- advance
    def advance(self, execution_id: str, worker: str = "engine") -> str | None:
        try:
            return self._retry(lambda: self._advance_once(execution_id, worker))
        except EngineError as exc:
            if exc.code != "conflict":
                raise
            log.warning("advance of %s kept conflicting; reconciliation will retry", execution_id)
            return None

    def _advance_once(self, execution_id: str, worker: str) -> str | None:
        with self.store.tx() as s:
            ex = s.get(ExecutionRow, execution_id)
            if ex is None:
                return None
            if ex.status in WORKFLOW_TERMINAL:
                return ex.status
            spec = self._load_spec(s, ex.workflow_id, ex.version)
            assert spec is not None
            by_id = {sd.id: sd for sd in spec.steps}
            rows = {
                r.step_id: r
                for r in s.scalars(select(StepRow).where(StepRow.execution_id == ex.id)).all()
            }
            now = self.clock()
            if ex.status == "queued":
                ex.started_at = now
                self._wf(s, ex, "running", "started", worker)
                bus.publish(
                    s,
                    "workflow.started",
                    {"workflow_id": ex.workflow_id, "execution_id": ex.id},
                    source=f"workflow:{ex.workflow_id}",
                    correlation_id=ex.correlation_id,
                    now=now,
                    execution_id=ex.id,
                    chain_depth=ex.chain_depth,
                    event_id=f"evt_{ex.id}:started",
                )
            if now >= ex.deadline_at:
                self._finish(
                    s,
                    ex,
                    rows,
                    "timed_out",
                    worker,
                    {"category": "deadline", "message": "the workflow deadline passed"},
                )
            else:
                order, _ = topo_order(spec.steps)
                dispatch = ex.status not in ("paused", "recovery_required")
                changed = True
                while changed:
                    changed = False
                    for sid in order:
                        if self._progress(s, ex, spec, by_id[sid], rows, by_id, worker, dispatch):
                            changed = True
                self._settle(s, ex, spec, rows, by_id, worker)
            ex.advance_count += 1
            ex.updated_at = now
            return ex.status

    def _progress(
        self,
        s: Session,
        ex: ExecutionRow,
        spec: WorkflowSpec,
        sd: StepDef,
        rows: dict[str, StepRow],
        by_id: dict[str, StepDef],
        worker: str,
        dispatch: bool,
    ) -> bool:
        row = rows[sd.id]
        if row.status == "pending":
            deps = [rows[d] for d in sd.depends_on]
            if any(d.status not in STEP_TERMINAL for d in deps):
                return False
            if any(d.status in _FAILED and not by_id[d.step_id].optional for d in deps):
                return False  # _settle fails the workflow
            skipped = [d for d in deps if d.status == "skipped"]
            if sd.type == "join" and sd.join_mode == "any":
                skip = bool(deps) and len(skipped) == len(deps)
            else:
                skip = bool(skipped)
            if skip:
                self._st(s, ex, row, "skipped", "an upstream step was skipped", worker)
                return True
            if not dispatch:
                return False
            self._st(s, ex, row, "ready", "dependencies finished", worker)
            self._begin(s, ex, spec, sd, row, rows, worker)
            return True
        if row.status == "ready" and dispatch:
            before = row.status
            self._begin(s, ex, spec, sd, row, rows, worker)
            return row.status != before
        return False

    def _begin(
        self,
        s: Session,
        ex: ExecutionRow,
        spec: WorkflowSpec,
        sd: StepDef,
        row: StepRow,
        rows: dict[str, StepRow],
        worker: str,
    ) -> None:
        now = self.clock()
        row.started_at = row.started_at or now
        try:
            if sd.type == "condition":
                assert sd.condition is not None
                ctx = self._ctx(ex, sd, row, rows)
                result = evaluate(
                    sd.condition.op, ctx.resolve(sd.condition.left), ctx.resolve(sd.condition.right)
                )
                row.output = dumps({"result": result})
                self._st(s, ex, row, "completed", f"condition evaluated {result}", worker)
                for target in sd.if_false if result else sd.if_true:
                    t = rows[target]
                    if t.status == "pending":
                        self._st(s, ex, t, "skipped", f"condition {sd.id} was {result}", worker)
            elif sd.type == "parallel":
                row.output = dumps({"branches": sd.branches, "max_concurrency": sd.max_concurrency})
                self._st(s, ex, row, "completed", "fan-out", worker)
            elif sd.type == "join":
                done = [d for d in sd.depends_on if rows[d].status == "completed"]
                row.output = dumps({"completed": done})
                self._st(s, ex, row, "completed", "joined", worker)
            elif sd.type == "emit_event":
                assert sd.event_type is not None
                payload = self._ctx(ex, sd, row, rows).resolve(sd.payload)
                eid = bus.publish(
                    s,
                    sd.event_type,
                    payload,
                    source=f"workflow:{ex.workflow_id}",
                    correlation_id=ex.correlation_id,
                    now=now,
                    execution_id=ex.id,
                    chain_depth=ex.chain_depth,
                    event_id=f"evt_{row.id}",
                )
                row.output = dumps({"event_id": eid})
                self._st(s, ex, row, "completed", "event emitted", worker)
            elif sd.type == "delay":
                assert sd.delay_s is not None
                row.available_at = now + sd.delay_s
                self._st(s, ex, row, "waiting", f"delay {sd.delay_s:g}s", worker)
            elif sd.type == "approval":
                self._request_approval(s, ex, spec, sd, row, rows, worker)
            elif sd.type == "workflow_call":
                assert sd.workflow_id is not None
                inputs = self._ctx(ex, sd, row, rows).resolve(sd.inputs)
                child, _ = self._start_in(
                    s,
                    sd.workflow_id,
                    inputs,
                    version=sd.workflow_version,
                    key=f"call:{row.id}:{row.attempt}",
                    trigger="workflow_call",
                    trigger_ref=row.id,
                    actor=f"workflow:{ex.id}",
                    parent=ex,
                    parent_step=sd.id,
                    chain_depth=ex.chain_depth,
                    correlation_id=ex.correlation_id,
                )
                row.child_execution_id = child.id
                self._st(s, ex, row, "waiting", f"child execution {child.id}", worker)
            elif sd.type == "task":
                self._dispatch_task(s, ex, spec, sd, row, rows, worker)
        except (PayloadError, bus.EventError, ValueError) as exc:
            self._fail_step(s, ex, row, "invalid_input", str(exc), worker)
        except EngineError as exc:
            self._fail_step(s, ex, row, exc.code, exc.message, worker)

    def _dispatch_task(
        self,
        s: Session,
        ex: ExecutionRow,
        spec: WorkflowSpec,
        sd: StepDef,
        row: StepRow,
        rows: dict[str, StepRow],
        worker: str,
    ) -> None:
        assert sd.task is not None
        task = self.registry.get(sd.task)
        if task is None:
            self._fail_step(s, ex, row, "not_registered", f"task {sd.task} is gone", worker)
            return
        if task.approval_required or sd.requires_approval:
            ap = s.get(ApprovalRow, row.approval_id) if row.approval_id else None
            if ap is None or ap.status != "approved" or ap.attempt != row.attempt:
                self._request_approval(s, ex, spec, sd, row, rows, worker)
                return
        active = [
            r for r in rows.values() if r.step_type == "task" and r.status in ("queued", "running")
        ]
        if len(active) >= spec.limits.max_concurrent_steps:
            return
        for p in spec.steps:
            if p.type == "parallel" and sd.id in p.branches:
                busy = [b for b in p.branches if rows[b].status in ("queued", "running")]
                if len(busy) >= p.max_concurrency:
                    return
        row.available_at = self.clock()
        self._st(s, ex, row, "queued", "dispatched", worker)
        self._outbox(s, "step", row.id)

    # ------------------------------------------------------------ approvals
    def _approval_spec(self, sd: StepDef) -> ApprovalSpec:
        if sd.approval is not None:
            return sd.approval
        task = self.registry.get(sd.task or "")
        reason = task.description if task is not None else "this step requires approval"
        return ApprovalSpec(
            action=f"run {sd.task}", reason=reason[:2000] or "approval", risk="medium"
        )

    def _action_hash(
        self, ex: ExecutionRow, sd: StepDef, row: StepRow, rows: dict[str, StepRow]
    ) -> str:
        """Binds an approval to this execution, definition version, step,
        attempt and the exact resolved inputs of the action."""
        resolved = self._ctx(ex, sd, row, rows).resolve(sd.inputs) if sd.type == "task" else {}
        return _hash(
            {
                "execution": ex.id,
                "content_hash": ex.content_hash,
                "step": sd.id,
                "attempt": row.attempt,
                "task": sd.task,
                "inputs": resolved,
                "approval": self._approval_spec(sd).model_dump(mode="json"),
            }
        )

    def _request_approval(
        self,
        s: Session,
        ex: ExecutionRow,
        spec: WorkflowSpec,
        sd: StepDef,
        row: StepRow,
        rows: dict[str, StepRow],
        worker: str,
    ) -> None:
        now = self.clock()
        aspec = self._approval_spec(sd)
        ap = ApprovalRow(
            id="apr_" + uuid.uuid4().hex[:24],
            execution_id=ex.id,
            step_id=sd.id,
            step_row=row.id,
            attempt=row.attempt,
            action=aspec.action,
            action_hash=self._action_hash(ex, sd, row, rows),
            content_hash=ex.content_hash,
            reason=aspec.reason,
            risk=aspec.risk,
            status="pending",
            requested_at=now,
            expires_at=now + aspec.expires_in_s,
        )
        s.add(ap)
        row.approval_id = ap.id
        self._st(s, ex, row, "waiting_approval", f"approval {ap.id} requested", worker)
        bus.publish(
            s,
            "approval.requested",
            {
                "approval_id": ap.id,
                "execution_id": ex.id,
                "step_id": sd.id,
                "action": ap.action,
                "risk": ap.risk,
                "expires_at": ap.expires_at,
            },
            source=f"workflow:{ex.workflow_id}",
            correlation_id=ex.correlation_id,
            now=now,
            execution_id=ex.id,
            chain_depth=ex.chain_depth,
            event_id=f"evt_{ap.id}:requested",
        )

    def decide(
        self,
        approval_id: str,
        decision: str,
        approver_ref: str,
        note: str = "",
        expected_action_hash: str | None = None,
    ) -> dict[str, Any]:
        if decision not in ("approve", "reject"):
            raise EngineError("bad_decision", "decision must be approve or reject", 422)
        outcome: dict[str, Any] = {}

        def run() -> None:
            outcome.clear()
            with self.store.tx() as s:
                ap = s.get(ApprovalRow, approval_id)
                if ap is None:
                    raise EngineError("unknown_approval", f"no approval {approval_id}", 404)
                if ap.status != "pending":
                    raise EngineError("approval_not_pending", f"approval is {ap.status}", 409)
                if expected_action_hash is not None and expected_action_hash != ap.action_hash:
                    raise EngineError(
                        "stale_approval", "the approval does not match the action you saw", 409
                    )
                now = self.clock()
                ex = s.get(ExecutionRow, ap.execution_id)
                row = s.get(StepRow, ap.step_row)
                assert ex is not None and row is not None
                if now >= ap.expires_at:
                    self._expire(s, ex, ap, row, "decision arrived after expiry")
                    outcome["error"] = ("approval_expired", "the approval expired", 409)
                    return
                stale = self._stale_reason(s, ex, ap, row)
                if stale:
                    ap.status = "cancelled"
                    ap.decided_at = now
                    ap.note = f"stale: {stale}"
                    outcome["error"] = ("stale_approval", stale, 409)
                    return
                ap.decided_at = now
                ap.approver_ref = approver_ref[:160]
                ap.note = redact(note, 2000) or None
                who = f"approver {ap.approver_ref}"
                if decision == "approve":
                    ap.status = "approved"
                    if row.step_type == "approval":
                        row.output = dumps(
                            {
                                "approval_id": ap.id,
                                "approved_by": ap.approver_ref,
                                "decided_at": now,
                            }
                        )
                        self._st(s, ex, row, "completed", f"approved by {who}", "api")
                    else:
                        self._st(s, ex, row, "ready", f"approved by {who}", "api")
                else:
                    ap.status = "rejected"
                    row.error = dumps(
                        {"category": "approval_rejected", "message": redact(note) or "rejected"}
                    )
                    self._st(s, ex, row, "failed", f"rejected by {who}", "api")
                bus.publish(
                    s,
                    f"approval.{ap.status}",
                    {
                        "approval_id": ap.id,
                        "execution_id": ex.id,
                        "step_id": ap.step_id,
                        "approver_ref": ap.approver_ref,
                    },
                    source="api",
                    correlation_id=ex.correlation_id,
                    now=now,
                    execution_id=ex.id,
                    chain_depth=ex.chain_depth,
                    event_id=f"evt_{ap.id}:{ap.status}",
                )
                self._outbox(s, "advance", ex.id)

        self._retry(run)
        if "error" in outcome:
            code, message, status = outcome["error"]
            raise EngineError(code, message, status)
        return self.approval(approval_id)

    def _stale_reason(
        self, s: Session, ex: ExecutionRow, ap: ApprovalRow, row: StepRow
    ) -> str | None:
        if ex.status in WORKFLOW_TERMINAL:
            return f"the execution is {ex.status}"
        if row.status != "waiting_approval" or row.approval_id != ap.id:
            return "the step is no longer waiting for this approval"
        if row.attempt != ap.attempt or ex.content_hash != ap.content_hash:
            return "the step or definition version changed"
        spec = self._load_spec(s, ex.workflow_id, ex.version)
        assert spec is not None
        sd = next(x for x in spec.steps if x.id == ap.step_id)
        rows = {
            r.step_id: r
            for r in s.scalars(select(StepRow).where(StepRow.execution_id == ex.id)).all()
        }
        try:
            current = self._action_hash(ex, sd, row, rows)
        except PayloadError:
            return "the action can no longer be resolved"
        if current != ap.action_hash:
            return "the resolved action changed since the approval was requested"
        return None

    def _expire(
        self, s: Session, ex: ExecutionRow, ap: ApprovalRow, row: StepRow, reason: str
    ) -> None:
        ap.status = "expired"
        ap.decided_at = self.clock()
        ap.note = reason
        if row.status == "waiting_approval" and row.approval_id == ap.id:
            row.error = dumps({"category": "approval_expired", "message": reason})
            self._st(s, ex, row, "timed_out", "approval expired", "reconciler")
            self._outbox(s, "advance", ex.id)

    def approval(self, approval_id: str) -> dict[str, Any]:
        with self.store.tx() as s:
            ap = s.get(ApprovalRow, approval_id)
            if ap is None:
                raise EngineError("unknown_approval", f"no approval {approval_id}", 404)
            audit = s.scalars(
                select(TransitionRow)
                .where(TransitionRow.execution_id == ap.execution_id)
                .where(TransitionRow.step_id == ap.step_id)
                .order_by(TransitionRow.id)
            ).all()
            out = self._approval_dict(ap)
            out["audit"] = [self._transition_dict(t) for t in audit]
            return out

    def list_approvals(
        self, status: str | None = "pending", execution_id: str | None = None, limit: int = 100
    ) -> list[dict[str, Any]]:
        with self.store.tx() as s:
            q = select(ApprovalRow).order_by(ApprovalRow.requested_at.desc()).limit(limit)
            if status:
                q = q.where(ApprovalRow.status == status)
            if execution_id:
                q = q.where(ApprovalRow.execution_id == execution_id)
            return [self._approval_dict(a) for a in s.scalars(q).all()]

    @staticmethod
    def _approval_dict(ap: ApprovalRow) -> dict[str, Any]:
        return {
            "id": ap.id,
            "execution_id": ap.execution_id,
            "step_id": ap.step_id,
            "attempt": ap.attempt,
            "action": ap.action,
            "action_hash": ap.action_hash,
            "content_hash": ap.content_hash,
            "reason": ap.reason,
            "risk": ap.risk,
            "status": ap.status,
            "requested_at": ap.requested_at,
            "expires_at": ap.expires_at,
            "decided_at": ap.decided_at,
            "approver_ref": ap.approver_ref,
            "note": ap.note,
        }

    def cancel_approval(self, approval_id: str, actor: str) -> dict[str, Any]:
        """Withdrawing a pending approval fails its step, like a rejection."""
        return self.decide(approval_id, "reject", actor, "approval request cancelled")

    # --------------------------------------------------------------- settle
    def _settle(
        self,
        s: Session,
        ex: ExecutionRow,
        spec: WorkflowSpec,
        rows: dict[str, StepRow],
        by_id: dict[str, StepDef],
        worker: str,
    ) -> None:
        if ex.status == "paused":
            return
        failures = [
            r for r in rows.values() if r.status in _FAILED and not by_id[r.step_id].optional
        ]
        if any(r.outcome_uncertain for r in failures):
            if ex.status != "recovery_required":
                self._wf(
                    s,
                    ex,
                    "recovery_required",
                    "a step outcome is uncertain; an operator must reconcile it",
                    worker,
                )
            return
        if failures:
            first = failures[0]
            err = loads(first.error) or {"category": first.status}
            self._finish(s, ex, rows, "failed", worker, {"step_id": first.step_id, **err})
            return
        if ex.status == "recovery_required":
            self._wf(s, ex, "running", "operator resolved the uncertain step", worker)
        if all(r.status in STEP_TERMINAL for r in rows.values()):
            try:
                outputs = self._ctx(ex, None, None, rows).resolve(spec.outputs)
                check_payload(outputs, limit=MAX_OUTPUT_BYTES, what="workflow outputs")
            except PayloadError as exc:
                self._finish(
                    s, ex, rows, "failed", worker, {"category": "outputs", "message": str(exc)}
                )
                return
            ex.outputs = dumps(outputs)
            self._finish(s, ex, rows, "completed", worker)
            return
        states = {r.status for r in rows.values()}
        if states & {"running", "queued", "ready"}:
            target = "running"
        elif "waiting_approval" in states:
            target = "waiting_approval"
        elif "retrying" in states:
            target = "retrying"
        elif "waiting" in states:
            target = "waiting"
        else:
            target = "running"
        if target != ex.status:
            self._wf(s, ex, target, "step states changed", worker)

    def _finish(
        self,
        s: Session,
        ex: ExecutionRow,
        rows: dict[str, StepRow],
        status: str,
        worker: str,
        error: dict[str, Any] | None = None,
    ) -> None:
        for r in rows.values():
            if r.status in STEP_TERMINAL:
                continue
            new = "cancelled"
            if status == "timed_out" and r.status not in ("pending", "ready"):
                new = "timed_out"
            self._st(s, ex, r, new, f"workflow {status}", worker)
            if r.approval_id:
                ap = s.get(ApprovalRow, r.approval_id)
                if ap is not None and ap.status == "pending":
                    ap.status = "cancelled"
                    ap.decided_at = self.clock()
                    ap.note = f"workflow {status}"
            if r.child_execution_id:
                child = s.get(ExecutionRow, r.child_execution_id)
                if child is not None and child.status not in WORKFLOW_TERMINAL:
                    child_rows = {
                        c.step_id: c
                        for c in s.scalars(
                            select(StepRow).where(StepRow.execution_id == child.id)
                        ).all()
                    }
                    self._finish(s, child, child_rows, "cancelled", worker, {"category": "parent"})
        if error is not None:
            ex.error = dumps(
                {k: (redact(v) if isinstance(v, str) else v) for k, v in error.items()}
            )
        ex.finished_at = self.clock()
        self._wf(s, ex, status, f"workflow {status}", worker)
        etype = {
            "completed": "workflow.completed",
            "cancelled": "workflow.cancelled",
        }.get(status, "workflow.failed")
        payload: dict[str, Any] = {"workflow_id": ex.workflow_id, "execution_id": ex.id}
        if etype == "workflow.failed":
            payload["error"] = loads(ex.error) or {"category": status}
            payload["status"] = status
        bus.publish(
            s,
            etype,
            payload,
            source=f"workflow:{ex.workflow_id}",
            correlation_id=ex.correlation_id,
            now=self.clock(),
            execution_id=ex.id,
            chain_depth=ex.chain_depth,
            event_id=f"evt_{ex.id}:{status}",
        )
        if ex.parent_execution_id and ex.parent_step_id:
            prow = s.get(StepRow, f"{ex.parent_execution_id}:{ex.parent_step_id}")
            parent = s.get(ExecutionRow, ex.parent_execution_id)
            if (
                prow is not None
                and parent is not None
                and prow.status == "waiting"
                and prow.child_execution_id == ex.id
            ):
                if status == "completed":
                    prow.output = dumps({"execution_id": ex.id, "outputs": loads(ex.outputs)})
                    self._st(s, parent, prow, "completed", f"child {ex.id} completed", worker)
                else:
                    prow.error = dumps(
                        {"category": "child_failed", "message": f"child {ex.id} {status}"}
                    )
                    self._st(s, parent, prow, "failed", f"child {ex.id} {status}", worker)
                self._outbox(s, "advance", parent.id)

    # ------------------------------------------------------------- controls
    def pause(self, execution_id: str, actor: str) -> dict[str, Any]:
        def run() -> None:
            with self.store.tx() as s:
                ex = self._require(s, execution_id)
                if ex.status not in _ACTIVE_EX:
                    raise EngineError("cannot_pause", f"a {ex.status} execution cannot pause", 409)
                self._wf(s, ex, "paused", f"paused by {actor}", actor)

        self._retry(run)
        return self.execution(execution_id)

    def resume(self, execution_id: str, actor: str) -> dict[str, Any]:
        def run() -> None:
            with self.store.tx() as s:
                ex = self._require(s, execution_id)
                if ex.status != "paused":
                    raise EngineError(
                        "cannot_resume", f"a {ex.status} execution cannot resume", 409
                    )
                self._wf(s, ex, "running", f"resumed by {actor}", actor)
                self._outbox(s, "advance", ex.id)

        self._retry(run)
        return self.execution(execution_id)

    def cancel(self, execution_id: str, actor: str, reason: str = "") -> dict[str, Any]:
        """Cancels the workflow and its children. External Phase 08/09 jobs a
        step already started are not cancelled; their ids stay on the step."""

        def run() -> None:
            with self.store.tx() as s:
                ex = self._require(s, execution_id)
                if ex.status in WORKFLOW_TERMINAL:
                    raise EngineError("cannot_cancel", f"the execution is {ex.status}", 409)
                rows = {
                    r.step_id: r
                    for r in s.scalars(select(StepRow).where(StepRow.execution_id == ex.id)).all()
                }
                self._finish(
                    s,
                    ex,
                    rows,
                    "cancelled",
                    actor,
                    {"category": "cancelled", "message": reason or f"cancelled by {actor}"},
                )

        self._retry(run)
        return self.execution(execution_id)

    def resolve_step(
        self,
        execution_id: str,
        step_id: str,
        outcome: str,
        actor: str,
        output: dict[str, Any] | None = None,
        note: str = "",
    ) -> dict[str, Any]:
        """Operator reconciliation of an uncertain step: it happened
        (completed), it did not (failed), or run it again (retry)."""
        if outcome not in ("completed", "failed", "retry"):
            raise EngineError("bad_outcome", "outcome must be completed, failed or retry", 422)
        if output is not None:
            try:
                check_payload(output, limit=MAX_OUTPUT_BYTES, what="output")
            except PayloadError as exc:
                raise EngineError("invalid_output", str(exc), 422) from exc

        def run() -> None:
            with self.store.tx() as s:
                ex = self._require(s, execution_id)
                row = s.get(StepRow, f"{execution_id}:{step_id}")
                if row is None:
                    raise EngineError("unknown_step", f"no step {step_id}", 404)
                if ex.status != "recovery_required" or not (
                    row.status == "failed" and row.outcome_uncertain
                ):
                    raise EngineError(
                        "not_uncertain", "only an uncertain step of a recovery_required run", 409
                    )
                why = f"resolved {outcome} by {actor}: {note}"
                row.outcome_uncertain = False
                if outcome == "completed":
                    row.output = dumps(output or {})
                    self._st(s, ex, row, "completed", why, actor)
                elif outcome == "retry":
                    row.available_at = self.clock()
                    row.external_ref = None
                    self._st(s, ex, row, "queued", why, actor)
                    self._outbox(s, "step", row.id)
                else:
                    err = loads(row.error) or {}
                    err["resolution"] = redact(why, 400)
                    row.error = dumps(err)
                    s.add(
                        TransitionRow(
                            execution_id=ex.id,
                            step_id=row.step_id,
                            kind="step",
                            old="failed",
                            new="failed",
                            at=self.clock(),
                            reason=redact(why, 400),
                            worker_id=actor[:80],
                            correlation_id=ex.correlation_id,
                            attempt=row.attempt,
                        )
                    )
                    row.updated_at = self.clock()
                self._outbox(s, "advance", ex.id)

        self._retry(run)
        self.advance(execution_id, actor)
        return self.execution(execution_id)

    def _require(self, s: Session, execution_id: str) -> ExecutionRow:
        ex = s.get(ExecutionRow, execution_id)
        if ex is None:
            raise EngineError("unknown_execution", f"no execution {execution_id}", 404)
        return ex

    # ------------------------------------------------------- step execution
    def claim(self, row_id: str, worker: str) -> Claim | None:
        try:
            return self._retry(lambda: self._claim_once(row_id, worker), attempts=3)
        except EngineError:
            return None

    def _claim_once(self, row_id: str, worker: str) -> Claim | None:
        with self.store.tx() as s:
            row = s.get(StepRow, row_id)
            now = self.clock()
            if row is None or row.status != "queued":
                return None
            if row.available_at is not None and row.available_at > now + 0.5:
                return None
            ex = s.get(ExecutionRow, row.execution_id)
            if ex is None or ex.status not in (
                "running",
                "waiting",
                "waiting_approval",
                "retrying",
            ):
                return None
            spec = self._load_spec(s, ex.workflow_id, ex.version)
            assert spec is not None
            sd = next(x for x in spec.steps if x.id == row.step_id)
            task = self.registry.get(sd.task or "")
            if task is None or not self.registry.configured(task.id):
                self._fail_step(
                    s,
                    ex,
                    row,
                    "not_configured",
                    f"{sd.task} is not configured in this worker",
                    worker,
                )
                self._outbox(s, "advance", ex.id)
                return None
            if self.governor is not None:
                try:
                    self.governor.check(
                        f"task:{task.id}",
                        "workflow.task",
                        {
                            "resource": f"{ex.id}/{row.step_id}",
                            "run_id": ex.id,
                            "step_id": row.step_id,
                            "worker": worker[:80],
                            "attempt": row.attempt + 1,
                        },
                    )
                except GovernanceDenied as exc:
                    self._fail_step(
                        s,
                        ex,
                        row,
                        "permission_denied",
                        f"governance: {exc.code}: {exc.message}",
                        worker,
                    )
                    self._outbox(s, "advance", ex.id)
                    return None
            rows = {
                r.step_id: r
                for r in s.scalars(select(StepRow).where(StepRow.execution_id == ex.id)).all()
            }
            poll = row.external_ref is not None
            if poll:
                row.polls += 1
            else:
                row.attempt += 1
            ctx = self._ctx(ex, sd, row, rows)
            try:
                inputs = check_fields(task.input_schema, ctx.resolve(sd.inputs), task.id)
                check_payload(inputs, limit=MAX_INPUT_BYTES, what="step inputs")
            except (ValueError, PayloadError) as exc:
                self._fail_step(s, ex, row, "invalid_input", str(exc), worker)
                self._outbox(s, "advance", ex.id)
                return None
            row.lease_owner = worker[:80]
            row.lease_expires_at = now + self.lease_s
            self._st(s, ex, row, "running", "poll" if poll else f"attempt {row.attempt}", worker)
            att = AttemptRow(
                execution_id=ex.id,
                step_row=row.id,
                step_id=row.step_id,
                attempt=row.attempt,
                kind="poll" if poll else "run",
                status="running",
                started_at=now,
                worker_id=worker[:80],
                idempotency_key=ctx.idempotency_key,
            )
            s.add(att)
            s.flush()
            call = min(task.timeout_s, sd.timeout_s or spec.timeout_s)
            call = max(1.0, min(call, ex.deadline_at - now))
            return Claim(
                row_id=row.id,
                execution_id=ex.id,
                step_id=row.step_id,
                attempt=row.attempt,
                polls=row.polls,
                poll=poll,
                task=task,
                inputs=inputs,
                ctx=ctx,
                policy=sd.retry or spec.retry,
                call_timeout_s=call,
                attempt_id=att.id,
                worker_id=worker,
            )

    def extend_lease(self, claim: Claim) -> bool:
        def run() -> bool:
            with self.store.tx() as s:
                row = s.get(StepRow, claim.row_id)
                if not self._owns(row, claim):
                    return False
                assert row is not None
                row.lease_expires_at = self.clock() + self.lease_s
                return True

        try:
            return bool(self._retry(run, attempts=3))
        except EngineError:
            return False

    @staticmethod
    def _owns(row: StepRow | None, claim: Claim) -> bool:
        return (
            row is not None
            and row.status == "running"
            and row.lease_owner == claim.worker_id[:80]
            and row.attempt == claim.attempt
            and row.polls == claim.polls
        )

    def finish(
        self,
        claim: Claim,
        result: Completed | Pending | None = None,
        failure: Failure | None = None,
        timed_out: bool = False,
    ) -> str:
        return str(self._retry(lambda: self._finish_once(claim, result, failure, timed_out)))

    def _finish_once(
        self,
        claim: Claim,
        result: Completed | Pending | None,
        failure: Failure | None,
        timed_out: bool,
    ) -> str:
        with self.store.tx() as s:
            now = self.clock()
            row = s.get(StepRow, claim.row_id)
            att = s.get(AttemptRow, claim.attempt_id)
            assert att is not None

            def close(status: str, f: Failure | None = None) -> None:
                att.status = status
                att.finished_at = now
                att.duration_ms = int((now - att.started_at) * 1000)
                if f is not None:
                    att.error_category = f.category[:32]
                    att.error = redact(f.message)

            if not self._owns(row, claim):
                # Cancelled, or the lease was lost and the step moved on.
                close("discarded", failure)
                return "discarded"
            assert row is not None
            ex = s.get(ExecutionRow, row.execution_id)
            assert ex is not None
            task = claim.task
            if timed_out:
                failure = Failure(
                    "timeout", "call_timeout", f"no result within {claim.call_timeout_s:.0f}s"
                )
                if not (claim.poll or task.idempotent):
                    close("uncertain", failure)
                    self._fail_step(
                        s,
                        ex,
                        row,
                        "outcome_uncertain",
                        f"{task.id} timed out and may have acted; it is not repeated "
                        "automatically. An operator must resolve it.",
                        claim.worker_id,
                        uncertain=True,
                    )
                    self._outbox(s, "advance", ex.id)
                    return "uncertain"
            if failure is not None:
                close("failed", failure)
                row.error = dumps(failure.as_dict())
                limit_ok = (now - (row.started_at or now)) < task.timeout_s
                if claim.poll and failure.transient and limit_ok:
                    row.available_at = now + backoff(
                        claim.policy, max(row.polls, 1), None, self.rng
                    )
                    self._st(
                        s, ex, row, "retrying", f"poll failed: {failure.category}", claim.worker_id
                    )
                elif not claim.poll and should_retry(
                    claim.policy, failure, row.attempt, task.retryable
                ):
                    row.available_at = now + backoff(
                        claim.policy, row.attempt, failure.retry_after_s, self.rng
                    )
                    self._st(
                        s,
                        ex,
                        row,
                        "retrying",
                        f"{failure.category}: {failure.message}",
                        claim.worker_id,
                    )
                else:
                    self._st(
                        s,
                        ex,
                        row,
                        "failed",
                        f"{failure.category}: {failure.message}",
                        claim.worker_id,
                    )
                self._outbox(s, "advance", ex.id)
                return row.status
            if isinstance(result, Pending):
                try:
                    check_payload(result.external_ref, limit=MAX_REF_BYTES, what="external_ref")
                except PayloadError as exc:
                    close("failed", Failure("contract", "contract", str(exc)))
                    self._fail_step(s, ex, row, "contract", str(exc), claim.worker_id)
                    self._outbox(s, "advance", ex.id)
                    return "failed"
                row.external_ref = dumps(result.external_ref)
                if now - (row.started_at or now) > task.timeout_s:
                    close("timed_out")
                    self._fail_step(
                        s,
                        ex,
                        row,
                        "timeout",
                        "external work exceeded the task timeout",
                        claim.worker_id,
                        status="timed_out",
                    )
                else:
                    close("pending")
                    row.available_at = now + min(max(result.poll_after_s, 1.0), 3600.0)
                    self._st(s, ex, row, "waiting", "external work in progress", claim.worker_id)
                self._outbox(s, "advance", ex.id)
                return row.status
            if not isinstance(result, Completed):
                close("failed", Failure("contract", "contract", "task returned no result"))
                self._fail_step(s, ex, row, "contract", "task returned no result", claim.worker_id)
                self._outbox(s, "advance", ex.id)
                return "failed"
            problem = self._output_problem(task, result.output)
            if problem:
                close("failed", Failure("contract", "contract", problem))
                self._fail_step(s, ex, row, "contract", problem, claim.worker_id)
                self._outbox(s, "advance", ex.id)
                return "failed"
            for i, (etype, payload) in enumerate(result.events):
                try:
                    bus.publish(
                        s,
                        etype,
                        payload,
                        source=f"task:{task.id}",
                        correlation_id=ex.correlation_id,
                        now=now,
                        execution_id=ex.id,
                        chain_depth=ex.chain_depth,
                        event_id=f"evt_{row.id}:{row.attempt}:{row.polls}:{i}",
                    )
                except bus.EventError as exc:
                    log.warning("task %s emitted an invalid event: %s", task.id, exc)
            row.output = dumps(result.output)
            row.error = None
            close("completed")
            self._st(s, ex, row, "completed", "task completed", claim.worker_id)
            self._outbox(s, "advance", ex.id)
            return "completed"

    @staticmethod
    def _output_problem(task: TaskSpec, output: Any) -> str | None:
        if not isinstance(output, dict):
            return "task output must be an object"
        try:
            check_payload(output, limit=MAX_OUTPUT_BYTES, what="task output")
        except PayloadError as exc:
            return str(exc)
        for name, fs in task.output_schema.items():
            if fs.required and name not in output:
                return f"task output is missing {name}"
        return None

    # -------------------------------------------------------- reconciliation
    def reconcile(self, worker: str, limit: int = 100) -> dict[str, int]:
        """Repairs everything a lost message or a dead worker can leave
        behind. Safe to run from any number of workers at once."""
        stats = {
            "leases_expired": 0,
            "due_steps": 0,
            "republished": 0,
            "executions_nudged": 0,
            "approvals_expired": 0,
            "workers_lost": 0,
        }
        now = self.clock()
        with self.store.tx() as s:
            expired = s.scalars(
                select(StepRow.id)
                .where(StepRow.status == "running", StepRow.lease_expires_at < now)
                .limit(limit)
            ).all()
            due = s.scalars(
                select(StepRow.id)
                .where(StepRow.status.in_(("retrying", "waiting")), StepRow.available_at <= now)
                .limit(limit)
            ).all()
            stale = s.scalars(
                select(StepRow.id)
                .where(StepRow.status == "queued", StepRow.updated_at < now - STALE_QUEUED_S)
                .limit(limit)
            ).all()
            nudge = s.scalars(
                select(ExecutionRow.id)
                .where(ExecutionRow.status.not_in(tuple(WORKFLOW_TERMINAL)))
                .where(
                    (ExecutionRow.updated_at < now - STALE_EXECUTION_S)
                    | (ExecutionRow.deadline_at <= now)
                )
                .limit(limit)
            ).all()
            approvals = s.scalars(
                select(ApprovalRow.id)
                .where(ApprovalRow.status == "pending", ApprovalRow.expires_at <= now)
                .limit(limit)
            ).all()
        for rid in expired:
            stats["leases_expired"] += self._safe(lambda r=rid: self._lease_lost(r, worker))
        for rid in due:
            stats["due_steps"] += self._safe(lambda r=rid: self._wake(r, worker))
        for rid in stale:
            stats["republished"] += self._safe(lambda r=rid: self._republish(r))
        for eid in nudge:
            stats["executions_nudged"] += self._safe(lambda e=eid: self._nudge(e))
        for aid in approvals:
            stats["approvals_expired"] += self._safe(lambda a=aid: self._expire_one(a))
        stats["workers_lost"] = self._mark_lost_workers(now)
        self._prune(now)
        return stats

    def release_dead_process_leases(self, live_worker: str) -> dict[str, Any]:
        """Expire, now, every lease held by a worker other than ``live_worker``.

        Only for a deployment where one process owns the database and has just
        started (the phone after Android killed the app): every other lease
        then belongs to a process that no longer exists, and waiting for it to
        expire only delays the resume. Each released step goes through the same
        rules as an expired lease: an idempotent step is retried, a
        non-idempotent one is failed as ``outcome_uncertain`` and its run goes
        to ``recovery_required``. Nothing is repeated that could have acted.
        """
        now = self.clock()
        with self.store.tx() as s:
            rows = s.scalars(
                select(StepRow).where(
                    StepRow.status == "running",
                    or_(StepRow.lease_owner.is_(None), StepRow.lease_owner != live_worker),
                )
            ).all()
            ids = [r.id for r in rows]
            for r in rows:
                r.lease_expires_at = now - 0.001
        released = [
            rid for rid in ids if self._safe(lambda r=rid: self._lease_lost(r, live_worker))
        ]
        uncertain = 0
        with self.store.tx() as s:
            for rid in released:
                row = s.get(StepRow, rid)
                if row is not None and row.outcome_uncertain:
                    uncertain += 1
        return {"released": len(released), "retrying": len(released) - uncertain,
                "needs_review": uncertain}

    def _safe(self, fn: Any) -> int:
        try:
            return 1 if self._retry(fn, attempts=3) else 0
        except EngineError:
            return 0

    def _lease_lost(self, row_id: str, worker: str) -> bool:
        with self.store.tx() as s:
            row = s.get(StepRow, row_id)
            now = self.clock()
            if row is None or row.status != "running" or (row.lease_expires_at or now) >= now:
                return False
            ex = s.get(ExecutionRow, row.execution_id)
            assert ex is not None
            spec = self._load_spec(s, ex.workflow_id, ex.version)
            assert spec is not None
            sd = next(x for x in spec.steps if x.id == row.step_id)
            task = self.registry.get(sd.task or "")
            for att in s.scalars(
                select(AttemptRow).where(
                    AttemptRow.step_row == row.id, AttemptRow.status == "running"
                )
            ).all():
                att.status = "lost"
                att.finished_at = now
                att.error_category = "worker_lost"
            failure = Failure(
                "worker_lost", "worker_lost", f"lease held by {row.lease_owner} expired"
            )
            if row.external_ref is not None:
                row.available_at = now
                self._st(s, ex, row, "retrying", "poll lease expired", worker)
            elif task is not None and task.idempotent:
                if should_retry(sd.retry or spec.retry, failure, row.attempt, task.retryable):
                    row.available_at = now + backoff(
                        sd.retry or spec.retry, row.attempt, None, self.rng
                    )
                    row.error = dumps(failure.as_dict())
                    self._st(s, ex, row, "retrying", failure.message, worker)
                else:
                    self._fail_step(s, ex, row, "worker_lost", failure.message, worker)
            else:
                self._fail_step(
                    s,
                    ex,
                    row,
                    "outcome_uncertain",
                    f"{failure.message}; the task may have acted and is not repeated automatically",
                    worker,
                    uncertain=True,
                )
            self._outbox(s, "advance", ex.id)
            return True

    def _wake(self, row_id: str, worker: str) -> bool:
        with self.store.tx() as s:
            row = s.get(StepRow, row_id)
            now = self.clock()
            if row is None or row.available_at is None or row.available_at > now:
                return False
            ex = s.get(ExecutionRow, row.execution_id)
            assert ex is not None
            if ex.status in WORKFLOW_TERMINAL or ex.status == "paused":
                return False
            if row.status == "retrying":
                self._st(s, ex, row, "queued", "retry due", worker)
                self._outbox(s, "step", row.id)
            elif row.status == "waiting" and row.step_type == "delay":
                row.output = dumps({"waited_until": row.available_at})
                self._st(s, ex, row, "completed", "delay elapsed", worker)
                self._outbox(s, "advance", ex.id)
            elif row.status == "waiting" and row.external_ref is not None:
                self._st(s, ex, row, "queued", "poll due", worker)
                self._outbox(s, "step", row.id)
            else:
                return False
            row.available_at = now
            return True

    def _republish(self, row_id: str) -> bool:
        with self.store.tx() as s:
            row = s.get(StepRow, row_id)
            if row is None or row.status != "queued":
                return False
            row.updated_at = self.clock()
            self._outbox(s, "step", row.id)
            return True

    def _nudge(self, execution_id: str) -> bool:
        with self.store.tx() as s:
            ex = s.get(ExecutionRow, execution_id)
            if ex is None or ex.status in WORKFLOW_TERMINAL:
                return False
            ex.updated_at = self.clock()
            self._outbox(s, "advance", ex.id)
            return True

    def _expire_one(self, approval_id: str) -> bool:
        with self.store.tx() as s:
            ap = s.get(ApprovalRow, approval_id)
            if ap is None or ap.status != "pending" or ap.expires_at > self.clock():
                return False
            ex = s.get(ExecutionRow, ap.execution_id)
            row = s.get(StepRow, ap.step_row)
            assert ex is not None and row is not None
            self._expire(s, ex, ap, row, "no decision before expiry")
            return True

    def _mark_lost_workers(self, now: float) -> int:
        with self.store.tx() as s:
            res = s.execute(
                update(WorkerRow)
                .where(WorkerRow.status == "active", WorkerRow.heartbeat_at < now - 3 * HEARTBEAT_S)
                .values(status="lost")
            )
            return int(res.rowcount or 0)

    def _prune(self, now: float) -> None:
        day = 86_400.0
        with self.store.tx() as s:
            s.execute(
                delete(OutboxRow).where(
                    OutboxRow.published_at.is_not(None), OutboxRow.published_at < now - day
                )
            )
            s.execute(delete(HeartbeatRow).where(HeartbeatRow.at < now - day))
            s.execute(delete(IdempotencyRow).where(IdempotencyRow.expires_at < now))

    # ---------------------------------------------------------------- outbox
    def outbox_batch(self, limit: int = 100) -> list[tuple[int, str, str]]:
        with self.store.tx() as s:
            rows = s.execute(
                select(OutboxRow.id, OutboxRow.kind, OutboxRow.ref)
                .where(OutboxRow.published_at.is_(None))
                .order_by(OutboxRow.id)
                .limit(limit)
            ).all()
            return [(int(r[0]), str(r[1]), str(r[2])) for r in rows]

    def mark_published(self, ids: list[int], via: str) -> None:
        if not ids:
            return
        with self.store.tx() as s:
            s.execute(
                update(OutboxRow)
                .where(OutboxRow.id.in_(ids), OutboxRow.published_at.is_(None))
                .values(published_at=self.clock(), published_via=via[:80])
            )

    def outbox_failed(self, ids: list[int], error: str) -> None:
        if not ids:
            return
        with self.store.tx() as s:
            s.execute(
                update(OutboxRow)
                .where(OutboxRow.id.in_(ids))
                .values(attempts=OutboxRow.attempts + 1, last_error=redact(error, 400))
            )

    def claim_outbox(self, limit: int, worker: str) -> list[tuple[int, str, str]]:
        """Direct mode (no Redis): take unpublished rows one CAS at a time."""
        taken: list[tuple[int, str, str]] = []
        for oid, kind, ref in self.outbox_batch(limit):
            with self.store.tx() as s:
                res = s.execute(
                    update(OutboxRow)
                    .where(OutboxRow.id == oid, OutboxRow.published_at.is_(None))
                    .values(published_at=self.clock(), published_via=f"direct:{worker}"[:80])
                )
                if res.rowcount == 1:
                    taken.append((oid, kind, ref))
        return taken

    def dead_letter(
        self, source: str, message_id: str, kind: str, ref: str, reason: str, deliveries: int
    ) -> None:
        with self.store.tx() as s:
            s.add(
                DeadLetterRow(
                    source=source[:16],
                    message_id=message_id[:64],
                    kind=kind[:12],
                    ref=ref[:84],
                    reason=redact(reason, 400),
                    deliveries=deliveries,
                    created_at=self.clock(),
                )
            )

    def dead_letters(self, limit: int = 100) -> list[dict[str, Any]]:
        with self.store.tx() as s:
            rows = s.scalars(
                select(DeadLetterRow).order_by(DeadLetterRow.id.desc()).limit(limit)
            ).all()
            return [
                {
                    "id": r.id,
                    "source": r.source,
                    "message_id": r.message_id,
                    "kind": r.kind,
                    "ref": r.ref,
                    "reason": r.reason,
                    "deliveries": r.deliveries,
                    "created_at": r.created_at,
                    "resolved_at": r.resolved_at,
                    "resolution": r.resolution,
                }
                for r in rows
            ]

    def handle(self, kind: str, ref: str, worker: str) -> Claim | None:
        """Process one message. Step messages return a claim for the caller to run."""
        if kind == "advance":
            self.advance(ref, worker)
        elif kind == "event":
            self.dispatch_event(ref, worker)
        elif kind == "step":
            return self.claim(ref, worker)
        else:
            raise EngineError("bad_message", f"unknown message kind {kind!r}", 500)
        return None

    # ---------------------------------------------------------------- events
    def emit_signal(
        self, event_type: str, payload: dict[str, Any], source: str, correlation_id: str = ""
    ) -> dict[str, Any]:
        if not SIGNAL_EVENT.match(event_type):
            raise EngineError(
                "event_type", "only workflow.signal.<name> events can be published here", 422
            )
        return self.publish_system(event_type, payload, source, correlation_id)

    def publish_system(
        self, event_type: str, payload: dict[str, Any], source: str, correlation_id: str = ""
    ) -> dict[str, Any]:
        try:
            with self.store.tx() as s:
                eid = bus.publish(
                    s,
                    event_type,
                    payload,
                    source=source,
                    correlation_id=correlation_id or uuid.uuid4().hex[:16],
                    now=self.clock(),
                )
        except bus.EventError as exc:
            raise EngineError("invalid_event", str(exc), 422) from exc
        return self.event(eid)

    def event(self, event_id: str) -> dict[str, Any]:
        with self.store.tx() as s:
            ev = s.get(EventRow, event_id)
            if ev is None:
                raise EngineError("unknown_event", f"no event {event_id}", 404)
            out = bus.event_dict(ev)
            out["deliveries"] = [
                {
                    "subscription_id": d.subscription_id,
                    "status": d.status,
                    "execution_id": d.execution_id,
                    "reason": d.reason,
                    "at": d.at,
                }
                for d in s.scalars(select(DeliveryRow).where(DeliveryRow.event_id == event_id))
            ]
            return out

    def list_events(
        self,
        execution_id: str | None = None,
        event_type: str | None = None,
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        with self.store.tx() as s:
            q = select(EventRow).order_by(EventRow.occurred_at.desc(), EventRow.id).limit(limit)
            if execution_id:
                q = q.where(EventRow.execution_id == execution_id)
            if event_type:
                q = q.where(EventRow.type == event_type)
            return [bus.event_dict(e) for e in s.scalars(q).all()]

    def dispatch_event(self, event_id: str, worker: str) -> int:
        try:
            return int(self._retry(lambda: self._dispatch_once(event_id)))
        except IntegrityError:
            return 0  # another worker recorded the same deliveries

    def _dispatch_once(self, event_id: str) -> int:
        with self.store.tx() as s:
            ev = s.get(EventRow, event_id)
            if ev is None:
                return 0
            evd = bus.event_dict(ev)
            subs = [
                sub
                for sub in s.scalars(
                    select(SubscriptionRow)
                    .where(SubscriptionRow.enabled.is_(True))
                    .order_by(SubscriptionRow.id)
                ).all()
                if bus.matches(sub.event_type, ev.type)
            ]
            triggered = 0
            now = self.clock()
            for sub in subs:
                exists = s.scalar(
                    select(DeliveryRow.id).where(
                        DeliveryRow.event_id == ev.id, DeliveryRow.subscription_id == sub.id
                    )
                )
                if exists is not None:
                    continue
                status, reason, ex_id = self._deliver(s, ev, evd, sub, now)
                s.add(
                    DeliveryRow(
                        event_id=ev.id,
                        subscription_id=sub.id,
                        status=status,
                        execution_id=ex_id,
                        reason=reason[:200],
                        at=now,
                    )
                )
                triggered += status == "triggered"
            return triggered

    def _deliver(
        self,
        s: Session,
        ev: EventRow,
        evd: dict[str, Any],
        sub: SubscriptionRow,
        now: float,
    ) -> tuple[str, str, str | None]:
        if not bus.filter_matches(loads(sub.filter) or {}, evd):
            return "filtered", "filter did not match", None
        if ev.chain_depth >= bus.MAX_CHAIN_DEPTH:
            return "refused", f"event chain deeper than {bus.MAX_CHAIN_DEPTH}", None
        if ev.execution_id:
            source = s.get(ExecutionRow, ev.execution_id)
            if source is not None and source.workflow_id == sub.workflow_id:
                return "refused", "a workflow cannot trigger itself through an event", None
        recent = s.scalar(
            select(func.count(DeliveryRow.id)).where(
                DeliveryRow.subscription_id == sub.id,
                DeliveryRow.status == "triggered",
                DeliveryRow.at > now - 3600,
            )
        )
        if int(recent or 0) >= sub.max_per_hour:
            return "refused", "subscription rate limit reached", None
        try:
            inputs = bus.resolve_event_ref(loads(sub.inputs) or {}, evd)
            ex, _ = self._start_in(
                s,
                sub.workflow_id,
                inputs,
                version=sub.version,
                key=f"event:{ev.id}:{sub.id}",
                trigger="event",
                trigger_ref=ev.id,
                actor=f"subscription:{sub.id}",
                chain_depth=ev.chain_depth + 1,
                correlation_id=ev.correlation_id,
            )
        except (EngineError, bus.EventError) as exc:
            return "refused", getattr(exc, "code", "invalid_event"), None
        return "triggered", "", ex.id

    def create_subscription(
        self,
        *,
        name: str,
        event_type: str,
        workflow_id: str,
        version: int | None = None,
        filter: dict[str, Any] | None = None,
        inputs: dict[str, Any] | None = None,
        max_per_hour: int = 60,
        enabled: bool = True,
    ) -> dict[str, Any]:
        if not bus.subscribable(event_type):
            raise EngineError("event_type", f"{event_type} cannot be subscribed to", 422)
        if not 1 <= max_per_hour <= 600:
            raise EngineError("rate", "max_per_hour must be 1..600", 422)
        flt, inp = filter or {}, inputs or {}
        try:
            check_payload({"f": flt, "i": inp}, limit=8 * 1024, what="subscription")
            bus.resolve_event_ref(inp, {})
        except (PayloadError, bus.EventError) as exc:
            raise EngineError("invalid_subscription", str(exc), 422) from exc
        if sensitive_keys(inp):
            raise EngineError("secret_in_inputs", "inputs carry credential-like keys", 422)
        now = self.clock()
        with self.store.tx() as s:
            if s.get(DefinitionRow, workflow_id) is None:
                raise EngineError("unknown_workflow", f"no workflow {workflow_id}", 404)
            sub = SubscriptionRow(
                id="sub_" + uuid.uuid4().hex[:24],
                name=name[:120],
                event_type=event_type,
                filter=dumps(flt),
                workflow_id=workflow_id,
                version=version,
                inputs=dumps(inp),
                enabled=enabled,
                max_per_hour=max_per_hour,
                created_at=now,
                updated_at=now,
            )
            s.add(sub)
            return self._subscription_dict(sub)

    def set_subscription_enabled(self, sub_id: str, enabled: bool) -> dict[str, Any]:
        def run() -> dict[str, Any]:
            with self.store.tx() as s:
                sub = s.get(SubscriptionRow, sub_id)
                if sub is None:
                    raise EngineError("unknown_subscription", f"no subscription {sub_id}", 404)
                sub.enabled = enabled
                sub.updated_at = self.clock()
                return self._subscription_dict(sub)

        return dict(self._retry(run))

    def list_subscriptions(self) -> list[dict[str, Any]]:
        with self.store.tx() as s:
            return [
                self._subscription_dict(x)
                for x in s.scalars(select(SubscriptionRow).order_by(SubscriptionRow.id)).all()
            ]

    @staticmethod
    def _subscription_dict(sub: SubscriptionRow) -> dict[str, Any]:
        return {
            "id": sub.id,
            "name": sub.name,
            "event_type": sub.event_type,
            "filter": loads(sub.filter),
            "workflow_id": sub.workflow_id,
            "version": sub.version,
            "inputs": loads(sub.inputs),
            "enabled": sub.enabled,
            "max_per_hour": sub.max_per_hour,
            "created_at": sub.created_at,
        }

    # --------------------------------------------------------------- workers
    def register_worker(
        self, worker_id: str, hostname: str, pid: int, concurrency: int, mode: str, version: str
    ) -> None:
        now = self.clock()
        with self.store.tx() as s:
            row = s.get(WorkerRow, worker_id)
            if row is None:
                s.add(
                    WorkerRow(
                        id=worker_id,
                        hostname=hostname[:120],
                        pid=pid,
                        status="active",
                        concurrency=concurrency,
                        queue_mode=mode,
                        version=version[:32],
                        started_at=now,
                        heartbeat_at=now,
                    )
                )
            else:
                row.status, row.heartbeat_at, row.queue_mode = "active", now, mode

    def heartbeat(self, worker_id: str, active: int, mode: str) -> None:
        now = self.clock()
        with self.store.tx() as s:
            s.execute(
                update(WorkerRow)
                .where(WorkerRow.id == worker_id)
                .values(heartbeat_at=now, status="active", queue_mode=mode)
            )
            s.add(HeartbeatRow(worker_id=worker_id, at=now, active_steps=active, queue_mode=mode))

    def stop_worker(self, worker_id: str) -> None:
        with self.store.tx() as s:
            s.execute(
                update(WorkerRow)
                .where(WorkerRow.id == worker_id)
                .values(status="stopped", stopped_at=self.clock())
            )

    def system_status(self) -> dict[str, Any]:
        now = self.clock()
        with self.store.tx() as s:
            workers = s.scalars(select(WorkerRow).order_by(WorkerRow.heartbeat_at.desc()).limit(50))
            by_status = dict(
                s.execute(
                    select(ExecutionRow.status, func.count(ExecutionRow.id)).group_by(
                        ExecutionRow.status
                    )
                ).all()
            )
            backlog = s.scalar(
                select(func.count(OutboxRow.id)).where(OutboxRow.published_at.is_(None))
            )
            dead = s.scalar(
                select(func.count(DeadLetterRow.id)).where(DeadLetterRow.resolved_at.is_(None))
            )
            pending = s.scalar(
                select(func.count(ApprovalRow.id)).where(ApprovalRow.status == "pending")
            )
            worker_list = [
                {
                    "id": w.id,
                    "hostname": w.hostname,
                    "status": w.status,
                    "queue_mode": w.queue_mode,
                    "concurrency": w.concurrency,
                    "heartbeat_age_s": round(now - w.heartbeat_at, 1),
                    "version": w.version,
                }
                for w in workers
            ]
        live = [w for w in worker_list if w["status"] == "active"]
        return {
            "workers": worker_list,
            "active_workers": len(live),
            "executions_by_status": {str(k): int(v) for k, v in by_status.items()},
            "outbox_backlog": int(backlog or 0),
            "dead_letters_open": int(dead or 0),
            "approvals_pending": int(pending or 0),
            "note": None
            if live
            else "no worker heartbeat: executions stay queued until a "
            "worker runs (python -m app.workers.main)",
        }

    # ------------------------------------------------------------- read side
    def execution(self, execution_id: str) -> dict[str, Any]:
        with self.store.tx() as s:
            ex = self._require(s, execution_id)
            steps = s.scalars(select(StepRow).where(StepRow.execution_id == ex.id)).all()
            counts: dict[str, int] = {}
            for r in steps:
                counts[r.status] = counts.get(r.status, 0) + 1
            return {**self._execution_dict(ex), "step_counts": counts}

    @staticmethod
    def _execution_dict(ex: ExecutionRow) -> dict[str, Any]:
        return {
            "id": ex.id,
            "workflow_id": ex.workflow_id,
            "version": ex.version,
            "content_hash": ex.content_hash,
            "status": ex.status,
            "inputs": loads(ex.inputs),
            "outputs": loads(ex.outputs),
            "error": loads(ex.error),
            "correlation_id": ex.correlation_id,
            "trigger": ex.trigger,
            "trigger_ref": ex.trigger_ref,
            "parent_execution_id": ex.parent_execution_id,
            "depth": ex.depth,
            "created_at": ex.created_at,
            "started_at": ex.started_at,
            "finished_at": ex.finished_at,
            "deadline_at": ex.deadline_at,
            "updated_at": ex.updated_at,
        }

    def list_executions(
        self,
        workflow_id: str | None = None,
        status: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[dict[str, Any]]:
        with self.store.tx() as s:
            q = select(ExecutionRow).order_by(ExecutionRow.created_at.desc()).offset(offset)
            q = q.limit(limit)
            if workflow_id:
                q = q.where(ExecutionRow.workflow_id == workflow_id)
            if status:
                q = q.where(ExecutionRow.status == status)
            return [self._execution_dict(e) for e in s.scalars(q).all()]

    def steps(self, execution_id: str) -> list[dict[str, Any]]:
        with self.store.tx() as s:
            ex = self._require(s, execution_id)
            spec = self._load_spec(s, ex.workflow_id, ex.version)
            assert spec is not None
            order = {sd.id: i for i, sd in enumerate(spec.steps)}
            rows = s.scalars(select(StepRow).where(StepRow.execution_id == ex.id)).all()
            attempts = s.scalars(
                select(AttemptRow).where(AttemptRow.execution_id == ex.id).order_by(AttemptRow.id)
            ).all()
            out = []
            for r in sorted(rows, key=lambda x: order.get(x.step_id, 0)):
                out.append(
                    {
                        "step_id": r.step_id,
                        "type": r.step_type,
                        "status": r.status,
                        "attempt": r.attempt,
                        "polls": r.polls,
                        "output": loads(r.output),
                        "error": loads(r.error),
                        "external_ref": loads(r.external_ref),
                        "outcome_uncertain": r.outcome_uncertain,
                        "approval_id": r.approval_id,
                        "child_execution_id": r.child_execution_id,
                        "lease_owner": r.lease_owner,
                        "available_at": r.available_at,
                        "started_at": r.started_at,
                        "finished_at": r.finished_at,
                        "attempts": [
                            {
                                "attempt": a.attempt,
                                "kind": a.kind,
                                "status": a.status,
                                "started_at": a.started_at,
                                "finished_at": a.finished_at,
                                "duration_ms": a.duration_ms,
                                "error_category": a.error_category,
                                "error": a.error,
                                "worker_id": a.worker_id,
                            }
                            for a in attempts
                            if a.step_row == r.id
                        ],
                    }
                )
            return out

    def transitions(self, execution_id: str, limit: int = 1000) -> list[dict[str, Any]]:
        with self.store.tx() as s:
            self._require(s, execution_id)
            rows = s.scalars(
                select(TransitionRow)
                .where(TransitionRow.execution_id == execution_id)
                .order_by(TransitionRow.id)
                .limit(limit)
            ).all()
            return [self._transition_dict(t) for t in rows]

    @staticmethod
    def _transition_dict(t: TransitionRow) -> dict[str, Any]:
        return {
            "execution_id": t.execution_id,
            "step_id": t.step_id,
            "kind": t.kind,
            "previous": t.old,
            "new": t.new,
            "timestamp": t.at,
            "reason": t.reason,
            "worker_id": t.worker_id,
            "correlation_id": t.correlation_id,
            "attempt": t.attempt,
        }

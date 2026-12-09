"""Workflow schedules: once, interval and cron.

Any number of schedulers may tick at once. A firing is claimed by inserting
``(schedule_id, due_at)`` into ``wf_schedule_runs``, which is unique, and the
execution it starts has the idempotency key ``schedule:<id>:<due>``; a second
scheduler that reaches the same due time gets an integrity error and moves on.

These schedules start workflows. The Phase 09 research scan schedules stay
in the intelligence orchestrator; a workflow that needs a scan calls the
``intelligence.scan`` task instead of copying that schedule.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from ai.workflows import cron
from ai.workflows.context import PayloadError, check_payload, sensitive_keys
from ai.workflows.contracts import check_fields
from ai.workflows.engine import EngineError, WorkflowEngine
from ai.workflows.storage import ScheduleRow, ScheduleRunRow, dumps, loads

KINDS = ("once", "interval", "cron")
MISSED = ("skip", "run_once")
MIN_INTERVAL_S = 60.0
# A firing later than this is "missed" and follows the missed-run policy.
GRACE_S = 120.0


def _dt(ts: float) -> datetime:
    return datetime.fromtimestamp(ts, tz=timezone.utc)


def next_fire(row: ScheduleRow, after: float) -> float | None:
    """First fire time strictly after ``after`` inside the schedule bounds."""
    floor = after
    if row.start_at is not None and row.start_at > after:
        floor = row.start_at - 1e-6
    nxt: float | None
    if row.kind == "once":
        nxt = row.run_at if row.run_at is not None and row.run_at > floor else None
    elif row.kind == "interval":
        assert row.interval_s is not None
        anchor = row.start_at if row.start_at is not None else row.created_at
        nxt = cron.next_interval(_dt(anchor), row.interval_s, _dt(floor)).timestamp()
    else:
        assert row.cron is not None
        found = cron.next_after(cron.parse(row.cron), _dt(floor), row.timezone)
        nxt = found.timestamp() if found is not None else None
    if nxt is not None and row.end_at is not None and nxt > row.end_at:
        return None
    return nxt


class Scheduler:
    def __init__(self, engine: WorkflowEngine) -> None:
        self.engine = engine
        self.store = engine.store
        self.clock = engine.clock

    def create(
        self,
        *,
        name: str,
        workflow_id: str,
        kind: str,
        version: int | None = None,
        cron_expr: str | None = None,
        interval_s: float | None = None,
        run_at: float | None = None,
        timezone_name: str = "UTC",
        start_at: float | None = None,
        end_at: float | None = None,
        missed_policy: str = "skip",
        inputs: dict[str, Any] | None = None,
        enabled: bool = True,
    ) -> dict[str, Any]:
        if kind not in KINDS:
            raise EngineError("bad_schedule", f"kind must be one of {KINDS}", 422)
        if missed_policy not in MISSED:
            raise EngineError("bad_schedule", f"missed_policy must be one of {MISSED}", 422)
        try:
            cron.zone(timezone_name)
            if kind == "cron":
                if not cron_expr:
                    raise EngineError("bad_schedule", "a cron schedule needs cron", 422)
                cron.parse(cron_expr)
            elif kind == "interval":
                if interval_s is None or interval_s < MIN_INTERVAL_S:
                    raise EngineError(
                        "bad_schedule", f"interval_s must be at least {MIN_INTERVAL_S:g}", 422
                    )
            elif run_at is None:
                raise EngineError("bad_schedule", "a once schedule needs run_at", 422)
        except cron.CronError as exc:
            raise EngineError("bad_schedule", str(exc), 422) from exc
        if start_at is not None and end_at is not None and end_at <= start_at:
            raise EngineError("bad_schedule", "end_at must be after start_at", 422)
        now = self.clock()
        with self.store.tx() as s:
            spec = self.engine._load_spec(s, workflow_id, version)
            if spec is None:
                raise EngineError("unknown_workflow", f"no workflow {workflow_id}", 404)
            try:
                clean = check_fields(spec.input_schema, inputs or {}, "inputs")
                check_payload(clean, limit=16 * 1024, what="schedule inputs")
            except (ValueError, PayloadError) as exc:
                raise EngineError("invalid_inputs", str(exc), 422) from exc
            if sensitive_keys(clean):
                raise EngineError("secret_in_inputs", "inputs carry credential-like keys", 422)
            row = ScheduleRow(
                id="sch_" + uuid.uuid4().hex[:24],
                name=name[:120],
                workflow_id=workflow_id,
                version=version,
                kind=kind,
                cron=cron_expr if kind == "cron" else None,
                interval_s=interval_s if kind == "interval" else None,
                run_at=run_at if kind == "once" else None,
                timezone=timezone_name,
                start_at=start_at,
                end_at=end_at,
                enabled=enabled,
                missed_policy=missed_policy,
                inputs=dumps(clean),
                created_at=now,
                updated_at=now,
            )
            row.next_run_at = next_fire(row, now) if enabled else None
            s.add(row)
            return self._dict(row)

    def set_enabled(self, schedule_id: str, enabled: bool) -> dict[str, Any]:
        def run() -> dict[str, Any]:
            with self.store.tx() as s:
                row = s.get(ScheduleRow, schedule_id)
                if row is None:
                    raise EngineError("unknown_schedule", f"no schedule {schedule_id}", 404)
                now = self.clock()
                row.enabled = enabled
                # Re-enabling starts from now: runs missed while disabled are not owed.
                row.next_run_at = next_fire(row, now) if enabled else None
                row.updated_at = now
                return self._dict(row)

        return dict(self.engine._retry(run))

    def get(self, schedule_id: str) -> dict[str, Any]:
        with self.store.tx() as s:
            row = s.get(ScheduleRow, schedule_id)
            if row is None:
                raise EngineError("unknown_schedule", f"no schedule {schedule_id}", 404)
            out = self._dict(row)
            runs = s.scalars(
                select(ScheduleRunRow)
                .where(ScheduleRunRow.schedule_id == schedule_id)
                .order_by(ScheduleRunRow.due_at.desc())
                .limit(50)
            ).all()
            out["history"] = [
                {
                    "due_at": r.due_at,
                    "fired_at": r.fired_at,
                    "status": r.status,
                    "execution_id": r.execution_id,
                    "scheduler_id": r.scheduler_id,
                    "note": r.note,
                }
                for r in runs
            ]
            return out

    def list(self) -> list[dict[str, Any]]:
        with self.store.tx() as s:
            return [self._dict(r) for r in s.scalars(select(ScheduleRow).order_by(ScheduleRow.id))]

    @staticmethod
    def _dict(row: ScheduleRow) -> dict[str, Any]:
        return {
            "id": row.id,
            "name": row.name,
            "workflow_id": row.workflow_id,
            "version": row.version,
            "kind": row.kind,
            "cron": row.cron,
            "interval_s": row.interval_s,
            "run_at": row.run_at,
            "timezone": row.timezone,
            "start_at": row.start_at,
            "end_at": row.end_at,
            "enabled": row.enabled,
            "missed_policy": row.missed_policy,
            "inputs": loads(row.inputs),
            "next_run_at": row.next_run_at,
            "last_run_at": row.last_run_at,
            "last_execution_id": row.last_execution_id,
        }

    def tick(self, scheduler_id: str, limit: int = 50) -> dict[str, int]:
        now = self.clock()
        stats = {"fired": 0, "missed": 0, "duplicate": 0, "failed": 0}
        with self.store.tx() as s:
            due = s.scalars(
                select(ScheduleRow.id)
                .where(ScheduleRow.enabled.is_(True), ScheduleRow.next_run_at <= now)
                .order_by(ScheduleRow.next_run_at)
                .limit(limit)
            ).all()
        for sid in due:
            try:
                outcome = self.engine._retry(lambda x=sid: self._fire(x, scheduler_id), attempts=3)
            except IntegrityError:
                outcome = "duplicate"
            except EngineError:
                outcome = "duplicate"
            if outcome in stats:
                stats[outcome] += 1
        return stats

    def _fire(self, schedule_id: str, scheduler_id: str) -> str | None:
        with self.store.tx() as s:
            row = s.get(ScheduleRow, schedule_id)
            now = self.clock()
            if row is None or not row.enabled or row.next_run_at is None or row.next_run_at > now:
                return None
            due = row.next_run_at
            late = now - due > GRACE_S
            missed = late and row.missed_policy == "skip"
            run = ScheduleRunRow(
                schedule_id=row.id,
                due_at=due,
                fired_at=now,
                status="missed" if missed else "fired",
                scheduler_id=scheduler_id[:80],
                note=f"late by {now - due:.0f}s" if late else "",
            )
            s.add(run)
            s.flush()  # the unique (schedule_id, due_at) claim
            result = "missed"
            if not missed:
                try:
                    ex, _ = self.engine._start_in(
                        s,
                        row.workflow_id,
                        loads(row.inputs) or {},
                        version=row.version,
                        key=f"schedule:{row.id}:{due:.3f}",
                        trigger="schedule",
                        trigger_ref=row.id,
                        actor=f"scheduler:{scheduler_id}",
                    )
                    run.execution_id = ex.id
                    row.last_execution_id = ex.id
                    result = "fired"
                except EngineError as exc:
                    run.status = "failed"
                    run.note = f"{exc.code}: {exc.message}"[:200]
                    result = "failed"
            row.last_run_at = now
            # Late runs collapse into at most one firing: the next time is
            # computed from now, not from the missed due time.
            row.next_run_at = next_fire(row, max(now, due))
            row.updated_at = now
            return result

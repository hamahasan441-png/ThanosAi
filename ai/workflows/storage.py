"""Workflow persistence. The database is the authority for every state.

Timestamps are epoch seconds (float) and structured fields are JSON text,
the same conventions as the research stores. Mutable rows carry
``row_version`` as SQLAlchemy's version counter: every UPDATE is a
compare-and-swap, and a concurrent writer gets ``StaleDataError`` instead of
overwriting. Transitions and events are append-only.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from sqlalchemy import (
    Boolean,
    Float,
    Integer,
    String,
    Text,
    UniqueConstraint,
    create_engine,
    event,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, declared_attr, mapped_column

from ai.core.schema_upgrade import create_and_upgrade


class StoreError(ValueError):
    pass


class WorkflowBase(DeclarativeBase):
    pass


class Versioned:
    """Optimistic concurrency: SQLAlchemy adds ``WHERE row_version = ?`` to
    every UPDATE and raises ``StaleDataError`` when another writer won."""

    row_version: Mapped[int] = mapped_column(Integer, nullable=False)

    @declared_attr.directive
    def __mapper_args__(cls) -> dict[str, Any]:
        return {"version_id_col": cls.__table__.c.row_version}


class DefinitionRow(WorkflowBase, Versioned):
    __tablename__ = "wf_definitions"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    description: Mapped[str] = mapped_column(Text, default="")
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    latest_version: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[float] = mapped_column(Float)
    updated_at: Mapped[float] = mapped_column(Float)


class VersionRow(WorkflowBase):
    __tablename__ = "wf_versions"
    __table_args__ = (UniqueConstraint("workflow_id", "version", name="uq_wf_versions_version"),)
    id: Mapped[str] = mapped_column(String(80), primary_key=True)
    workflow_id: Mapped[str] = mapped_column(String(64), index=True)
    version: Mapped[int] = mapped_column(Integer)
    content_hash: Mapped[str] = mapped_column(String(64), index=True)
    spec: Mapped[str] = mapped_column(Text)
    created_by: Mapped[str] = mapped_column(String(120))
    created_at: Mapped[float] = mapped_column(Float)


class ExecutionRow(WorkflowBase, Versioned):
    __tablename__ = "wf_executions"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    workflow_id: Mapped[str] = mapped_column(String(64), index=True)
    version: Mapped[int] = mapped_column(Integer)
    content_hash: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(24), index=True)
    inputs: Mapped[str] = mapped_column(Text)
    outputs: Mapped[str | None] = mapped_column(Text, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    correlation_id: Mapped[str] = mapped_column(String(64), index=True)
    idempotency_key: Mapped[str | None] = mapped_column(String(200), index=True, nullable=True)
    trigger: Mapped[str] = mapped_column(String(16))
    trigger_ref: Mapped[str] = mapped_column(String(200), default="")
    parent_execution_id: Mapped[str | None] = mapped_column(String(32), index=True, nullable=True)
    parent_step_id: Mapped[str | None] = mapped_column(String(48), nullable=True)
    depth: Mapped[int] = mapped_column(Integer, default=0)
    chain_depth: Mapped[int] = mapped_column(Integer, default=0)
    advance_count: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[float] = mapped_column(Float, index=True)
    started_at: Mapped[float | None] = mapped_column(Float, nullable=True)
    finished_at: Mapped[float | None] = mapped_column(Float, nullable=True)
    deadline_at: Mapped[float] = mapped_column(Float)
    updated_at: Mapped[float] = mapped_column(Float, index=True)


class StepRow(WorkflowBase, Versioned):
    __tablename__ = "wf_step_executions"
    id: Mapped[str] = mapped_column(String(84), primary_key=True)
    execution_id: Mapped[str] = mapped_column(String(32), index=True)
    step_id: Mapped[str] = mapped_column(String(48))
    step_type: Mapped[str] = mapped_column(String(16))
    status: Mapped[str] = mapped_column(String(24), index=True)
    attempt: Mapped[int] = mapped_column(Integer, default=0)
    polls: Mapped[int] = mapped_column(Integer, default=0)
    output: Mapped[str | None] = mapped_column(Text, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    external_ref: Mapped[str | None] = mapped_column(Text, nullable=True)
    outcome_uncertain: Mapped[bool] = mapped_column(Boolean, default=False)
    available_at: Mapped[float | None] = mapped_column(Float, index=True, nullable=True)
    lease_owner: Mapped[str | None] = mapped_column(String(80), nullable=True)
    lease_expires_at: Mapped[float | None] = mapped_column(Float, index=True, nullable=True)
    approval_id: Mapped[str | None] = mapped_column(String(40), nullable=True)
    child_execution_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    started_at: Mapped[float | None] = mapped_column(Float, nullable=True)
    finished_at: Mapped[float | None] = mapped_column(Float, nullable=True)
    updated_at: Mapped[float] = mapped_column(Float, index=True)


class TransitionRow(WorkflowBase):
    __tablename__ = "wf_transitions"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    execution_id: Mapped[str] = mapped_column(String(32), index=True)
    step_id: Mapped[str | None] = mapped_column(String(48), nullable=True)
    kind: Mapped[str] = mapped_column(String(8))
    old: Mapped[str] = mapped_column(String(24))
    new: Mapped[str] = mapped_column(String(24))
    at: Mapped[float] = mapped_column(Float)
    reason: Mapped[str] = mapped_column(String(400))
    worker_id: Mapped[str] = mapped_column(String(80))
    correlation_id: Mapped[str] = mapped_column(String(64))
    attempt: Mapped[int] = mapped_column(Integer, default=0)


class AttemptRow(WorkflowBase):
    __tablename__ = "wf_attempts"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    execution_id: Mapped[str] = mapped_column(String(32), index=True)
    step_row: Mapped[str] = mapped_column(String(84), index=True)
    step_id: Mapped[str] = mapped_column(String(48))
    attempt: Mapped[int] = mapped_column(Integer)
    kind: Mapped[str] = mapped_column(String(8))  # run | poll
    status: Mapped[str] = mapped_column(String(16))
    started_at: Mapped[float] = mapped_column(Float)
    finished_at: Mapped[float | None] = mapped_column(Float, nullable=True)
    duration_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    error_category: Mapped[str | None] = mapped_column(String(32), nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    worker_id: Mapped[str] = mapped_column(String(80))
    idempotency_key: Mapped[str] = mapped_column(String(200))


class ScheduleRow(WorkflowBase, Versioned):
    __tablename__ = "wf_schedules"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    workflow_id: Mapped[str] = mapped_column(String(64), index=True)
    version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    kind: Mapped[str] = mapped_column(String(10))
    cron: Mapped[str | None] = mapped_column(String(120), nullable=True)
    interval_s: Mapped[float | None] = mapped_column(Float, nullable=True)
    run_at: Mapped[float | None] = mapped_column(Float, nullable=True)
    timezone: Mapped[str] = mapped_column(String(64))
    start_at: Mapped[float | None] = mapped_column(Float, nullable=True)
    end_at: Mapped[float | None] = mapped_column(Float, nullable=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    missed_policy: Mapped[str] = mapped_column(String(12))
    inputs: Mapped[str] = mapped_column(Text)
    next_run_at: Mapped[float | None] = mapped_column(Float, index=True, nullable=True)
    last_run_at: Mapped[float | None] = mapped_column(Float, nullable=True)
    last_execution_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    created_at: Mapped[float] = mapped_column(Float)
    updated_at: Mapped[float] = mapped_column(Float)


class ScheduleRunRow(WorkflowBase):
    __tablename__ = "wf_schedule_runs"
    __table_args__ = (UniqueConstraint("schedule_id", "due_at", name="uq_wf_schedule_runs_due"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    schedule_id: Mapped[str] = mapped_column(String(32), index=True)
    due_at: Mapped[float] = mapped_column(Float)
    fired_at: Mapped[float] = mapped_column(Float)
    status: Mapped[str] = mapped_column(String(12))
    execution_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    scheduler_id: Mapped[str] = mapped_column(String(80))
    note: Mapped[str] = mapped_column(String(200), default="")


class ApprovalRow(WorkflowBase, Versioned):
    __tablename__ = "wf_approvals"
    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    execution_id: Mapped[str] = mapped_column(String(32), index=True)
    step_id: Mapped[str] = mapped_column(String(48))
    step_row: Mapped[str] = mapped_column(String(84))
    attempt: Mapped[int] = mapped_column(Integer)
    action: Mapped[str] = mapped_column(String(200))
    action_hash: Mapped[str] = mapped_column(String(64))
    content_hash: Mapped[str] = mapped_column(String(64))
    reason: Mapped[str] = mapped_column(Text)
    risk: Mapped[str] = mapped_column(String(8))
    status: Mapped[str] = mapped_column(String(12), index=True)
    requested_at: Mapped[float] = mapped_column(Float)
    expires_at: Mapped[float] = mapped_column(Float, index=True)
    decided_at: Mapped[float | None] = mapped_column(Float, nullable=True)
    approver_ref: Mapped[str | None] = mapped_column(String(160), nullable=True)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)


class WorkerRow(WorkflowBase):
    __tablename__ = "wf_workers"
    id: Mapped[str] = mapped_column(String(80), primary_key=True)
    hostname: Mapped[str] = mapped_column(String(120))
    pid: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(12), index=True)
    concurrency: Mapped[int] = mapped_column(Integer)
    queue_mode: Mapped[str] = mapped_column(String(12))
    version: Mapped[str] = mapped_column(String(32))
    started_at: Mapped[float] = mapped_column(Float)
    heartbeat_at: Mapped[float] = mapped_column(Float, index=True)
    stopped_at: Mapped[float | None] = mapped_column(Float, nullable=True)


class HeartbeatRow(WorkflowBase):
    __tablename__ = "wf_heartbeats"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    worker_id: Mapped[str] = mapped_column(String(80), index=True)
    at: Mapped[float] = mapped_column(Float, index=True)
    active_steps: Mapped[int] = mapped_column(Integer)
    queue_mode: Mapped[str] = mapped_column(String(12))


class OutboxRow(WorkflowBase):
    __tablename__ = "wf_outbox"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    kind: Mapped[str] = mapped_column(String(12))  # advance | step | event
    ref: Mapped[str] = mapped_column(String(84))
    created_at: Mapped[float] = mapped_column(Float)
    published_at: Mapped[float | None] = mapped_column(Float, index=True, nullable=True)
    published_via: Mapped[str | None] = mapped_column(String(80), nullable=True)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    last_error: Mapped[str | None] = mapped_column(String(400), nullable=True)


class DeadLetterRow(WorkflowBase):
    __tablename__ = "wf_dead_letters"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    source: Mapped[str] = mapped_column(String(16))
    message_id: Mapped[str] = mapped_column(String(64))
    kind: Mapped[str] = mapped_column(String(12))
    ref: Mapped[str] = mapped_column(String(84), index=True)
    reason: Mapped[str] = mapped_column(String(400))
    deliveries: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[float] = mapped_column(Float, index=True)
    resolved_at: Mapped[float | None] = mapped_column(Float, nullable=True)
    resolution: Mapped[str | None] = mapped_column(String(200), nullable=True)


class IdempotencyRow(WorkflowBase):
    __tablename__ = "wf_idempotency"
    key: Mapped[str] = mapped_column(String(200), primary_key=True)
    scope: Mapped[str] = mapped_column(String(32))
    request_hash: Mapped[str] = mapped_column(String(64))
    result_ref: Mapped[str] = mapped_column(String(84))
    created_at: Mapped[float] = mapped_column(Float)
    expires_at: Mapped[float] = mapped_column(Float, index=True)


class EventRow(WorkflowBase):
    __tablename__ = "wf_events"
    id: Mapped[str] = mapped_column(String(96), primary_key=True)
    type: Mapped[str] = mapped_column(String(96), index=True)
    source: Mapped[str] = mapped_column(String(120))
    correlation_id: Mapped[str] = mapped_column(String(64), index=True)
    schema_version: Mapped[int] = mapped_column(Integer)
    payload: Mapped[str] = mapped_column(Text)
    occurred_at: Mapped[float] = mapped_column(Float, index=True)
    execution_id: Mapped[str | None] = mapped_column(String(32), index=True, nullable=True)
    chain_depth: Mapped[int] = mapped_column(Integer, default=0)


class SubscriptionRow(WorkflowBase, Versioned):
    __tablename__ = "wf_subscriptions"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    event_type: Mapped[str] = mapped_column(String(96), index=True)
    filter: Mapped[str] = mapped_column(Text)
    workflow_id: Mapped[str] = mapped_column(String(64))
    version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    inputs: Mapped[str] = mapped_column(Text)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    max_per_hour: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[float] = mapped_column(Float)
    updated_at: Mapped[float] = mapped_column(Float)


class DeliveryRow(WorkflowBase):
    __tablename__ = "wf_event_deliveries"
    __table_args__ = (
        UniqueConstraint("event_id", "subscription_id", name="uq_wf_event_deliveries_pair"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    event_id: Mapped[str] = mapped_column(String(96), index=True)
    subscription_id: Mapped[str] = mapped_column(String(32), index=True)
    status: Mapped[str] = mapped_column(String(12))
    execution_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    reason: Mapped[str] = mapped_column(String(200), default="")
    at: Mapped[float] = mapped_column(Float)


IMMUTABLE = (VersionRow, TransitionRow, EventRow)


def _refuse(mapper: Any, connection: Any, target: Any) -> None:
    raise StoreError(f"{type(target).__name__} records are append-only")


for _model in IMMUTABLE:
    event.listen(_model, "before_update", _refuse)
    event.listen(_model, "before_delete", _refuse)


def dumps(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def loads(text: str | None) -> Any:
    return None if text is None else json.loads(text)


class Store:
    def __init__(self, url: str, *, create: bool = True) -> None:
        connect: dict[str, Any] = {}
        if url.startswith("sqlite"):
            connect = {"check_same_thread": False, "timeout": 30}
        self.engine = create_engine(url, connect_args=connect, pool_pre_ping=True)
        self.dialect = self.engine.dialect.name
        if create:
            # SQLite and tests. A PostgreSQL deployment applies Alembic 0005.
            create_and_upgrade(self.engine, WorkflowBase.metadata)

    @contextmanager
    def tx(self) -> Iterator[Session]:
        with Session(self.engine, expire_on_commit=False) as session, session.begin():
            yield session

    def ping(self) -> bool:
        with self.engine.connect() as conn:
            conn.exec_driver_sql("SELECT 1")
        return True

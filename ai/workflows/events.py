"""Typed internal events.

Every event has an id, type, timestamp, source, correlation id, schema
version and a JSON payload. System event types have a fixed set of required
payload fields. Workflow definitions may only emit ``workflow.signal.*``.
"""

from __future__ import annotations

import fnmatch
import uuid
from typing import Any

from sqlalchemy.orm import Session

from ai.workflows.context import PayloadError, check_payload, sensitive_keys
from ai.workflows.storage import EventRow, OutboxRow, dumps, loads
from ai.workflows.validation import SIGNAL_EVENT

SCHEMA_VERSION = 1
MAX_EVENT_BYTES = 16 * 1024
# Subscriptions stop triggering once an event chain is this deep.
MAX_CHAIN_DEPTH = 3

EVENT_TYPES: dict[str, tuple[str, ...]] = {
    "workflow.created": ("workflow_id", "execution_id"),
    "workflow.started": ("workflow_id", "execution_id"),
    "workflow.completed": ("workflow_id", "execution_id"),
    "workflow.failed": ("workflow_id", "execution_id", "error"),
    "workflow.cancelled": ("workflow_id", "execution_id"),
    "approval.requested": ("approval_id", "execution_id", "step_id", "action", "risk"),
    "approval.approved": ("approval_id", "execution_id", "step_id"),
    "approval.rejected": ("approval_id", "execution_id", "step_id"),
    "agent.task.completed": ("run_id", "status"),
    "research.job.completed": ("job_id", "kind"),
    "research.job.failed": ("job_id", "kind", "error"),
    "engineering.review.completed": ("project_id", "verdict"),
    "quant.dataset.registered": ("acquisition_id", "dataset_id", "dataset_version"),
    "quant.experiment.completed": ("experiment_id", "run_id", "status"),
    # M19: a live feed registered a snapshot dataset version ("dataset_id@version").
    "quant.feed.snapshot": ("feed_id", "dataset"),
    "amqi.program.finished": ("program_id", "status", "studies"),
    "infinity.cycle.finished": ("cycle_id", "questions_run", "candidates"),
    "infinity.verification.finished": ("run_id", "report_id", "verdict"),
    "infinity.calibration.finished": ("run_id", "report_id", "outcome"),
    # Infinity M15: one strategy invention (Strategy DNA record and outcome).
    "infinity.strategy.finished": ("run_id", "dna_id", "outcome"),
    # Infinity M16: one sandbox gate of a self-improvement proposal.
    "infinity.improvement.finished": ("proposal_id", "evaluation_id", "status"),
    # Infinity M25: a research programme round changed (pre-registered, closed).
    "infinity.program.round": ("program_id", "round", "action"),
    "trading.paper.finished": ("account_id", "status"),
    "provider.unavailable": ("component", "reason"),
    "system.health.degraded": ("component", "reason"),
}


class EventError(ValueError):
    pass


def known_type(event_type: str) -> bool:
    return event_type in EVENT_TYPES or bool(SIGNAL_EVENT.match(event_type))


def subscribable(pattern: str) -> bool:
    """A subscription names one known type, or a ``workflow.signal.*`` glob."""
    if known_type(pattern):
        return True
    return pattern.startswith("workflow.signal.") and pattern.endswith("*") and "?" not in pattern


def matches(pattern: str, event_type: str) -> bool:
    return pattern == event_type or (
        pattern.endswith("*") and fnmatch.fnmatchcase(event_type, pattern)
    )


def check_event(event_type: str, payload: dict[str, Any]) -> None:
    if not known_type(event_type):
        raise EventError(f"unknown event type {event_type!r}")
    if not isinstance(payload, dict):
        raise EventError("event payload must be an object")
    missing = [k for k in EVENT_TYPES.get(event_type, ()) if k not in payload]
    if missing:
        raise EventError(f"{event_type} payload needs {missing}")
    if sensitive_keys(payload):
        raise EventError("event payload carries credential-like keys")
    try:
        check_payload(payload, limit=MAX_EVENT_BYTES, what="event payload")
    except PayloadError as exc:
        raise EventError(str(exc)) from exc


def publish(
    s: Session,
    event_type: str,
    payload: dict[str, Any],
    *,
    source: str,
    correlation_id: str,
    now: float,
    execution_id: str | None = None,
    chain_depth: int = 0,
    event_id: str | None = None,
) -> str:
    """Insert an event and its outbox row in the caller's transaction. A
    deterministic ``event_id`` makes a repeated publish a no-op."""
    check_event(event_type, payload)
    eid = event_id or "evt_" + uuid.uuid4().hex
    if event_id is not None and s.get(EventRow, eid) is not None:
        return eid
    s.add(
        EventRow(
            id=eid,
            type=event_type,
            source=source[:120],
            correlation_id=correlation_id[:64],
            schema_version=SCHEMA_VERSION,
            payload=dumps(payload),
            occurred_at=now,
            execution_id=execution_id,
            chain_depth=chain_depth,
        )
    )
    s.add(OutboxRow(kind="event", ref=eid, created_at=now, attempts=0))
    return eid


def event_dict(row: EventRow) -> dict[str, Any]:
    return {
        "id": row.id,
        "type": row.type,
        "timestamp": row.occurred_at,
        "source": row.source,
        "correlation_id": row.correlation_id,
        "schema_version": row.schema_version,
        "payload": loads(row.payload),
        "execution_id": row.execution_id,
        "chain_depth": row.chain_depth,
    }


def resolve_event_ref(value: Any, event: dict[str, Any]) -> Any:
    """Subscription input mappings read ``$event.<path>``; nothing else."""
    if isinstance(value, dict):
        return {k: resolve_event_ref(v, event) for k, v in value.items()}
    if isinstance(value, list):
        return [resolve_event_ref(v, event) for v in value]
    if isinstance(value, str) and value.startswith("$$"):
        return value[1:]
    if isinstance(value, str) and value.startswith("$event."):
        data: Any = event
        for part in value[len("$event.") :].split("."):
            data = data.get(part) if isinstance(data, dict) else None
        return data
    if isinstance(value, str) and value.startswith("$"):
        raise EventError(f"subscription inputs may only reference $event.*: {value!r}")
    return value


def filter_matches(flt: dict[str, Any], event: dict[str, Any]) -> bool:
    """Every filter key is a dotted path that must equal the given value."""
    for path, expected in flt.items():
        data: Any = event
        for part in path.split("."):
            data = data.get(part) if isinstance(data, dict) else None
        if data != expected:
            return False
    return True

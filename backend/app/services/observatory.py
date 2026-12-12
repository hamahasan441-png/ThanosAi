"""THANOS Infinity M17: the Live Cognition Observatory.

A read-only view over what the system really did, merged into one feed:

* workflow events (``wf_events``): runs finishing, approvals, signals;
* workflow transitions (``wf_transitions``): every run and step state change,
  with the worker that made it;
* knowledge records (``amqi_records``): agent sessions and contributions,
  debate rounds, provider executions, experiments, evidence and decisions.

Nothing here writes, starts or decides anything. Items carry only the fields
the list routes already show: a record's payload is never sent, so protected
holdout observations cannot leak through the feed. Event payloads and
transition reasons pass the redaction that guards logs and audit details.

The feed is a view, not the record of truth. A row is shown once it is
``SETTLE_S`` seconds old, so a transaction that commits a little after its
timestamp is still seen; a transaction that commits later than that can be
missed by the live view and is still in the canonical routes.
"""

from __future__ import annotations

import base64
import binascii
import json
import threading
import time
import uuid
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session

from ai.workflows.storage import EventRow, ExecutionRow, TransitionRow, WorkerRow, loads
from app.security.redaction import redact_obj, redact_text
from research.amqi_x.knowledge import RecordRow

# M25 adds "data" (feed snapshots and registered datasets) and "programs"
# (research programmes and their protocol events).
LANES = ("work", "agents", "experiments", "evidence", "decisions", "data", "programs")
SETTLE_S = 2.0
# A worker beats every 10 s; three missed beats and it is not called alive.
WORKER_ALIVE_S = 30.0
MAX_DETAIL_BYTES = 4096
MAX_CURSOR_CHARS = 512
ACTIVE_STATUSES = ("created", "queued", "running", "waiting", "waiting_approval", "retrying",
                   "paused", "recovery_required")

AGENT_KINDS = frozenset({"agent_session", "agent_contribution", "debate_round",
                         "provider_execution", "provider_evaluation"})
DECISION_KINDS = frozenset({"idea_decision", "improvement_decision", "research_proposal",
                            "holdout_registration", "holdout_invalidation",
                            "retirement_proposal"})
EVIDENCE_KINDS = frozenset({"equation", "information_relation", "finding", "rejected_finding",
                            "hypothesis", "verification_report", "verification_reproduction",
                            "validation_evidence", "contradiction", "causal", "cross_market",
                            "calibration_report", "holdout_access", "challenge"})


class ObservatoryError(ValueError):
    def __init__(self, code: str, message: str, status: int = 400) -> None:
        super().__init__(message)
        self.code = code
        self.status = status


PROGRAM_KINDS = frozenset({"research_program", "program_event"})


def record_lane(kind: str) -> str:
    if kind in PROGRAM_KINDS:
        return "programs"
    if kind in AGENT_KINDS:
        return "agents"
    if kind in DECISION_KINDS:
        return "decisions"
    if kind in EVIDENCE_KINDS:
        return "evidence"
    return "experiments"


def event_lane(event_type: str) -> str:
    if event_type.startswith("approval."):
        return "decisions"
    if event_type.startswith("agent."):
        return "agents"
    if event_type.startswith("infinity.program."):
        return "programs"
    if event_type.startswith(("quant.feed.", "quant.dataset.")):
        return "data"
    if event_type.startswith(("infinity.verification.", "infinity.calibration.")):
        return "evidence"
    if event_type.startswith(("infinity.cycle.", "infinity.strategy.", "infinity.improvement.",
                              "quant.experiment.", "research.job.", "amqi.")):
        return "experiments"
    return "work"


# --------------------------------------------------------------------- cursor
@dataclass
class Cursor:
    """Where each source was read up to: (timestamp, id) per source."""

    event: tuple[float, str] | None = None
    transition: tuple[float, int] | None = None
    record: tuple[float, str] | None = None

    def encode(self) -> str:
        raw = json.dumps({"e": self.event, "t": self.transition, "r": self.record},
                         separators=(",", ":"))
        return base64.urlsafe_b64encode(raw.encode()).decode().rstrip("=")

    @staticmethod
    def decode(text: str) -> Cursor:
        if not text or len(text) > MAX_CURSOR_CHARS:
            raise ObservatoryError("bad_cursor", "cursor is empty or too long")
        try:
            raw = base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))
            data = json.loads(raw)
        except (binascii.Error, ValueError, UnicodeDecodeError) as exc:
            raise ObservatoryError("bad_cursor", "cursor is not one this server issued") from exc
        if not isinstance(data, dict) or set(data) != {"e", "t", "r"}:
            raise ObservatoryError("bad_cursor", "cursor is not one this server issued")

        def pair(v: Any, kind: type) -> Any:
            if v is None:
                return None
            ok = (isinstance(v, list) and len(v) == 2 and isinstance(v[0], (int, float))
                  and not isinstance(v[0], bool) and isinstance(v[1], kind)
                  and not isinstance(v[1], bool))
            if not ok:
                raise ObservatoryError("bad_cursor", "cursor is not one this server issued")
            return (float(v[0]), v[1])

        return Cursor(pair(data["e"], str), pair(data["t"], int), pair(data["r"], str))


def _order(entry: tuple[str, Any, dict[str, Any]]) -> tuple[float, str]:
    """Time, then source. The sort is stable, so rows of one source at the
    same time keep the order the database returned them in, which is the
    order its cursor condition uses."""
    return (entry[2]["at"], entry[0])


def _advance(cur: Cursor, src: str, key: Any) -> None:
    if src == "e":
        cur.event = key
    elif src == "t":
        cur.transition = key
    else:
        cur.record = key


# ---------------------------------------------------------------- the service
@dataclass
class Observatory:
    """Reads the workflow store and the knowledge store; either may be absent."""

    workflow_store: Any = None  # ai.workflows storage with .tx()
    knowledge_engine: Any = None  # SQLAlchemy engine of the knowledge store
    clock: Callable[[], float] = time.time

    # ---- sources
    def _wf(self) -> Any:
        if self.workflow_store is None:
            raise ObservatoryError("not_configured", "workflow store not configured", 503)
        return self.workflow_store.tx()

    def sources(self, include_workflow: bool) -> dict[str, str]:
        wf = "not_configured" if self.workflow_store is None else (
            "ok" if include_workflow else "not_permitted")
        kn = "not_configured" if self.knowledge_engine is None else "ok"
        return {"workflows": wf, "knowledge": kn}

    # ---- items
    @staticmethod
    def _detail(value: Any) -> tuple[Any, bool]:
        clean = redact_obj(value)
        if len(json.dumps(clean, default=str)) > MAX_DETAIL_BYTES:
            return None, True
        return clean, False

    def _event_item(self, e: EventRow) -> dict[str, Any]:
        detail, cut = self._detail(loads(e.payload))
        return {
            "id": f"event:{e.id}",
            "source": "event",
            "lane": event_lane(e.type),
            "at": e.occurred_at,
            "title": e.type,
            "status": None,
            "ref": {"event_id": e.id, "execution_id": e.execution_id,
                    "correlation_id": e.correlation_id},
            "detail": detail,
            "detail_withheld": cut,
        }

    @staticmethod
    def _transition_item(t: TransitionRow, workflow_id: str | None) -> dict[str, Any]:
        what = t.step_id or "run"
        return {
            "id": f"transition:{t.id}",
            "source": "transition",
            "lane": "work",
            "at": t.at,
            "title": f"{workflow_id or 'workflow'} · {what}: {t.old} → {t.new}",
            "status": t.new,
            "ref": {"execution_id": t.execution_id, "step_id": t.step_id,
                    "workflow_id": workflow_id},
            "detail": {"kind": t.kind, "previous": t.old, "attempt": t.attempt,
                       "worker_id": t.worker_id, "reason": redact_text(t.reason or "")[:200]},
            "detail_withheld": False,
        }

    @staticmethod
    def _record_item(r: RecordRow) -> dict[str, Any]:
        return {
            "id": f"record:{r.id}",
            "source": "record",
            "lane": record_lane(r.kind),
            "at": r.created_at,
            "title": redact_text(r.title or "")[:300],
            "status": r.evidence_grade,
            "ref": {"record_id": r.id, "kind": r.kind},
            # Only list-route fields: the payload is never part of the feed.
            "detail": {"kind": r.kind, "instrument": r.instrument, "timeframe": r.timeframe,
                       "series": r.series},
            "detail_withheld": False,
        }

    # ---- reading one source after a cursor position
    def _events(self, after: tuple[float, str] | None, until: float, limit: int,
                newest: bool) -> list[tuple[tuple[float, str], dict[str, Any]]]:
        with self._wf() as s:
            q = select(EventRow).where(EventRow.occurred_at <= until)
            if after is not None:
                q = q.where(or_(EventRow.occurred_at > after[0],
                                and_(EventRow.occurred_at == after[0], EventRow.id > after[1])))
            order = ((EventRow.occurred_at.desc(), EventRow.id.desc()) if newest
                     else (EventRow.occurred_at, EventRow.id))
            rows = s.scalars(q.order_by(*order).limit(limit)).all()
            return [((e.occurred_at, e.id), self._event_item(e)) for e in rows]

    def _transitions(self, after: tuple[float, int] | None, until: float, limit: int,
                     newest: bool) -> list[tuple[tuple[float, int], dict[str, Any]]]:
        with self._wf() as s:
            q = (select(TransitionRow, ExecutionRow.workflow_id)
                 .join(ExecutionRow, ExecutionRow.id == TransitionRow.execution_id, isouter=True)
                 .where(TransitionRow.at <= until))
            if after is not None:
                q = q.where(or_(TransitionRow.at > after[0],
                                and_(TransitionRow.at == after[0], TransitionRow.id > after[1])))
            order = ((TransitionRow.at.desc(), TransitionRow.id.desc()) if newest
                     else (TransitionRow.at, TransitionRow.id))
            rows = s.execute(q.order_by(*order).limit(limit)).all()
            return [((t.at, t.id), self._transition_item(t, wid)) for t, wid in rows]

    def _records(self, after: tuple[float, str] | None, until: float, limit: int,
                 newest: bool) -> list[tuple[tuple[float, str], dict[str, Any]]]:
        with Session(self.knowledge_engine) as s:
            q = select(RecordRow).where(RecordRow.created_at <= until)
            if after is not None:
                q = q.where(or_(RecordRow.created_at > after[0],
                                and_(RecordRow.created_at == after[0], RecordRow.id > after[1])))
            order = ((RecordRow.created_at.desc(), RecordRow.id.desc()) if newest
                     else (RecordRow.created_at, RecordRow.id))
            rows = s.scalars(q.order_by(*order).limit(limit)).all()
            return [((r.created_at, r.id), self._record_item(r)) for r in rows]

    def _heads(self, include_workflow: bool, until: float) -> Cursor:
        """The newest settled position of every source: where a live tail starts."""
        c = Cursor()
        if include_workflow and self.workflow_store is not None:
            e = self._events(None, until, 1, newest=True)
            t = self._transitions(None, until, 1, newest=True)
            c.event = e[0][0] if e else (0.0, "")
            c.transition = t[0][0] if t else (0.0, 0)
        if self.knowledge_engine is not None:
            r = self._records(None, until, 1, newest=True)
            c.record = r[0][0] if r else (0.0, "")
        return c

    def feed(self, cursor: Cursor | None, *, include_workflow: bool, limit: int = 100,
             backfill: int = 50, lanes: Iterable[str] | None = None) -> dict[str, Any]:
        """Items after ``cursor`` in time order, each with the cursor that
        resumes after it. Without a cursor: the newest ``backfill`` items and
        a cursor at the head of every source."""
        wanted = set(lanes or LANES)
        bad = wanted - set(LANES)
        if bad:
            raise ObservatoryError("bad_lane", f"unknown lanes {sorted(bad)}; use {list(LANES)}")
        until = self.clock() - SETTLE_S
        limit = max(1, min(int(limit), 200))
        use_wf = include_workflow and self.workflow_store is not None
        use_kn = self.knowledge_engine is not None

        if cursor is None:
            # The newest n items. One more row per source than can be shown
            # gives each source a position just before the shown window, so
            # every shown item carries a cursor that resumes exactly after it.
            n = max(0, min(int(backfill), 200))
            merged: list[tuple[str, Any, dict[str, Any]]] = []
            # Each source is read newest first, then reversed into time order.
            if use_wf:
                merged += [("e", k, i) for k, i in self._events(None, until, n + 1, True)[::-1]]
                merged += [("t", k, i)
                           for k, i in self._transitions(None, until, n + 1, True)[::-1]]
            if use_kn:
                merged += [("r", k, i) for k, i in self._records(None, until, n + 1, True)[::-1]]
            merged.sort(key=_order)
            shown = [x for x, m in enumerate(merged) if m[2]["lane"] in wanted][-n:] if n else []
            start = shown[0] if shown else len(merged)
            cur = Cursor(
                (0.0, "") if use_wf else None,
                (0.0, 0) if use_wf else None,
                (0.0, "") if use_kn else None,
            )
            for src, key, _ in merged[:start]:
                _advance(cur, src, key)
            items = []
            keep = set(shown)
            for x in range(start, len(merged)):
                src, key, item = merged[x]
                _advance(cur, src, key)
                if x in keep:
                    items.append(dict(item, cursor=cur.encode()))
            return {"items": items, "cursor": cur.encode(), "server_time": self.clock(),
                    "settle_s": SETTLE_S, "sources": self.sources(include_workflow)}

        cur = Cursor(cursor.event, cursor.transition, cursor.record)
        if (use_wf and (cur.event is None or cur.transition is None)) or (
                use_kn and cur.record is None):
            # A source that was absent when the cursor was issued starts at
            # its head, not at the beginning of history.
            head = self._heads(include_workflow, until)
            cur.event = cur.event if cur.event is not None else head.event
            cur.transition = cur.transition if cur.transition is not None else head.transition
            cur.record = cur.record if cur.record is not None else head.record
        merged = []
        if use_wf:
            merged += [("e", k, i) for k, i in self._events(cur.event, until, limit, False)]
            merged += [("t", k, i) for k, i in
                       self._transitions(cur.transition, until, limit, False)]
        if use_kn:
            merged += [("r", k, i) for k, i in self._records(cur.record, until, limit, False)]
        merged.sort(key=_order)
        items = []
        for src, key, item in merged[:limit]:
            _advance(cur, src, key)
            if item["lane"] in wanted:
                items.append(dict(item, cursor=cur.encode()))
        return {"items": items, "cursor": cur.encode(), "server_time": self.clock(),
                "settle_s": SETTLE_S, "sources": self.sources(include_workflow),
                "more": len(merged) > limit}

    # ---- snapshot
    def snapshot(self, *, include_workflow: bool) -> dict[str, Any]:
        now = self.clock()
        out: dict[str, Any] = {
            "server_time": now,
            "sources": self.sources(include_workflow),
            "live_trading": "disabled",
            "workers": [],
            "alive_workers": 0,
            "executions_by_status": {},
            "active_runs": [],
            "knowledge": None,
        }
        if include_workflow and self.workflow_store is not None:
            with self._wf() as s:
                workers = s.scalars(
                    select(WorkerRow).order_by(WorkerRow.heartbeat_at.desc()).limit(20)).all()
                out["workers"] = [
                    {"id": w.id, "hostname": w.hostname, "status": w.status,
                     "queue_mode": w.queue_mode, "concurrency": w.concurrency,
                     "heartbeat_age_s": round(now - w.heartbeat_at, 1),
                     "alive": w.status == "active" and now - w.heartbeat_at <= WORKER_ALIVE_S}
                    for w in workers
                ]
                out["alive_workers"] = sum(1 for w in out["workers"] if w["alive"])
                out["executions_by_status"] = {
                    str(k): int(v) for k, v in s.execute(
                        select(ExecutionRow.status, func.count(ExecutionRow.id))
                        .group_by(ExecutionRow.status)).all()}
                runs = s.scalars(
                    select(ExecutionRow).where(ExecutionRow.status.in_(ACTIVE_STATUSES))
                    .order_by(ExecutionRow.updated_at.desc()).limit(20)).all()
                out["active_runs"] = [
                    {"execution_id": r.id, "workflow_id": r.workflow_id, "status": r.status,
                     "started_at": r.started_at, "updated_at": r.updated_at,
                     "age_s": round(now - (r.started_at or r.created_at), 1)}
                    for r in runs
                ]
        if self.knowledge_engine is not None:
            with Session(self.knowledge_engine) as s:
                rows = s.execute(
                    select(RecordRow.kind, func.count(RecordRow.id))
                    .where(RecordRow.created_at > now - 3600).group_by(RecordRow.kind)).all()
                latest = s.scalar(select(func.max(RecordRow.created_at)))
            lanes = dict.fromkeys(LANES, 0)
            for kind, n in rows:
                lanes[record_lane(str(kind))] += int(n)
            out["knowledge"] = {"records_last_hour": sum(lanes.values()),
                                "by_lane_last_hour": lanes,
                                "latest_record_age_s": None if latest is None
                                else round(now - latest, 1)}
        return out


# ------------------------------------------------------------ stream admission
@dataclass
class StreamGate:
    """Bounds open live streams, in total and per principal. A slot older
    than ``stale_s`` is reclaimed, so a stream whose cleanup never ran cannot
    hold a slot for ever."""

    total: int = 16
    per_principal: int = 2
    stale_s: float = 360.0
    clock: Callable[[], float] = time.monotonic
    _slots: dict[str, tuple[str, float]] = field(default_factory=dict)
    _lock: threading.Lock = field(default_factory=threading.Lock)

    def _prune(self) -> None:
        now = self.clock()
        for k in [k for k, (_, t) in self._slots.items() if now - t > self.stale_s]:
            del self._slots[k]

    def acquire(self, principal: str) -> str:
        with self._lock:
            self._prune()
            if len(self._slots) >= self.total:
                raise ObservatoryError("stream_limit", "too many live streams are open", 429)
            if sum(1 for p, _ in self._slots.values() if p == principal) >= self.per_principal:
                raise ObservatoryError(
                    "stream_limit",
                    f"at most {self.per_principal} live streams per principal", 429)
            slot = uuid.uuid4().hex
            self._slots[slot] = (principal, self.clock())
            return slot

    def release(self, slot: str) -> None:
        with self._lock:
            self._slots.pop(slot, None)

    def open(self) -> int:
        with self._lock:
            self._prune()
            return len(self._slots)


def sse(event: str, data: dict[str, Any], event_id: str | None = None) -> str:
    """One Server-Sent Events frame. JSON never contains a raw newline."""
    head = f"id: {event_id}\n" if event_id else ""
    return f"{head}event: {event}\ndata: {json.dumps(data, separators=(',', ':'), default=str)}\n\n"

"""Research memory for Phase 09, in the same database as Phase 08.

Findings are append-only, like the Phase 08 tables: the SQLAlchemy hooks
refuse updates and deletes, so a correction is a new row. Each row carries
its JSON record and a SHA-256 of that record so it can be verified later.
Only jobs and schedules are mutable, because they are operational state.

Lineage links run Observation -> Pattern -> Hypothesis -> Experiment ->
Finding -> Strategy. A strategy may not cite a pattern whose validation
status is unknown or below ``out_of_sample_validated``; ``link`` refuses it.
"""

from __future__ import annotations

import hashlib
import json
import time
from typing import Any

from sqlalchemy import Boolean, Float, Integer, String, Text, event, select
from sqlalchemy.orm import Mapped, Session, mapped_column

from research.discovery.store import (
    ResearchBase,
    ResearchStore,
    StoreError,
    _id,
    _j,
    _refuse,
)
from research.intelligence.validation import at_least

JOB_STATES = ("queued", "running", "paused", "completed", "failed", "cancelled")
JOB_TRANSITIONS = {
    "queued": {"running", "cancelled", "paused"},
    "running": {"paused", "completed", "failed", "cancelled", "queued"},
    "paused": {"queued", "cancelled"},
    "completed": set(),
    "failed": {"queued"},
    "cancelled": set(),
}
LINEAGE_EDGES = {
    ("pattern", "observation"),
    ("hypothesis", "observation"),
    ("hypothesis", "pattern"),
    ("experiment", "hypothesis"),
    ("experiment", "pattern"),
    ("finding", "experiment"),
    ("strategy", "finding"),
    ("strategy", "pattern"),
}
STRATEGY_MIN_PATTERN_LEVEL = "out_of_sample_validated"


def _hash(record: Any) -> str:
    return hashlib.sha256(_j(record).encode()).hexdigest()


class HypothesisRow(ResearchBase):
    __tablename__ = "research_hypotheses"
    hypothesis_id: Mapped[str] = mapped_column(String(40), primary_key=True)
    fingerprint: Mapped[str] = mapped_column(String(64), index=True)
    template: Mapped[str] = mapped_column(String(64))
    instrument: Mapped[str] = mapped_column(String(32), index=True)
    timeframe: Mapped[str] = mapped_column(String(8))
    statement: Mapped[str] = mapped_column(Text)
    record: Mapped[str] = mapped_column(Text)
    record_hash: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[float] = mapped_column(Float)


class HypothesisTestRow(ResearchBase):
    __tablename__ = "research_hypothesis_tests"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    hypothesis_id: Mapped[str] = mapped_column(String(40), index=True)
    dataset: Mapped[str] = mapped_column(String(160))
    data_end: Mapped[int] = mapped_column(Integer)
    outcome: Mapped[str] = mapped_column(String(32), index=True)
    retest_reason: Mapped[str] = mapped_column(String(64))
    record: Mapped[str] = mapped_column(Text)
    record_hash: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[float] = mapped_column(Float)


class PatternDnaRow(ResearchBase):
    __tablename__ = "research_pattern_dna"
    version_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    pattern_key: Mapped[str] = mapped_column(String(40), index=True)
    name: Mapped[str] = mapped_column(String(96))
    version: Mapped[str] = mapped_column(String(16))
    record: Mapped[str] = mapped_column(Text)
    record_hash: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[float] = mapped_column(Float)


class PatternEvaluationRow(ResearchBase):
    __tablename__ = "research_pattern_evaluations"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    pattern_key: Mapped[str] = mapped_column(String(40), index=True)
    instrument: Mapped[str] = mapped_column(String(32), index=True)
    timeframe: Mapped[str] = mapped_column(String(8))
    dataset: Mapped[str] = mapped_column(String(160))
    series: Mapped[str] = mapped_column(String(16))
    evidence_level: Mapped[str] = mapped_column(String(40), index=True)
    record: Mapped[str] = mapped_column(Text)
    record_hash: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[float] = mapped_column(Float)


class MarketProfileRow(ResearchBase):
    __tablename__ = "research_market_profiles"
    profile_version: Mapped[str] = mapped_column(String(40), primary_key=True)
    instrument: Mapped[str] = mapped_column(String(32), index=True)
    timeframe: Mapped[str] = mapped_column(String(8))
    dataset: Mapped[str] = mapped_column(String(160))
    series: Mapped[str] = mapped_column(String(16))
    record: Mapped[str] = mapped_column(Text)
    record_hash: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[float] = mapped_column(Float)


class RelationshipRow(ResearchBase):
    __tablename__ = "research_relationships"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    a: Mapped[str] = mapped_column(String(32), index=True)
    b: Mapped[str] = mapped_column(String(32), index=True)
    timeframe: Mapped[str] = mapped_column(String(8))
    relationship: Mapped[str] = mapped_column(String(40))
    period_end: Mapped[int] = mapped_column(Integer)
    revalidate_after: Mapped[int] = mapped_column(Integer)
    record: Mapped[str] = mapped_column(Text)
    record_hash: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[float] = mapped_column(Float)


class ChartEventRow(ResearchBase):
    __tablename__ = "research_chart_events"
    event_id: Mapped[str] = mapped_column(String(40), primary_key=True)
    name: Mapped[str] = mapped_column(String(64), index=True)
    family: Mapped[str] = mapped_column(String(32), index=True)
    instrument: Mapped[str] = mapped_column(String(32), index=True)
    timeframe: Mapped[str] = mapped_column(String(8))
    dataset: Mapped[str] = mapped_column(String(160), index=True)
    time: Mapped[int] = mapped_column(Integer)
    known_at: Mapped[int] = mapped_column(Integer)
    record: Mapped[str] = mapped_column(Text)
    created_at: Mapped[float] = mapped_column(Float)


class LineageRow(ResearchBase):
    __tablename__ = "research_lineage"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    child_kind: Mapped[str] = mapped_column(String(16), index=True)
    child_id: Mapped[str] = mapped_column(String(64), index=True)
    parent_kind: Mapped[str] = mapped_column(String(16))
    parent_id: Mapped[str] = mapped_column(String(64), index=True)
    relation: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[float] = mapped_column(Float)


class ReportRow(ResearchBase):
    __tablename__ = "research_reports"
    report_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    kind: Mapped[str] = mapped_column(String(32))
    subject: Mapped[str] = mapped_column(String(160), index=True)
    report_hash: Mapped[str] = mapped_column(String(64))
    record: Mapped[str] = mapped_column(Text)
    created_at: Mapped[float] = mapped_column(Float)


class ApprovalRow(ResearchBase):
    __tablename__ = "research_approvals"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    subject_kind: Mapped[str] = mapped_column(String(24))
    subject_id: Mapped[str] = mapped_column(String(64), index=True)
    decision: Mapped[str] = mapped_column(String(40))
    actor: Mapped[str] = mapped_column(String(64))
    reason: Mapped[str] = mapped_column(Text)
    created_at: Mapped[float] = mapped_column(Float)


class JobRow(ResearchBase):
    """Operational job state. Mutable by design."""

    __tablename__ = "research_jobs"
    job_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    kind: Mapped[str] = mapped_column(String(32), index=True)
    config_hash: Mapped[str] = mapped_column(String(64), index=True)
    config: Mapped[str] = mapped_column(Text)
    priority: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(16), index=True)
    stage: Mapped[str] = mapped_column(String(48))
    progress: Mapped[float] = mapped_column(Float)
    checkpoint: Mapped[str] = mapped_column(Text)
    result: Mapped[str] = mapped_column(Text)
    error: Mapped[str] = mapped_column(Text)
    resources: Mapped[str] = mapped_column(Text)
    requested_by: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[float] = mapped_column(Float)
    updated_at: Mapped[float] = mapped_column(Float)


class ScheduleRow(ResearchBase):
    """Recurring job definitions. Mutable by design."""

    __tablename__ = "research_schedules"
    schedule_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    name: Mapped[str] = mapped_column(String(96))
    kind: Mapped[str] = mapped_column(String(32))
    config: Mapped[str] = mapped_column(Text)
    interval_s: Mapped[int] = mapped_column(Integer)
    enabled: Mapped[bool] = mapped_column(Boolean)
    last_run: Mapped[float] = mapped_column(Float)
    next_run: Mapped[float] = mapped_column(Float)
    created_at: Mapped[float] = mapped_column(Float)


IMMUTABLE_09 = (
    HypothesisRow,
    HypothesisTestRow,
    PatternDnaRow,
    PatternEvaluationRow,
    MarketProfileRow,
    RelationshipRow,
    ChartEventRow,
    LineageRow,
    ReportRow,
    ApprovalRow,
)
for _model in IMMUTABLE_09:
    event.listen(_model, "before_update", _refuse)
    event.listen(_model, "before_delete", _refuse)


def _load(row: Any) -> dict[str, Any]:
    return json.loads(row.record)


class IntelligenceStore(ResearchStore):
    """Phase 08 store plus the Phase 09 tables (one database, one engine)."""

    # verification -------------------------------------------------------------
    def verify(self, table: str, key: str) -> bool:
        model = {m.__tablename__: m for m in IMMUTABLE_09}[table]
        with Session(self.engine) as s:
            row = s.get(model, key)
            if row is None or not hasattr(row, "record_hash"):
                return False
            return _hash(json.loads(row.record)) == row.record_hash

    # hypotheses -----------------------------------------------------------------
    def save_hypothesis(self, h: dict[str, Any]) -> bool:
        with Session(self.engine) as s:
            if s.get(HypothesisRow, h["hypothesis_id"]) is not None:
                return False
            s.add(
                HypothesisRow(
                    hypothesis_id=h["hypothesis_id"],
                    fingerprint=h["fingerprint"],
                    template=h["template"],
                    instrument=h["instrument"],
                    timeframe=h["timeframe"],
                    statement=h["statement"],
                    record=_j(h),
                    record_hash=_hash(h),
                    created_at=time.time(),
                )
            )
            s.commit()
        return True

    def record_hypothesis_test(self, hypothesis_id: str, result: dict[str, Any]) -> str:
        row = HypothesisTestRow(
            id=_id(),
            hypothesis_id=hypothesis_id,
            dataset=result["dataset"],
            data_end=int(result["data_end"]),
            outcome=result["outcome"],
            retest_reason=result.get("retest_reason") or "first_test",
            record=_j(result),
            record_hash=_hash(result),
            created_at=time.time(),
        )
        with Session(self.engine) as s:
            s.add(row)
            s.commit()
            return row.id

    def hypotheses(
        self, instrument: str | None = None, outcome: str | None = None, limit: int = 200
    ) -> list[dict[str, Any]]:
        with Session(self.engine) as s:
            q = select(HypothesisRow).order_by(HypothesisRow.created_at.desc()).limit(limit)
            if instrument:
                q = q.where(HypothesisRow.instrument == instrument)
            out = []
            for r in s.scalars(q):
                h = _load(r)
                tests = self.hypothesis_tests(r.hypothesis_id, session=s)
                h["tests"] = tests
                h["latest_outcome"] = tests[0]["outcome"] if tests else "untested"
                if outcome is None or h["latest_outcome"] == outcome:
                    out.append(h)
            return out

    def hypothesis_tests(
        self, hypothesis_id: str, session: Session | None = None
    ) -> list[dict[str, Any]]:
        def run(s: Session) -> list[dict[str, Any]]:
            q = (
                select(HypothesisTestRow)
                .where(HypothesisTestRow.hypothesis_id == hypothesis_id)
                .order_by(HypothesisTestRow.created_at.desc())
            )
            return [{"test_id": r.id, **_load(r)} for r in s.scalars(q)]

        if session is not None:
            return run(session)
        with Session(self.engine) as s:
            return run(s)

    def previous_tests(self, fingerprint: str) -> list[dict[str, Any]]:
        with Session(self.engine) as s:
            ids = [
                r.hypothesis_id
                for r in s.scalars(
                    select(HypothesisRow).where(HypothesisRow.fingerprint == fingerprint)
                )
            ]
            out = []
            for hid in ids:
                out.extend(self.hypothesis_tests(hid, session=s))
            return out

    # patterns -------------------------------------------------------------------
    def save_pattern_dna(self, dna: dict[str, Any]) -> bool:
        version = str(dna.get("version") or dna["algorithm_version"])
        vid = f"{dna['pattern_key']}:{version}"
        with Session(self.engine) as s:
            if s.get(PatternDnaRow, vid) is not None:
                return False
            s.add(
                PatternDnaRow(
                    version_id=vid,
                    pattern_key=dna["pattern_key"],
                    name=dna["name"][:96],
                    version=version,
                    record=_j(dna),
                    record_hash=_hash(dna),
                    created_at=time.time(),
                )
            )
            s.commit()
        return True

    def save_pattern_evaluation(self, pattern: dict[str, Any]) -> str:
        dna = pattern["dna"]
        self.save_pattern_dna(dna)
        row = PatternEvaluationRow(
            id=_id(),
            pattern_key=dna["pattern_key"],
            instrument=pattern["instrument"],
            timeframe=pattern["timeframe"],
            dataset=pattern["dataset"],
            series=pattern.get("series", "historical"),
            evidence_level=pattern["evidence_level"],
            record=_j(pattern),
            record_hash=_hash(pattern),
            created_at=time.time(),
        )
        with Session(self.engine) as s:
            s.add(row)
            s.commit()
            return row.id

    def pattern_evaluations(
        self,
        pattern_key: str | None = None,
        instrument: str | None = None,
        level: str | None = None,
        limit: int = 200,
    ) -> list[dict[str, Any]]:
        with Session(self.engine) as s:
            q = (
                select(PatternEvaluationRow)
                .order_by(PatternEvaluationRow.created_at.desc())
                .limit(limit)
            )
            if pattern_key:
                q = q.where(PatternEvaluationRow.pattern_key == pattern_key)
            if instrument:
                q = q.where(PatternEvaluationRow.instrument == instrument)
            if level:
                q = q.where(PatternEvaluationRow.evidence_level == level)
            return [{"evaluation_id": r.id, **_load(r)} for r in s.scalars(q)]

    def pattern_level(self, pattern_key: str) -> str:
        """Latest evidence level of a pattern, or ``unknown`` if never evaluated."""
        ev = self.pattern_evaluations(pattern_key=pattern_key, limit=1)
        return ev[0]["evidence_level"] if ev else "unknown"

    # profiles and relationships -----------------------------------------------
    def save_profile(self, profile: dict[str, Any]) -> bool:
        with Session(self.engine) as s:
            if s.get(MarketProfileRow, profile["profile_version"]) is not None:
                return False
            s.add(
                MarketProfileRow(
                    profile_version=profile["profile_version"],
                    instrument=profile["instrument"],
                    timeframe=profile["timeframe"],
                    dataset=profile["dataset"],
                    series=profile.get("series", "historical"),
                    record=_j(profile),
                    record_hash=_hash(profile),
                    created_at=time.time(),
                )
            )
            s.commit()
        return True

    def profiles(self, instrument: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
        with Session(self.engine) as s:
            q = select(MarketProfileRow).order_by(MarketProfileRow.created_at.desc()).limit(limit)
            if instrument:
                q = q.where(MarketProfileRow.instrument == instrument)
            return [_load(r) for r in s.scalars(q)]

    def save_relationship(self, study: dict[str, Any]) -> str | None:
        if not study.get("available"):
            return None
        row = RelationshipRow(
            id=_id(),
            a=study["a"],
            b=study["b"],
            timeframe=study["timeframe"],
            relationship=study["relationship"],
            period_end=int(study["period"]["end"]),
            revalidate_after=int(study["revalidate_after"]),
            record=_j(study),
            record_hash=_hash(study),
            created_at=time.time(),
        )
        with Session(self.engine) as s:
            s.add(row)
            s.commit()
            return row.id

    def relationships(
        self, instrument: str | None = None, limit: int = 200, *, latest: bool = False
    ) -> list[dict[str, Any]]:
        """Newest first. Every study is kept as history; with ``latest`` only the
        newest study of each (a, b, timeframe) is returned, so counts and
        rankings do not grow each time the same pair is re-studied."""
        with Session(self.engine) as s:
            q = select(RelationshipRow).order_by(RelationshipRow.created_at.desc())
            if instrument:
                q = q.where((RelationshipRow.a == instrument) | (RelationshipRow.b == instrument))
            if not latest:
                return [{"relationship_id": r.id, **_load(r)} for r in s.scalars(q.limit(limit))]
            seen: set[tuple[str, str, str]] = set()
            out: list[dict[str, Any]] = []
            for r in s.scalars(q):
                key = (r.a, r.b, r.timeframe)
                if key not in seen:
                    seen.add(key)
                    out.append({"relationship_id": r.id, **_load(r)})
                    if len(out) >= limit:
                        break
            return out

    # chart events ----------------------------------------------------------------
    def save_events(self, events: list[Any], dataset: str) -> int:
        """Store EventRecord objects (deduplicated by event_id)."""
        added = 0
        with Session(self.engine) as s:
            existing = set(
                s.scalars(select(ChartEventRow.event_id).where(ChartEventRow.dataset == dataset))
            )
            for e in events:
                if e.event_id in existing:
                    continue
                d = e.to_dict() if hasattr(e, "to_dict") else dict(e.__dict__)
                s.add(
                    ChartEventRow(
                        event_id=e.event_id,
                        name=e.name,
                        family=e.family,
                        instrument=e.instrument,
                        timeframe=e.timeframe,
                        dataset=dataset,
                        time=int(e.time),
                        known_at=int(e.known_at),
                        record=_j(d),
                        created_at=time.time(),
                    )
                )
                existing.add(e.event_id)
                added += 1
            s.commit()
        return added

    def chart_events(
        self,
        dataset: str | None = None,
        family: str | None = None,
        known_by: int | None = None,
        limit: int = 2000,
    ) -> list[dict[str, Any]]:
        with Session(self.engine) as s:
            q = select(ChartEventRow).order_by(ChartEventRow.time).limit(limit)
            if dataset:
                q = q.where(ChartEventRow.dataset == dataset)
            if family:
                q = q.where(ChartEventRow.family == family)
            if known_by is not None:
                q = q.where(ChartEventRow.known_at <= known_by)
            return [_load(r) for r in s.scalars(q)]

    # lineage -----------------------------------------------------------------------
    def link(
        self, child_kind: str, child_id: str, parent_kind: str, parent_id: str, relation: str
    ) -> str:
        if (child_kind, parent_kind) not in LINEAGE_EDGES:
            raise StoreError(f"lineage edge {parent_kind} -> {child_kind} is not allowed")
        if child_kind == "strategy" and parent_kind == "pattern":
            level = self.pattern_level(parent_id)
            if not at_least(level, STRATEGY_MIN_PATTERN_LEVEL):
                raise StoreError(
                    f"pattern {parent_id} has validation status {level!r}; a strategy may cite "
                    f"only patterns at {STRATEGY_MIN_PATTERN_LEVEL} or above"
                )
        row = LineageRow(
            id=_id(),
            child_kind=child_kind,
            child_id=child_id,
            parent_kind=parent_kind,
            parent_id=parent_id,
            relation=relation,
            created_at=time.time(),
        )
        with Session(self.engine) as s:
            s.add(row)
            s.commit()
            return row.id

    def ancestry(self, kind: str, node_id: str, depth: int = 8) -> list[dict[str, Any]]:
        """Every link above a node (what it came from), breadth first."""
        return self._walk(kind, node_id, depth, up=True)

    def descendants(self, kind: str, node_id: str, depth: int = 8) -> list[dict[str, Any]]:
        """Every link below a node (what was built or tested from it)."""
        return self._walk(kind, node_id, depth, up=False)

    def _walk(self, kind: str, node_id: str, depth: int, up: bool) -> list[dict[str, Any]]:
        out, frontier, seen = [], [(kind, node_id)], set()
        with Session(self.engine) as s:
            for _ in range(depth):
                nxt = []
                for k, i in frontier:
                    q = (
                        select(LineageRow).where(
                            LineageRow.child_kind == k, LineageRow.child_id == i
                        )
                        if up
                        else select(LineageRow).where(
                            LineageRow.parent_kind == k, LineageRow.parent_id == i
                        )
                    )
                    for r in s.scalars(q):
                        if r.id in seen:
                            continue
                        seen.add(r.id)
                        out.append(
                            {
                                "child": [r.child_kind, r.child_id],
                                "parent": [r.parent_kind, r.parent_id],
                                "relation": r.relation,
                            }
                        )
                        nxt.append(
                            (r.parent_kind, r.parent_id) if up else (r.child_kind, r.child_id)
                        )
                frontier = nxt
                if not frontier:
                    break
        return out

    # reports and approvals --------------------------------------------------------
    def save_report(self, report: dict[str, Any]) -> str:
        row = ReportRow(
            report_id=_id(),
            kind=report["kind"],
            subject=report["subject"][:160],
            report_hash=report["report_hash"],
            record=_j(report),
            created_at=time.time(),
        )
        with Session(self.engine) as s:
            s.add(row)
            s.commit()
            return row.report_id

    def reports(self, subject: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
        with Session(self.engine) as s:
            q = select(ReportRow).order_by(ReportRow.created_at.desc()).limit(limit)
            if subject:
                q = q.where(ReportRow.subject == subject)
            return [
                {
                    "report_id": r.report_id,
                    "kind": r.kind,
                    "subject": r.subject,
                    "report_hash": r.report_hash,
                    "created_at": r.created_at,
                }
                for r in s.scalars(q)
            ]

    def report(self, report_id: str) -> dict[str, Any] | None:
        with Session(self.engine) as s:
            r = s.get(ReportRow, report_id)
            return None if r is None else {"report_id": r.report_id, **_load(r)}

    def approve(
        self, subject_kind: str, subject_id: str, decision: str, actor: str, reason: str
    ) -> str:
        if not actor or actor in {"system", "autonomous", "agent"}:
            raise StoreError("an approval needs a named human actor")
        if "live" in decision:
            raise StoreError("research approvals cannot authorise live execution")
        row = ApprovalRow(
            id=_id(),
            subject_kind=subject_kind,
            subject_id=subject_id,
            decision=decision,
            actor=actor,
            reason=reason,
            created_at=time.time(),
        )
        with Session(self.engine) as s:
            s.add(row)
            s.commit()
            rid = row.id
        self.audit(actor, "research.approval", subject_id, {"decision": decision, "reason": reason})
        return rid

    def approvals(self, subject_id: str) -> list[dict[str, Any]]:
        with Session(self.engine) as s:
            q = (
                select(ApprovalRow)
                .where(ApprovalRow.subject_id == subject_id)
                .order_by(ApprovalRow.created_at.desc())
            )
            return [
                {
                    "id": r.id,
                    "subject_kind": r.subject_kind,
                    "subject_id": r.subject_id,
                    "decision": r.decision,
                    "actor": r.actor,
                    "reason": r.reason,
                    "created_at": r.created_at,
                }
                for r in s.scalars(q)
            ]

    # jobs ---------------------------------------------------------------------------
    @staticmethod
    def _job(r: JobRow) -> dict[str, Any]:
        return {
            "job_id": r.job_id,
            "kind": r.kind,
            "config_hash": r.config_hash,
            "config": json.loads(r.config),
            "priority": r.priority,
            "status": r.status,
            "stage": r.stage,
            "progress": r.progress,
            "checkpoint": json.loads(r.checkpoint),
            "result": json.loads(r.result),
            "error": r.error,
            "resources": json.loads(r.resources),
            "requested_by": r.requested_by,
            "created_at": r.created_at,
            "updated_at": r.updated_at,
        }

    def create_job(
        self, kind: str, config: dict[str, Any], priority: int, requested_by: str
    ) -> tuple[dict[str, Any], bool]:
        """Return (job, created). An unfinished job with the same config is reused."""
        ch = _hash({"kind": kind, "config": config})
        now = time.time()
        with Session(self.engine) as s:
            dup = s.scalars(
                select(JobRow).where(
                    JobRow.config_hash == ch,
                    JobRow.status.in_(("queued", "running", "paused")),
                )
            ).first()
            if dup is not None:
                return self._job(dup), False
            row = JobRow(
                job_id=_id(),
                kind=kind,
                config_hash=ch,
                config=_j(config),
                priority=int(priority),
                status="queued",
                stage="",
                progress=0.0,
                checkpoint="{}",
                result="{}",
                error="",
                resources="{}",
                requested_by=requested_by,
                created_at=now,
                updated_at=now,
            )
            s.add(row)
            s.commit()
            return self._job(row), True

    def completed_job(self, kind: str, config: dict[str, Any]) -> dict[str, Any] | None:
        ch = _hash({"kind": kind, "config": config})
        with Session(self.engine) as s:
            r = s.scalars(
                select(JobRow)
                .where(JobRow.config_hash == ch, JobRow.status == "completed")
                .order_by(JobRow.updated_at.desc())
                .limit(1)
            ).first()
            return None if r is None else self._job(r)

    def job(self, job_id: str) -> dict[str, Any] | None:
        with Session(self.engine) as s:
            r = s.get(JobRow, job_id)
            return None if r is None else self._job(r)

    def jobs(self, status: str | None = None, limit: int = 200) -> list[dict[str, Any]]:
        with Session(self.engine) as s:
            q = select(JobRow).order_by(JobRow.created_at.desc()).limit(limit)
            if status:
                q = q.where(JobRow.status == status)
            return [self._job(r) for r in s.scalars(q)]

    def next_queued(self) -> dict[str, Any] | None:
        with Session(self.engine) as s:
            r = s.scalars(
                select(JobRow)
                .where(JobRow.status == "queued")
                .order_by(JobRow.priority.desc(), JobRow.created_at)
                .limit(1)
            ).first()
            return None if r is None else self._job(r)

    def update_job(
        self, job_id: str, *, status: str | None = None, **fields: Any
    ) -> dict[str, Any]:
        with Session(self.engine) as s:
            r = s.get(JobRow, job_id)
            if r is None:
                raise StoreError(f"unknown job {job_id}")
            if status is not None and status != r.status:
                if status not in JOB_TRANSITIONS[r.status]:
                    raise StoreError(f"job {job_id}: {r.status} -> {status} is not allowed")
                r.status = status
            for k, v in fields.items():
                if k in {"checkpoint", "result", "resources"}:
                    v = _j(v)
                setattr(r, k, v)
            r.updated_at = time.time()
            s.commit()
            return self._job(r)

    def recover_jobs(self) -> list[str]:
        """Jobs left ``running`` by a stopped process go back to the queue;
        their checkpoint is kept so completed stages are not repeated."""
        with Session(self.engine) as s:
            rows = list(s.scalars(select(JobRow).where(JobRow.status == "running")))
            for r in rows:
                r.status = "queued"
                r.error = "re-queued after restart"
                r.updated_at = time.time()
            s.commit()
            return [r.job_id for r in rows]

    # schedules ------------------------------------------------------------------------
    def add_schedule(self, name: str, kind: str, config: dict[str, Any], interval_s: int) -> str:
        now = time.time()
        row = ScheduleRow(
            schedule_id=_id(),
            name=name[:96],
            kind=kind,
            config=_j(config),
            interval_s=int(interval_s),
            enabled=True,
            last_run=0.0,
            next_run=now + interval_s,
            created_at=now,
        )
        with Session(self.engine) as s:
            s.add(row)
            s.commit()
            return row.schedule_id

    def schedules(self) -> list[dict[str, Any]]:
        with Session(self.engine) as s:
            return [
                {
                    "schedule_id": r.schedule_id,
                    "name": r.name,
                    "kind": r.kind,
                    "config": json.loads(r.config),
                    "interval_s": r.interval_s,
                    "enabled": r.enabled,
                    "last_run": r.last_run,
                    "next_run": r.next_run,
                }
                for r in s.scalars(select(ScheduleRow).order_by(ScheduleRow.created_at))
            ]

    def set_schedule(
        self, schedule_id: str, *, enabled: bool | None = None, ran_at: float | None = None
    ) -> None:
        with Session(self.engine) as s:
            r = s.get(ScheduleRow, schedule_id)
            if r is None:
                raise StoreError(f"unknown schedule {schedule_id}")
            if enabled is not None:
                r.enabled = enabled
            if ran_at is not None:
                r.last_run = ran_at
                r.next_run = ran_at + r.interval_s
            s.commit()

"""Market Knowledge Library: append-only records, lineage, lifecycle,
trial ledger, holdout register and Research Director decisions.

Tables live in the research database next to the Phase 08-11 tables
(Alembic ``0007_amqi``). Everything except programs refuses update and
delete. A record carries the fields every finding must carry: source,
dataset, code version, config hash, evidence grade, confidence,
limitations and lineage. Rejected work is also written to the Phase 08
negative-knowledge table so every generator in the repository sees it.
"""

from __future__ import annotations

import hashlib
import json
import time
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from sqlalchemy import (
    Float,
    Integer,
    String,
    Text,
    UniqueConstraint,
    create_engine,
    event,
    func,
    select,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, declared_attr, mapped_column
from sqlalchemy.orm.exc import StaleDataError

from ai.core.schema_upgrade import create_and_upgrade

KINDS = (
    "observation",
    "motif",
    "grammar_sequence",
    "anomaly",
    "genome",
    "regime",
    "hypothesis",
    "experiment",
    "finding",
    "rejected_finding",
    "causal",
    "cross_market",
    "strategy_candidate",
    "retirement_proposal",
    "validation_evidence",
    "challenge",
    "calibration",
    "report",
    # THANOS Infinity (research/infinity): the scientific knowledge graph.
    "research_question",
    "equation",
    "information_relation",
    "method_run",
    "contradiction",
    "meta_experiment",
    # THANOS Infinity M14: a non-linear cross-disciplinary template test.
    "model_test",
    # THANOS Infinity M15: Strategy DNA invented from an M9-verified finding.
    "strategy_dna",
    # THANOS Infinity M16: self-improvement proposals, their sandbox gates and
    # the human decision. The system never applies a patch.
    "improvement_proposal",
    "improvement_evaluation",
    "improvement_decision",
    # THANOS Infinity M9: verification, holdout protocol and calibration.
    "verification_stage",
    "verification_report",
    "verification_reproduction",
    "holdout_registration",
    "holdout_access",
    "holdout_invalidation",
    "calibration_report",
    # THANOS Infinity M12: Idea & Hypothesis Lab, governed agents, providers.
    "idea",
    "idea_version",
    "idea_decision",
    "idea_interpretation",
    "hypothesis_candidate",
    "research_proposal",
    "agent_session",
    "agent_contribution",
    "debate_round",
    "provider_execution",
    "provider_evaluation",
    # THANOS Infinity M25: research programmes over a live feed and their
    # append-only protocol events (pre-registration, holdout, verdicts).
    "research_program",
    "program_event",
    # Master Plan v1 WP7: one append-only knowledge record per test-bench report.
    "test_report",
)
# Evidence grades reuse the Phase 09 ladder; descriptive records are not graded.
GRADES = (
    "not_graded",
    "experimental",
    "preliminary",
    "statistically_supported",
    "out_of_sample_validated",
    "walk_forward_validated",
    "robust_under_adversarial_testing",
    "rejected",
    "inconclusive",
    "requires_more_data",
)
POSITIVE = GRADES[1:7]
LIFECYCLE = (
    "proposed",
    "feasibility_checking",
    "experimental",
    "preliminary",
    "statistically_supported",
    "out_of_sample_validated",
    "walk_forward_validated",
    "robust_under_adversarial_testing",
    "rejected",
    "inconclusive",
    "requires_more_data",
    "superseded",
)
_TESTED = set(LIFECYCLE[2:11])
TRANSITIONS: dict[str, set[str]] = {
    "proposed": {"feasibility_checking", "rejected", "superseded"},
    "feasibility_checking": {"experimental", "requires_more_data", "rejected", "superseded"},
    # A test outcome may land on any ladder state; a later challenge may
    # only move down or sideways (enforced in ``hypothesis_lab``).
    **{s: _TESTED | {"superseded"} for s in _TESTED},
    "superseded": set(),
}
LINEAGE_RELATIONS = (
    "derived_from",
    "tests",
    "generated_from",
    "challenges",
    "supersedes",
    "validates",
    "uses_dataset",
    "parent_strategy",
    "retires",
    # THANOS Infinity: claims are never overwritten, they are related.
    "contradicts",
    "supports",
    "replicates",
    "similar_to",
    "revises",
)
PROGRAM_STATES = ("queued", "running", "paused", "completed", "failed", "cancelled")
PROGRAM_TRANSITIONS = {
    "queued": {"running", "paused", "cancelled"},
    "running": {"queued", "paused", "completed", "failed", "cancelled"},
    "paused": {"queued", "cancelled"},
    "completed": set(),
    "failed": {"queued"},
    "cancelled": set(),
}


class KnowledgeError(ValueError):
    pass


class AmqiBase(DeclarativeBase):
    pass


def _j(v: Any) -> str:
    return json.dumps(v, sort_keys=True, default=_default, separators=(",", ":"))


def _default(o: Any) -> Any:
    try:
        import numpy as np

        if isinstance(o, np.integer):
            return int(o)
        if isinstance(o, np.floating):
            f = float(o)
            return None if f != f or f in (float("inf"), float("-inf")) else f
        if isinstance(o, np.ndarray):
            return o.tolist()
    except ImportError:  # pragma: no cover
        pass
    return str(o)


def clean(v: Any) -> Any:
    """JSON round trip so stored payloads hold no NaN or numpy types."""
    return json.loads(json.dumps(v, default=_default).replace("NaN", "null"))


def digest(v: Any) -> str:
    return hashlib.sha256(_j(v).encode()).hexdigest()


def new_id(prefix: str) -> str:
    return prefix + uuid.uuid4().hex[: 32 - len(prefix)]


class RecordRow(AmqiBase):
    __tablename__ = "amqi_records"
    __table_args__ = (UniqueConstraint("kind", "config_hash", name="uq_amqi_record_config"),)
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    kind: Mapped[str] = mapped_column(String(32), index=True)
    created_at: Mapped[float] = mapped_column(Float, index=True)
    source: Mapped[str] = mapped_column(String(64))
    dataset: Mapped[str] = mapped_column(String(512), index=True)
    instrument: Mapped[str] = mapped_column(String(64), index=True)
    timeframe: Mapped[str] = mapped_column(String(8))
    series: Mapped[str] = mapped_column(String(16))
    data_end: Mapped[int] = mapped_column(Integer)
    code_version: Mapped[str] = mapped_column(String(64))
    config_hash: Mapped[str] = mapped_column(String(64))
    evidence_grade: Mapped[str] = mapped_column(String(40), index=True)
    confidence: Mapped[str] = mapped_column(Text)
    limitations: Mapped[str] = mapped_column(Text)
    title: Mapped[str] = mapped_column(String(300))
    payload: Mapped[str] = mapped_column(Text)
    record_hash: Mapped[str] = mapped_column(String(64))


class LineageRow(AmqiBase):
    __tablename__ = "amqi_lineage"
    __table_args__ = (UniqueConstraint("parent_id", "child_id", "relation", name="uq_amqi_edge"),)
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    parent_id: Mapped[str] = mapped_column(String(64), index=True)
    child_id: Mapped[str] = mapped_column(String(64), index=True)
    relation: Mapped[str] = mapped_column(String(32))
    created_at: Mapped[float] = mapped_column(Float)


class TransitionRow(AmqiBase):
    __tablename__ = "amqi_transitions"
    __table_args__ = (UniqueConstraint("hypothesis_id", "seq", name="uq_amqi_transition"),)
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    hypothesis_id: Mapped[str] = mapped_column(String(64), index=True)
    seq: Mapped[int] = mapped_column(Integer)
    from_state: Mapped[str] = mapped_column(String(40))
    to_state: Mapped[str] = mapped_column(String(40))
    reason: Mapped[str] = mapped_column(Text)
    evidence: Mapped[str] = mapped_column(Text)
    created_at: Mapped[float] = mapped_column(Float)


class TrialRow(AmqiBase):
    __tablename__ = "amqi_trials"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    family: Mapped[str] = mapped_column(String(48), index=True)
    config_hash: Mapped[str] = mapped_column(String(64), index=True)
    dataset: Mapped[str] = mapped_column(String(512), index=True)
    statistic: Mapped[float | None] = mapped_column(Float, nullable=True)
    p_value: Mapped[float | None] = mapped_column(Float, nullable=True)
    n: Mapped[int] = mapped_column(Integer)
    # Up to 256 bar indices the trial fired on: near-duplicate detection.
    signature: Mapped[str] = mapped_column(Text)
    repeat_of: Mapped[str | None] = mapped_column(String(32), nullable=True)
    created_at: Mapped[float] = mapped_column(Float)


class HoldoutRow(AmqiBase):
    __tablename__ = "amqi_holdout_access"
    __table_args__ = (UniqueConstraint("dataset", "config_hash", name="uq_amqi_holdout"),)
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    dataset: Mapped[str] = mapped_column(String(512), index=True)
    holdout_start: Mapped[int] = mapped_column(Integer)
    config_hash: Mapped[str] = mapped_column(String(64))
    purpose: Mapped[str] = mapped_column(String(200))
    created_at: Mapped[float] = mapped_column(Float)


class DecisionRow(AmqiBase):
    __tablename__ = "amqi_decisions"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    program_id: Mapped[str | None] = mapped_column(String(32), index=True, nullable=True)
    kind: Mapped[str] = mapped_column(String(40))
    subject: Mapped[str] = mapped_column(String(300))
    decision: Mapped[str] = mapped_column(String(40))
    reason: Mapped[str] = mapped_column(Text)
    scores: Mapped[str] = mapped_column(Text)
    created_at: Mapped[float] = mapped_column(Float, index=True)


class _Versioned:
    row_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)

    @declared_attr.directive
    def __mapper_args__(cls) -> dict[str, Any]:  # noqa: N805
        return {"version_id_col": cls.__table__.c.row_version}  # type: ignore[attr-defined]


class ProgramRow(_Versioned, AmqiBase):
    __tablename__ = "amqi_programs"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    status: Mapped[str] = mapped_column(String(16), index=True)
    config: Mapped[str] = mapped_column(Text)
    config_hash: Mapped[str] = mapped_column(String(64), index=True)
    plan: Mapped[str] = mapped_column(Text)
    cursor: Mapped[int] = mapped_column(Integer, default=0)
    results: Mapped[str] = mapped_column(Text)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    pause_requested: Mapped[int] = mapped_column(Integer, default=0)
    cancel_requested: Mapped[int] = mapped_column(Integer, default=0)
    workflow_run_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[float] = mapped_column(Float)
    updated_at: Mapped[float] = mapped_column(Float)


IMMUTABLE = (RecordRow, LineageRow, TransitionRow, TrialRow, HoldoutRow, DecisionRow)


def _refuse(mapper: Any, connection: Any, target: Any) -> None:
    raise KnowledgeError(f"{type(target).__name__} records are immutable")


for _m in IMMUTABLE:
    event.listen(_m, "before_update", _refuse)
    event.listen(_m, "before_delete", _refuse)


def _record(r: RecordRow) -> dict[str, Any]:
    return {
        "record_id": r.id,
        "kind": r.kind,
        "created_at": r.created_at,
        "source": r.source,
        "dataset": r.dataset,
        "instrument": r.instrument,
        "timeframe": r.timeframe,
        "series": r.series,
        "data_end": r.data_end,
        "code_version": r.code_version,
        "config_hash": r.config_hash,
        "evidence_grade": r.evidence_grade,
        "confidence": json.loads(r.confidence),
        "limitations": json.loads(r.limitations),
        "title": r.title,
        "payload": json.loads(r.payload),
        "record_hash": r.record_hash,
    }


def _program(r: ProgramRow) -> dict[str, Any]:
    return {
        "program_id": r.id,
        "name": r.name,
        "status": r.status,
        "config": json.loads(r.config),
        "config_hash": r.config_hash,
        "plan": json.loads(r.plan),
        "cursor": r.cursor,
        "results": json.loads(r.results),
        "error": r.error,
        "pause_requested": bool(r.pause_requested),
        "cancel_requested": bool(r.cancel_requested),
        "workflow_run_id": r.workflow_run_id,
        "created_at": r.created_at,
        "updated_at": r.updated_at,
    }


class KnowledgeStore:
    """``negative`` is the Phase 08 ``ResearchStore`` (or anything with its
    ``add_negative``/``known_failure``); rejections are mirrored there."""

    def __init__(self, url: str, *, negative: Any = None, create: bool = True) -> None:
        connect = {"check_same_thread": False} if url.startswith("sqlite") else {}
        self.engine = create_engine(url, connect_args=connect, pool_pre_ping=True)
        self.negative = negative
        if create:
            create_and_upgrade(self.engine, AmqiBase.metadata)

    @contextmanager
    def tx(self) -> Iterator[Session]:
        with Session(self.engine, expire_on_commit=False) as s:
            yield s
            s.commit()

    # ---------------------------------------------------------------- records
    def add(
        self,
        *,
        kind: str,
        source: str,
        dataset: str,
        instrument: str,
        timeframe: str,
        series: str,
        data_end: int,
        code_version: str,
        config: Any,
        evidence_grade: str,
        confidence: dict[str, Any],
        limitations: list[str],
        title: str,
        payload: dict[str, Any],
        parents: list[tuple[str, str]] | None = None,
    ) -> dict[str, Any]:
        """Idempotent on (kind, config hash). Returns the stored record and
        ``created``. ``parents`` is a list of (parent id, relation)."""
        if kind not in KINDS:
            raise KnowledgeError(f"unknown record kind {kind!r}")
        if evidence_grade not in GRADES:
            raise KnowledgeError(f"unknown evidence grade {evidence_grade!r}")
        if not limitations:
            raise KnowledgeError("a record must state its limitations")
        if not dataset or not source or not code_version:
            raise KnowledgeError("a record needs a dataset, a source and a code version")
        if series == "synthetic" and evidence_grade in POSITIVE[2:]:
            # Synthetic series are calibration material, never market evidence.
            evidence_grade = "experimental"
        config_hash = digest({"kind": kind, "config": config, "code": code_version})
        body = clean(
            {
                "kind": kind,
                "dataset": dataset,
                "config_hash": config_hash,
                "evidence_grade": evidence_grade,
                "confidence": confidence,
                "limitations": limitations,
                "payload": payload,
            }
        )
        with self.tx() as s:
            existing = s.scalars(
                select(RecordRow).where(
                    RecordRow.kind == kind, RecordRow.config_hash == config_hash
                )
            ).first()
            if existing is not None:
                return {**_record(existing), "created": False}
            row = RecordRow(
                id=new_id("kr_"),
                kind=kind,
                created_at=time.time(),
                source=source[:64],
                dataset=dataset[:512],
                instrument=instrument[:64],
                timeframe=timeframe[:8],
                series=series[:16],
                data_end=int(data_end),
                code_version=code_version[:64],
                config_hash=config_hash,
                evidence_grade=evidence_grade,
                confidence=_j(body["confidence"]),
                limitations=_j(body["limitations"]),
                title=title[:300],
                payload=_j(body["payload"]),
                record_hash=digest(body),
            )
            s.add(row)
            s.flush()
            for parent, relation in parents or []:
                self._edge(s, parent, row.id, relation)
            out = _record(row)
        return {**out, "created": True}

    def get(self, record_id: str) -> dict[str, Any] | None:
        with Session(self.engine) as s:
            r = s.get(RecordRow, record_id)
            return None if r is None else _record(r)

    def verify(self, record_id: str) -> bool:
        r = self.get(record_id)
        if r is None:
            return False
        body = {
            k: r[k]
            for k in (
                "kind",
                "dataset",
                "config_hash",
                "evidence_grade",
                "confidence",
                "limitations",
                "payload",
            )
        }
        return digest(body) == r["record_hash"]

    def records(
        self,
        *,
        kind: str | None = None,
        instrument: str | None = None,
        dataset: str | None = None,
        grade: str | None = None,
        known_by: int | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> list[dict[str, Any]]:
        q = select(RecordRow).order_by(RecordRow.created_at.desc(), RecordRow.id)
        if kind:
            q = q.where(RecordRow.kind == kind)
        if instrument:
            q = q.where(RecordRow.instrument == instrument.upper())
        if dataset:
            q = q.where(RecordRow.dataset.contains(dataset))
        if grade:
            q = q.where(RecordRow.evidence_grade == grade)
        if known_by is not None:
            q = q.where(RecordRow.data_end <= int(known_by))
        with Session(self.engine) as s:
            return [_record(r) for r in s.scalars(q.offset(offset).limit(min(limit, 500))).all()]

    def counts(self) -> dict[str, dict[str, int]]:
        with Session(self.engine) as s:
            rows = s.execute(
                select(RecordRow.kind, RecordRow.evidence_grade, func.count()).group_by(
                    RecordRow.kind, RecordRow.evidence_grade
                )
            ).all()
        out: dict[str, dict[str, int]] = {}
        for kind, grade, n in rows:
            out.setdefault(kind, {})[grade] = int(n)
        return out

    # ---------------------------------------------------------------- lineage
    def _edge(self, s: Session, parent: str, child: str, relation: str) -> None:
        if relation not in LINEAGE_RELATIONS:
            raise KnowledgeError(f"unknown lineage relation {relation!r}")
        exists = s.scalars(
            select(LineageRow).where(
                LineageRow.parent_id == parent,
                LineageRow.child_id == child,
                LineageRow.relation == relation,
            )
        ).first()
        if exists is None:
            s.add(
                LineageRow(
                    id=new_id("le_"),
                    parent_id=parent,
                    child_id=child,
                    relation=relation,
                    created_at=time.time(),
                )
            )

    def link(self, parent: str, child: str, relation: str) -> None:
        with self.tx() as s:
            self._edge(s, parent, child, relation)

    def lineage(self, record_id: str) -> dict[str, list[dict[str, str]]]:
        with Session(self.engine) as s:
            up = s.scalars(select(LineageRow).where(LineageRow.child_id == record_id)).all()
            down = s.scalars(select(LineageRow).where(LineageRow.parent_id == record_id)).all()
        return {
            "parents": [{"id": e.parent_id, "relation": e.relation} for e in up],
            "children": [{"id": e.child_id, "relation": e.relation} for e in down],
        }

    # -------------------------------------------------------------- lifecycle
    def state(self, hypothesis_id: str) -> str | None:
        with Session(self.engine) as s:
            r = s.scalars(
                select(TransitionRow)
                .where(TransitionRow.hypothesis_id == hypothesis_id)
                .order_by(TransitionRow.seq.desc())
                .limit(1)
            ).first()
            return None if r is None else r.to_state

    def transition(
        self, hypothesis_id: str, to_state: str, reason: str, evidence: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        if to_state not in LIFECYCLE:
            raise KnowledgeError(f"unknown lifecycle state {to_state!r}")
        with self.tx() as s:
            last = s.scalars(
                select(TransitionRow)
                .where(TransitionRow.hypothesis_id == hypothesis_id)
                .order_by(TransitionRow.seq.desc())
                .limit(1)
            ).first()
            current = "new" if last is None else last.to_state
            if last is None and to_state != "proposed":
                raise KnowledgeError("a hypothesis starts in 'proposed'")
            if last is not None and to_state not in TRANSITIONS[current]:
                raise KnowledgeError(f"transition {current} -> {to_state} is not allowed")
            row = TransitionRow(
                id=new_id("ht_"),
                hypothesis_id=hypothesis_id,
                seq=0 if last is None else last.seq + 1,
                from_state=current,
                to_state=to_state,
                reason=reason,
                evidence=_j(clean(evidence or {})),
                created_at=time.time(),
            )
            s.add(row)
        return {"from": current, "to": to_state, "seq": row.seq}

    def transitions(self, hypothesis_id: str) -> list[dict[str, Any]]:
        with Session(self.engine) as s:
            rows = s.scalars(
                select(TransitionRow)
                .where(TransitionRow.hypothesis_id == hypothesis_id)
                .order_by(TransitionRow.seq)
            ).all()
        return [
            {
                "seq": r.seq,
                "from": r.from_state,
                "to": r.to_state,
                "reason": r.reason,
                "evidence": json.loads(r.evidence),
                "at": r.created_at,
            }
            for r in rows
        ]

    def lifecycle_summary(self) -> dict[str, int]:
        with Session(self.engine) as s:
            rows = s.scalars(select(TransitionRow).order_by(TransitionRow.seq)).all()
        last: dict[str, str] = {}
        for r in rows:
            last[r.hypothesis_id] = r.to_state
        out: dict[str, int] = {}
        for st in last.values():
            out[st] = out.get(st, 0) + 1
        return out

    # ----------------------------------------------------------- trial ledger
    def add_trial(
        self,
        *,
        family: str,
        config_hash: str,
        dataset: str,
        statistic: float | None,
        p_value: float | None,
        n: int,
        signature: list[int],
    ) -> dict[str, Any]:
        """Every test is counted. An identical (family, config, dataset) is
        stored as a repeat of the first, so repeats never count as new trials."""
        sig = sorted({int(i) for i in signature})[:256]
        with self.tx() as s:
            first = s.scalars(
                select(TrialRow)
                .where(
                    TrialRow.family == family,
                    TrialRow.config_hash == config_hash,
                    TrialRow.dataset == dataset,
                    TrialRow.repeat_of.is_(None),
                )
                .limit(1)
            ).first()
            row = TrialRow(
                id=new_id("tr_"),
                family=family,
                config_hash=config_hash,
                dataset=dataset,
                statistic=None if statistic is None or statistic != statistic else float(statistic),
                p_value=None if p_value is None or p_value != p_value else float(p_value),
                n=int(n),
                signature=_j(sig),
                repeat_of=None if first is None else first.id,
                created_at=time.time(),
            )
            s.add(row)
        return {"trial_id": row.id, "repeat_of": row.repeat_of}

    def trial_summary(
        self, dataset: str | None = None, family: str | None = None
    ) -> dict[str, Any]:
        q = select(TrialRow)
        if dataset:
            q = q.where(TrialRow.dataset == dataset)
        if family:
            q = q.where(TrialRow.family == family)
        with Session(self.engine) as s:
            rows = s.scalars(q.order_by(TrialRow.created_at)).all()
        distinct = [r for r in rows if r.repeat_of is None]
        sigs = [set(json.loads(r.signature)) for r in distinct]
        effective = effective_trials(sigs)
        fam: dict[str, int] = {}
        for r in distinct:
            fam[r.family] = fam.get(r.family, 0) + 1
        return {
            "total": len(rows),
            "repeats": len(rows) - len(distinct),
            "distinct": len(distinct),
            "effective": effective,
            "by_family": fam,
            "definition": "distinct = unique (family, config, dataset); effective = clusters of "
            "distinct trials whose firing bars overlap with Jaccard >= 0.8 (near duplicates "
            "count once)",
        }

    # ------------------------------------------------------- holdout register
    def touch_holdout(
        self, dataset: str, holdout_start: int, config_hash: str, purpose: str
    ) -> int:
        """Records one use of the untouched final holdout and returns how many
        distinct configurations have now seen it."""
        with self.tx() as s:
            exists = s.scalars(
                select(HoldoutRow).where(
                    HoldoutRow.dataset == dataset, HoldoutRow.config_hash == config_hash
                )
            ).first()
            if exists is None:
                s.add(
                    HoldoutRow(
                        id=new_id("ho_"),
                        dataset=dataset,
                        holdout_start=int(holdout_start),
                        config_hash=config_hash,
                        purpose=purpose[:200],
                        created_at=time.time(),
                    )
                )
                s.flush()
            n = s.scalar(
                select(func.count()).select_from(HoldoutRow).where(HoldoutRow.dataset == dataset)
            )
        return int(n or 0)

    def holdout_seen(self, dataset: str, config_hash: str) -> bool:
        with Session(self.engine) as s:
            return (
                s.scalars(
                    select(HoldoutRow.id).where(
                        HoldoutRow.dataset == dataset, HoldoutRow.config_hash == config_hash
                    )
                ).first()
                is not None
            )

    def holdout_uses(self, dataset: str) -> int:
        with Session(self.engine) as s:
            n = s.scalar(
                select(func.count()).select_from(HoldoutRow).where(HoldoutRow.dataset == dataset)
            )
        return int(n or 0)

    # -------------------------------------------------------------- decisions
    def decide(
        self,
        *,
        kind: str,
        subject: str,
        decision: str,
        reason: str,
        scores: dict[str, Any] | None = None,
        program_id: str | None = None,
    ) -> str:
        row = DecisionRow(
            id=new_id("dd_"),
            program_id=program_id,
            kind=kind[:40],
            subject=subject[:300],
            decision=decision[:40],
            reason=reason,
            scores=_j(clean(scores or {})),
            created_at=time.time(),
        )
        with self.tx() as s:
            s.add(row)
        return row.id

    def decisions(self, program_id: str | None = None, limit: int = 100) -> list[dict[str, Any]]:
        q = select(DecisionRow).order_by(DecisionRow.created_at.desc()).limit(min(limit, 500))
        if program_id:
            q = q.where(DecisionRow.program_id == program_id)
        with Session(self.engine) as s:
            rows = s.scalars(q).all()
        return [
            {
                "decision_id": r.id,
                "program_id": r.program_id,
                "kind": r.kind,
                "subject": r.subject,
                "decision": r.decision,
                "reason": r.reason,
                "scores": json.loads(r.scores),
                "at": r.created_at,
            }
            for r in rows
        ]

    # --------------------------------------------------------------- programs
    def create_program(
        self, name: str, config: dict[str, Any], plan: list[dict[str, Any]]
    ) -> tuple[dict[str, Any], bool]:
        h = digest(config)
        now = time.time()
        with self.tx() as s:
            active = s.scalars(
                select(ProgramRow).where(
                    ProgramRow.config_hash == h,
                    ProgramRow.status.in_(("queued", "running", "paused")),
                )
            ).first()
            if active is not None:
                return _program(active), False
            row = ProgramRow(
                id=new_id("ap_"),
                name=name[:200],
                status="queued",
                config=_j(config),
                config_hash=h,
                plan=_j(plan),
                cursor=0,
                results=_j({}),
                created_at=now,
                updated_at=now,
            )
            s.add(row)
        return _program(row), True

    def program(self, program_id: str) -> dict[str, Any] | None:
        with Session(self.engine) as s:
            r = s.get(ProgramRow, program_id)
            return None if r is None else _program(r)

    def programs(self, status: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
        q = select(ProgramRow).order_by(ProgramRow.created_at.desc()).limit(min(limit, 200))
        if status:
            q = q.where(ProgramRow.status == status)
        with Session(self.engine) as s:
            return [_program(r) for r in s.scalars(q).all()]

    def active_programs(self) -> int:
        with Session(self.engine) as s:
            n = s.scalar(
                select(func.count())
                .select_from(ProgramRow)
                .where(ProgramRow.status.in_(("queued", "running")))
            )
        return int(n or 0)

    def update_program(self, program_id: str, **changes: Any) -> dict[str, Any]:
        for attempt in range(5):
            try:
                with self.tx() as s:
                    r = s.get(ProgramRow, program_id)
                    if r is None:
                        raise KnowledgeError(f"unknown program {program_id}")
                    if "status" in changes and changes["status"] != r.status:
                        if changes["status"] not in PROGRAM_TRANSITIONS[r.status]:
                            raise KnowledgeError(
                                f"program is {r.status}; cannot become {changes['status']}"
                            )
                    for k, v in changes.items():
                        setattr(r, k, _j(v) if k in ("plan", "results") else v)
                    r.updated_at = time.time()
                    out = _program(r)
                return out
            except StaleDataError:
                if attempt == 4:
                    raise
        raise KnowledgeError("unreachable")  # pragma: no cover

    # ------------------------------------------------------ negative knowledge
    def record_negative(
        self,
        *,
        fingerprint: str,
        kind: str,
        hypothesis: str,
        method: str,
        instrument: str,
        timeframe: str,
        dataset: str,
        data_end: int,
        reason: str,
        failed_tests: list[str],
        metrics: dict[str, Any],
        conditions: dict[str, Any],
    ) -> str | None:
        """Mirror a rejection into the Phase 08 negative-knowledge table."""
        if self.negative is None:
            return None
        return self.negative.add_negative(
            fingerprint=fingerprint,
            kind=kind,
            hypothesis=hypothesis,
            method=method,
            instrument=instrument,
            timeframe=timeframe,
            dataset=dataset,
            data_end=int(data_end),
            failure_reason=reason,
            failed_tests=failed_tests,
            metrics=clean(metrics),
            conditions=clean(conditions),
            agent="amqi_x",
            tags=["amqi_x"],
        )

    def known_failure(
        self, fingerprint: str, instrument: str, timeframe: str, data_end: int
    ) -> dict[str, Any] | None:
        if self.negative is None:
            return None
        return self.negative.known_failure(fingerprint, instrument, timeframe, int(data_end))


SNAPSHOT_MAX_ROWS = 500_000


def snapshot(store: KnowledgeStore, before: float) -> KnowledgeStore:
    """An in-memory copy of the state every engine reads (records, lineage,
    transitions, trials, holdout register and Phase 08 negative knowledge) as
    it was before ``before``. Reproductions run against it, so the original
    store is not written and later work cannot change the replay."""
    from research.discovery.store import NegativeRow, ResearchStore

    neg = ResearchStore("sqlite://") if store.negative is not None else None
    scratch = KnowledgeStore("sqlite://", negative=neg)
    pairs = [
        (store.engine, scratch.engine, t.__table__)
        for t in (RecordRow, LineageRow, TransitionRow, TrialRow, HoldoutRow)
    ]
    if neg is not None:
        pairs.append((store.negative.engine, neg.engine, NegativeRow.__table__))
    copied = 0
    for src, dst, table in pairs:
        with src.connect() as c:
            rows = [
                dict(r._mapping)
                for r in c.execute(select(table).where(table.c.created_at < before))
            ]
        copied += len(rows)
        if copied > SNAPSHOT_MAX_ROWS:
            raise KnowledgeError(f"snapshot over {SNAPSHOT_MAX_ROWS} rows; reproduce offline")
        if rows:
            with dst.begin() as c:
                c.execute(table.insert(), rows)
    return scratch


def effective_trials(signatures: list[set[int]], threshold: float = 0.8) -> int:
    """Greedy clustering: a trial whose firing bars overlap an earlier
    cluster representative with Jaccard >= threshold joins that cluster."""
    reps: list[set[int]] = []
    for sig in signatures:
        joined = False
        for rep in reps:
            if not sig and not rep:
                joined = True
                break
            union = len(sig | rep)
            if union and len(sig & rep) / union >= threshold:
                joined = True
                break
        if not joined:
            reps.append(sig)
    return len(reps)

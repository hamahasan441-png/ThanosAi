"""Persistent research records: negative knowledge, strategy DNA, experiments,
patterns, audit log and cycle checkpoints.

Research records are append-only. SQLAlchemy ``before_update`` and
``before_delete`` hooks refuse any change to them, so a stored result cannot
be edited after the fact; a correction is a new record. Strategy status is
an append-only event log; the current status is the latest event. The
status vocabulary stops at ``paper_candidate``: there is no live status, and
``promote`` refuses ``live`` unconditionally.
"""

from __future__ import annotations

import hashlib
import json
import subprocess
import time
import uuid
from pathlib import Path
from typing import Any

from sqlalchemy import Float, Integer, String, Text, create_engine, event, or_, select
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column

from ai.core.schema_upgrade import create_and_upgrade

STATUSES = (
    "draft",
    "backtested",
    "validated",
    "rejected",
    "adversarial_survived",
    "adversarial_broken",
    "paper_candidate",
)
TRANSITIONS = {
    "draft": {"backtested", "rejected"},
    "backtested": {"validated", "rejected"},
    "validated": {"adversarial_survived", "adversarial_broken", "rejected"},
    "adversarial_survived": {"paper_candidate", "rejected"},
    "adversarial_broken": {"rejected"},
    "rejected": set(),
    "paper_candidate": {"rejected"},
}


class StoreError(ValueError):
    pass


class LivePromotionRefused(PermissionError):
    pass


class ResearchBase(DeclarativeBase):
    pass


class NegativeRow(ResearchBase):
    __tablename__ = "research_negative_knowledge"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    fingerprint: Mapped[str] = mapped_column(String(64), index=True)
    kind: Mapped[str] = mapped_column(String(32))
    hypothesis: Mapped[str] = mapped_column(Text)
    method: Mapped[str] = mapped_column(String(64))
    instrument: Mapped[str] = mapped_column(String(32), index=True)
    timeframe: Mapped[str] = mapped_column(String(8))
    dataset: Mapped[str] = mapped_column(String(160))
    data_end: Mapped[int] = mapped_column(Integer)
    failure_reason: Mapped[str] = mapped_column(Text)
    failed_tests: Mapped[str] = mapped_column(Text)
    metrics: Mapped[str] = mapped_column(Text)
    conditions: Mapped[str] = mapped_column(Text)
    agent: Mapped[str] = mapped_column(String(64))
    tags: Mapped[str] = mapped_column(String(400))
    evidence_hash: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[float] = mapped_column(Float)


class StrategyVersionRow(ResearchBase):
    __tablename__ = "research_strategy_versions"
    version_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    strategy_id: Mapped[str] = mapped_column(String(40), index=True)
    parents: Mapped[str] = mapped_column(Text)
    genome: Mapped[str] = mapped_column(Text)
    method: Mapped[str] = mapped_column(String(64))
    seed: Mapped[int] = mapped_column(Integer)
    complexity: Mapped[int] = mapped_column(Integer)
    created_by: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[float] = mapped_column(Float)


class StrategyEventRow(ResearchBase):
    __tablename__ = "research_strategy_events"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    version_id: Mapped[str] = mapped_column(String(64), index=True)
    status: Mapped[str] = mapped_column(String(32))
    payload: Mapped[str] = mapped_column(Text)
    actor: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[float] = mapped_column(Float)


class ExperimentRow(ResearchBase):
    __tablename__ = "research_experiments"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    kind: Mapped[str] = mapped_column(String(48), index=True)
    subject: Mapped[str] = mapped_column(String(64), index=True)
    dataset: Mapped[str] = mapped_column(String(160))
    dataset_hash: Mapped[str] = mapped_column(String(64))
    series: Mapped[str] = mapped_column(String(16))
    split: Mapped[str] = mapped_column(Text)
    params: Mapped[str] = mapped_column(Text)
    seed: Mapped[int] = mapped_column(Integer)
    code_version: Mapped[str] = mapped_column(String(64))
    model: Mapped[str] = mapped_column(Text)
    metrics: Mapped[str] = mapped_column(Text)
    verdict: Mapped[str] = mapped_column(String(32))
    reasons: Mapped[str] = mapped_column(Text)
    record_hash: Mapped[str] = mapped_column(String(64))
    agent: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[float] = mapped_column(Float)


class PatternRow(ResearchBase):
    __tablename__ = "research_patterns"
    pattern_id: Mapped[str] = mapped_column(String(40), primary_key=True)
    name: Mapped[str] = mapped_column(String(64), index=True)
    instrument: Mapped[str] = mapped_column(String(32))
    timeframe: Mapped[str] = mapped_column(String(8))
    dataset: Mapped[str] = mapped_column(String(160))
    confidence: Mapped[str] = mapped_column(String(16))
    record: Mapped[str] = mapped_column(Text)
    created_at: Mapped[float] = mapped_column(Float)


class AuditRow(ResearchBase):
    __tablename__ = "research_audit"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    actor: Mapped[str] = mapped_column(String(64))
    action: Mapped[str] = mapped_column(String(64), index=True)
    subject: Mapped[str] = mapped_column(String(160))
    detail: Mapped[str] = mapped_column(Text)
    created_at: Mapped[float] = mapped_column(Float)


class CycleRow(ResearchBase):
    """Operational checkpoint for a discovery cycle. Mutable by design."""

    __tablename__ = "research_cycles"
    cycle_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    status: Mapped[str] = mapped_column(String(24))
    step: Mapped[int] = mapped_column(Integer)
    state: Mapped[str] = mapped_column(Text)
    created_at: Mapped[float] = mapped_column(Float)
    updated_at: Mapped[float] = mapped_column(Float)


IMMUTABLE = (NegativeRow, StrategyVersionRow, StrategyEventRow, ExperimentRow, PatternRow, AuditRow)


def _refuse(mapper: Any, connection: Any, target: Any) -> None:
    raise StoreError(f"{type(target).__name__} records are immutable")


for _model in IMMUTABLE:
    event.listen(_model, "before_update", _refuse)
    event.listen(_model, "before_delete", _refuse)


def _id() -> str:
    return uuid.uuid4().hex


def _j(value: Any) -> str:
    return json.dumps(value, sort_keys=True, default=_default)


def _default(o: Any) -> Any:
    try:
        import numpy as np

        if isinstance(o, np.generic):
            return o.item()
        if isinstance(o, np.ndarray):
            return o.tolist()
    except ImportError:  # pragma: no cover
        pass
    return str(o)


def code_version() -> str:
    root = Path(__file__).resolve().parents[2]
    try:
        out = subprocess.run(
            ["git", "-C", str(root), "rev-parse", "--short=12", "HEAD"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        if out.returncode == 0:
            return out.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        pass
    return "unknown"


class ResearchStore:
    def __init__(self, url: str) -> None:
        connect = {"check_same_thread": False} if url.startswith("sqlite") else {}
        self.engine = create_engine(url, connect_args=connect)
        create_and_upgrade(self.engine, ResearchBase.metadata)
        self._code_version = code_version()

    # audit -----------------------------------------------------------------
    def audit(
        self, actor: str, action: str, subject: str, detail: dict[str, Any] | None = None
    ) -> None:
        with Session(self.engine) as s:
            s.add(
                AuditRow(
                    id=_id(),
                    actor=actor,
                    action=action,
                    subject=subject[:160],
                    detail=_j(detail or {}),
                    created_at=time.time(),
                )
            )
            s.commit()

    def audit_log(self, limit: int = 100, action: str | None = None) -> list[dict[str, Any]]:
        with Session(self.engine) as s:
            q = select(AuditRow).order_by(AuditRow.created_at.desc()).limit(limit)
            if action:
                q = q.where(AuditRow.action == action)
            return [
                {
                    "id": r.id,
                    "actor": r.actor,
                    "action": r.action,
                    "subject": r.subject,
                    "detail": json.loads(r.detail),
                    "created_at": r.created_at,
                }
                for r in s.scalars(q)
            ]

    # negative knowledge ------------------------------------------------------
    def add_negative(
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
        failure_reason: str,
        failed_tests: list[str],
        metrics: dict[str, Any],
        conditions: dict[str, Any],
        agent: str,
        tags: list[str] | None = None,
    ) -> str:
        record = {
            "fingerprint": fingerprint,
            "dataset": dataset,
            "reason": failure_reason,
            "tests": failed_tests,
            "metrics": metrics,
            "conditions": conditions,
        }
        row = NegativeRow(
            id=_id(),
            fingerprint=fingerprint,
            kind=kind,
            hypothesis=hypothesis,
            method=method,
            instrument=instrument,
            timeframe=timeframe,
            dataset=dataset,
            data_end=int(data_end),
            failure_reason=failure_reason,
            failed_tests=_j(failed_tests),
            metrics=_j(metrics),
            conditions=_j(conditions),
            agent=agent,
            tags=",".join(tags or []),
            evidence_hash=hashlib.sha256(_j(record).encode()).hexdigest(),
            created_at=time.time(),
        )
        with Session(self.engine) as s:
            s.add(row)
            s.commit()
            rid = row.id
        self.audit(agent, "negative_knowledge.add", fingerprint, {"reason": failure_reason})
        return rid

    def known_failure(
        self, fingerprint: str, instrument: str, timeframe: str, data_end: int
    ) -> dict[str, Any] | None:
        """A prior failure of this exact rule on the same market whose data
        reached at least as far as the data now available. Newer data is a
        legitimate reason to test again; the same data is not."""
        with Session(self.engine) as s:
            row = s.scalars(
                select(NegativeRow)
                .where(
                    NegativeRow.fingerprint == fingerprint,
                    NegativeRow.instrument == instrument,
                    NegativeRow.timeframe == timeframe,
                    NegativeRow.data_end >= int(data_end),
                )
                .limit(1)
            ).first()
            return None if row is None else self._neg(row)

    def search_negative(
        self,
        text: str = "",
        instrument: str | None = None,
        kind: str | None = None,
        limit: int = 50,
    ) -> list[dict[str, Any]]:
        with Session(self.engine) as s:
            q = select(NegativeRow).order_by(NegativeRow.created_at.desc()).limit(limit)
            if text:
                like = f"%{text}%"
                q = q.where(
                    or_(
                        NegativeRow.hypothesis.like(like),
                        NegativeRow.failure_reason.like(like),
                        NegativeRow.tags.like(like),
                        NegativeRow.fingerprint.like(like),
                        NegativeRow.method.like(like),
                    )
                )
            if instrument:
                q = q.where(NegativeRow.instrument == instrument)
            if kind:
                q = q.where(NegativeRow.kind == kind)
            return [self._neg(r) for r in s.scalars(q)]

    @staticmethod
    def _neg(r: NegativeRow) -> dict[str, Any]:
        return {
            "id": r.id,
            "fingerprint": r.fingerprint,
            "kind": r.kind,
            "hypothesis": r.hypothesis,
            "method": r.method,
            "instrument": r.instrument,
            "timeframe": r.timeframe,
            "dataset": r.dataset,
            "data_end": r.data_end,
            "failure_reason": r.failure_reason,
            "failed_tests": json.loads(r.failed_tests),
            "metrics": json.loads(r.metrics),
            "conditions": json.loads(r.conditions),
            "agent": r.agent,
            "tags": [t for t in r.tags.split(",") if t],
            "evidence_hash": r.evidence_hash,
            "created_at": r.created_at,
        }

    # strategy DNA ------------------------------------------------------------
    def register_strategy(
        self,
        *,
        genome: dict[str, Any],
        version_id: str,
        method: str,
        seed: int,
        complexity: int,
        parents: list[str],
        created_by: str,
    ) -> dict[str, Any]:
        """Idempotent: the version id is the genome's fingerprint."""
        with Session(self.engine) as s:
            existing = s.get(StrategyVersionRow, version_id)
            if existing is not None:
                return self._version(existing, s)
            lineage_parent = None
            for p in parents:
                row = s.get(StrategyVersionRow, p)
                if row is not None:
                    lineage_parent = row
                    break
            strategy_id = (
                lineage_parent.strategy_id if lineage_parent else "strat_" + version_id[:12]
            )
            row = StrategyVersionRow(
                version_id=version_id,
                strategy_id=strategy_id,
                parents=_j(parents),
                genome=_j(genome),
                method=method,
                seed=int(seed),
                complexity=int(complexity),
                created_by=created_by,
                created_at=time.time(),
            )
            s.add(row)
            s.add(
                StrategyEventRow(
                    id=_id(),
                    version_id=version_id,
                    status="draft",
                    payload=_j({}),
                    actor=created_by,
                    created_at=time.time(),
                )
            )
            s.commit()
            out = self._version(row, s)
        self.audit(
            created_by,
            "strategy.register",
            version_id,
            {"strategy_id": strategy_id, "method": method},
        )
        return out

    def status(self, version_id: str) -> str:
        with Session(self.engine) as s:
            row = s.scalars(
                select(StrategyEventRow)
                .where(StrategyEventRow.version_id == version_id)
                .order_by(StrategyEventRow.created_at.desc(), StrategyEventRow.id.desc())
                .limit(1)
            ).first()
            if row is None:
                raise StoreError(f"strategy version {version_id} not found")
            return row.status

    def transition(
        self, version_id: str, status: str, actor: str, payload: dict[str, Any] | None = None
    ) -> None:
        if status == "live" or status not in STATUSES:
            raise LivePromotionRefused(
                "live is not a research status; live execution needs explicit "
                "authorization outside this engine and is disabled in this build"
            )
        current = self.status(version_id)
        if status not in TRANSITIONS[current]:
            raise StoreError(f"cannot move {version_id} from {current} to {status}")
        with Session(self.engine) as s:
            s.add(
                StrategyEventRow(
                    id=_id(),
                    version_id=version_id,
                    status=status,
                    payload=_j(payload or {}),
                    actor=actor,
                    created_at=time.time(),
                )
            )
            s.commit()
        self.audit(actor, "strategy.status", version_id, {"from": current, "to": status})

    def promote(self, version_id: str, target: str, actor: str) -> str:
        if target != "paper_candidate":
            self.audit(actor, "strategy.promotion_refused", version_id, {"target": target})
            raise LivePromotionRefused(
                f"promotion to {target!r} is refused: research can only nominate a "
                "paper_candidate; live trading requires explicit authorization and is "
                "disabled in this build"
            )
        self.transition(
            version_id, "paper_candidate", actor, {"note": "nominated for paper trading review"}
        )
        return "paper_candidate"

    def strategy(self, version_id: str) -> dict[str, Any]:
        with Session(self.engine) as s:
            row = s.get(StrategyVersionRow, version_id)
            if row is None:
                raise StoreError(f"strategy version {version_id} not found")
            return self._version(row, s)

    def lineage(self, strategy_id: str) -> list[dict[str, Any]]:
        with Session(self.engine) as s:
            rows = s.scalars(
                select(StrategyVersionRow)
                .where(StrategyVersionRow.strategy_id == strategy_id)
                .order_by(StrategyVersionRow.created_at)
            ).all()
            return [self._version(r, s) for r in rows]

    def list_strategies(self, limit: int = 100) -> list[dict[str, Any]]:
        with Session(self.engine) as s:
            rows = s.scalars(
                select(StrategyVersionRow)
                .order_by(StrategyVersionRow.created_at.desc())
                .limit(limit)
            ).all()
            return [self._version(r, s) for r in rows]

    @staticmethod
    def _version(r: StrategyVersionRow, s: Session) -> dict[str, Any]:
        events = s.scalars(
            select(StrategyEventRow)
            .where(StrategyEventRow.version_id == r.version_id)
            .order_by(StrategyEventRow.created_at, StrategyEventRow.id)
        ).all()
        return {
            "version_id": r.version_id,
            "strategy_id": r.strategy_id,
            "parents": json.loads(r.parents),
            "genome": json.loads(r.genome),
            "method": r.method,
            "seed": r.seed,
            "complexity": r.complexity,
            "created_by": r.created_by,
            "created_at": r.created_at,
            "status": events[-1].status if events else "unknown",
            "history": [
                {
                    "status": e.status,
                    "actor": e.actor,
                    "payload": json.loads(e.payload),
                    "created_at": e.created_at,
                }
                for e in events
            ],
        }

    # experiments -------------------------------------------------------------
    def record_experiment(
        self,
        *,
        kind: str,
        subject: str,
        dataset: str,
        dataset_hash: str,
        series: str,
        split: dict[str, Any],
        params: dict[str, Any],
        seed: int,
        metrics: dict[str, Any],
        verdict: str,
        reasons: list[str],
        agent: str,
        model: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        body = {
            "kind": kind,
            "subject": subject,
            "dataset": dataset,
            "dataset_hash": dataset_hash,
            "series": series,
            "split": split,
            "params": params,
            "seed": seed,
            "code_version": self._code_version,
            "model": model or {},
            "metrics": metrics,
            "verdict": verdict,
            "reasons": reasons,
        }
        record_hash = hashlib.sha256(_j(body).encode()).hexdigest()
        row = ExperimentRow(
            id=_id(),
            kind=kind,
            subject=subject,
            dataset=dataset,
            dataset_hash=dataset_hash,
            series=series,
            split=_j(split),
            params=_j(params),
            seed=int(seed),
            code_version=self._code_version,
            model=_j(model or {}),
            metrics=_j(metrics),
            verdict=verdict,
            reasons=_j(reasons),
            record_hash=record_hash,
            agent=agent,
            created_at=time.time(),
        )
        with Session(self.engine) as s:
            s.add(row)
            s.commit()
            rid = row.id
        self.audit(
            agent, f"experiment.{kind}", subject, {"verdict": verdict, "record_hash": record_hash}
        )
        return {"id": rid, "record_hash": record_hash, **body}

    def experiments(
        self, subject: str | None = None, kind: str | None = None, limit: int = 100
    ) -> list[dict[str, Any]]:
        with Session(self.engine) as s:
            q = select(ExperimentRow).order_by(ExperimentRow.created_at.desc()).limit(limit)
            if subject:
                q = q.where(ExperimentRow.subject == subject)
            if kind:
                q = q.where(ExperimentRow.kind == kind)
            return [
                {
                    "id": r.id,
                    "kind": r.kind,
                    "subject": r.subject,
                    "dataset": r.dataset,
                    "dataset_hash": r.dataset_hash,
                    "series": r.series,
                    "split": json.loads(r.split),
                    "params": json.loads(r.params),
                    "seed": r.seed,
                    "code_version": r.code_version,
                    "model": json.loads(r.model),
                    "metrics": json.loads(r.metrics),
                    "verdict": r.verdict,
                    "reasons": json.loads(r.reasons),
                    "record_hash": r.record_hash,
                    "agent": r.agent,
                    "created_at": r.created_at,
                }
                for r in s.scalars(q)
            ]

    def experiment(self, experiment_id: str) -> dict[str, Any] | None:
        with Session(self.engine) as s:
            r = s.get(ExperimentRow, experiment_id)
            if r is None:
                return None
            return {
                "id": r.id,
                "kind": r.kind,
                "subject": r.subject,
                "dataset": r.dataset,
                "dataset_hash": r.dataset_hash,
                "series": r.series,
                "split": json.loads(r.split),
                "params": json.loads(r.params),
                "seed": r.seed,
                "code_version": r.code_version,
                "model": json.loads(r.model),
                "metrics": json.loads(r.metrics),
                "verdict": r.verdict,
                "reasons": json.loads(r.reasons),
                "record_hash": r.record_hash,
                "agent": r.agent,
                "created_at": r.created_at,
            }

    def verify_experiment(self, experiment_id: str) -> bool:
        """Recompute the content hash; False means the row was altered outside the ORM."""
        with Session(self.engine) as s:
            r = s.get(ExperimentRow, experiment_id)
            if r is None:
                raise StoreError("experiment not found")
            body = {
                "kind": r.kind,
                "subject": r.subject,
                "dataset": r.dataset,
                "dataset_hash": r.dataset_hash,
                "series": r.series,
                "split": json.loads(r.split),
                "params": json.loads(r.params),
                "seed": r.seed,
                "code_version": r.code_version,
                "model": json.loads(r.model),
                "metrics": json.loads(r.metrics),
                "verdict": r.verdict,
                "reasons": json.loads(r.reasons),
            }
            return hashlib.sha256(_j(body).encode()).hexdigest() == r.record_hash

    # patterns ----------------------------------------------------------------
    def save_pattern(self, record: dict[str, Any]) -> bool:
        with Session(self.engine) as s:
            if s.get(PatternRow, record["pattern_id"]) is not None:
                return False
            s.add(
                PatternRow(
                    pattern_id=record["pattern_id"],
                    name=record["name"],
                    instrument=record["instrument"],
                    timeframe=record["timeframe"],
                    dataset=record["dataset"],
                    confidence=record["confidence"],
                    record=_j(record),
                    created_at=time.time(),
                )
            )
            s.commit()
        return True

    def patterns(
        self, name: str | None = None, min_confidence: str | None = None, limit: int = 100
    ) -> list[dict[str, Any]]:
        order = {"none": 0, "low": 1, "moderate": 2, "high": 3}
        with Session(self.engine) as s:
            q = select(PatternRow).order_by(PatternRow.created_at.desc()).limit(limit)
            if name:
                q = q.where(PatternRow.name == name)
            rows = [json.loads(r.record) for r in s.scalars(q)]
        if min_confidence:
            rows = [r for r in rows if order.get(r["confidence"], 0) >= order[min_confidence]]
        return rows

    # cycles ------------------------------------------------------------------
    def save_cycle(self, cycle_id: str, status: str, step: int, state: dict[str, Any]) -> None:
        with Session(self.engine) as s:
            row = s.get(CycleRow, cycle_id)
            now = time.time()
            if row is None:
                s.add(
                    CycleRow(
                        cycle_id=cycle_id,
                        status=status,
                        step=step,
                        state=_j(state),
                        created_at=now,
                        updated_at=now,
                    )
                )
            else:
                row.status, row.step, row.state, row.updated_at = status, step, _j(state), now
            s.commit()

    def load_cycle(self, cycle_id: str) -> dict[str, Any] | None:
        with Session(self.engine) as s:
            row = s.get(CycleRow, cycle_id)
            if row is None:
                return None
            return {
                "cycle_id": row.cycle_id,
                "status": row.status,
                "step": row.step,
                "state": json.loads(row.state),
                "created_at": row.created_at,
                "updated_at": row.updated_at,
            }

    def cycles(self, limit: int = 50) -> list[dict[str, Any]]:
        with Session(self.engine) as s:
            rows = s.scalars(
                select(CycleRow).order_by(CycleRow.created_at.desc()).limit(limit)
            ).all()
            return [
                {
                    "cycle_id": r.cycle_id,
                    "status": r.status,
                    "step": r.step,
                    "created_at": r.created_at,
                    "updated_at": r.updated_at,
                }
                for r in rows
            ]

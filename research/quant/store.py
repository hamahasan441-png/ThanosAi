"""Quant lab persistence: provenance, acquisitions, quality and experiments.

Tables live in the research database next to the Phase 08/09 tables
(Alembic ``0006_quant``; the M19 feed tables come from ``0010_quant_feeds``
the M20 extension columns from ``0011_feed_extends`` and the M27 research
focus from ``0012_quant_focus``).
Evidence rows (provider events, instrument versions, raw objects,
provenance, assessments, experiments, dependencies, results, comparisons,
feed segments, feed gaps, feed snapshots, research focus changes) refuse
update and delete.
Acquisitions, chunks, runs and feeds are operational and mutable, with
optimistic concurrency.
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
    Boolean,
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
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, declared_attr, mapped_column
from sqlalchemy.orm.exc import StaleDataError

from ai.core.schema_upgrade import SchemaUpgradeError
from ai.core.schema_upgrade import add_missing_columns as _add_missing_columns


class QuantStoreError(ValueError):
    pass


class QuantBase(DeclarativeBase):
    pass


class _Versioned:
    row_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)

    @declared_attr.directive
    def __mapper_args__(cls) -> dict[str, Any]:  # noqa: N805
        return {"version_id_col": cls.__table__.c.row_version}  # type: ignore[attr-defined]


class ProviderEventRow(QuantBase):
    __tablename__ = "quant_provider_events"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    provider_id: Mapped[str] = mapped_column(String(32), index=True)
    kind: Mapped[str] = mapped_column(String(24))
    acquisition_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    http_status: Mapped[int | None] = mapped_column(Integer, nullable=True)
    detail: Mapped[str] = mapped_column(Text)
    live: Mapped[bool] = mapped_column(Boolean)
    created_at: Mapped[float] = mapped_column(Float, index=True)


class InstrumentVersionRow(QuantBase):
    __tablename__ = "quant_instrument_versions"
    __table_args__ = (
        UniqueConstraint("symbol", "metadata_version", name="uq_quant_instrument_version"),
    )
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    symbol: Mapped[str] = mapped_column(String(32), index=True)
    metadata_version: Mapped[str] = mapped_column(String(32))
    record: Mapped[str] = mapped_column(Text)
    created_at: Mapped[float] = mapped_column(Float)


class AcquisitionRow(_Versioned, QuantBase):
    __tablename__ = "quant_acquisitions"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    idempotency_key: Mapped[str] = mapped_column(String(64), unique=True)
    provider_id: Mapped[str] = mapped_column(String(32), index=True)
    instrument: Mapped[str] = mapped_column(String(32), index=True)
    provider_symbol: Mapped[str] = mapped_column(String(32))
    timeframe: Mapped[str] = mapped_column(String(8))
    start: Mapped[int] = mapped_column(Integer)
    end: Mapped[int] = mapped_column(Integer)
    options: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(24), index=True)
    cancel_requested: Mapped[bool] = mapped_column(Boolean, default=False)
    chunks_total: Mapped[int] = mapped_column(Integer)
    chunks_done: Mapped[int] = mapped_column(Integer, default=0)
    rows: Mapped[int] = mapped_column(Integer, default=0)
    raw_bytes: Mapped[int] = mapped_column(Integer, default=0)
    report: Mapped[str] = mapped_column(Text, default="{}")
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    dataset_id: Mapped[str | None] = mapped_column(String(80), nullable=True)
    dataset_version: Mapped[str | None] = mapped_column(String(40), nullable=True)
    requested_by: Mapped[str] = mapped_column(String(80))
    workflow_run_id: Mapped[str | None] = mapped_column(String(40), nullable=True)
    live: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[float] = mapped_column(Float, index=True)
    updated_at: Mapped[float] = mapped_column(Float)
    started_at: Mapped[float | None] = mapped_column(Float, nullable=True)
    finished_at: Mapped[float | None] = mapped_column(Float, nullable=True)


class ChunkRow(_Versioned, QuantBase):
    __tablename__ = "quant_acquisition_chunks"
    __table_args__ = (UniqueConstraint("acquisition_id", "seq", name="uq_quant_chunk_seq"),)
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    acquisition_id: Mapped[str] = mapped_column(String(32), index=True)
    seq: Mapped[int] = mapped_column(Integer)
    start: Mapped[int] = mapped_column(Integer)
    end: Mapped[int] = mapped_column(Integer)
    key: Mapped[str] = mapped_column(String(80))
    # pending | done | no_data | failed | rate_limited | invalid
    status: Mapped[str] = mapped_column(String(16), index=True)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    raw_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    http_status: Mapped[int | None] = mapped_column(Integer, nullable=True)
    reason: Mapped[str] = mapped_column(Text, default="")
    rows: Mapped[int] = mapped_column(Integer, default=0)
    invalid: Mapped[int] = mapped_column(Integer, default=0)
    out_of_range: Mapped[int] = mapped_column(Integer, default=0)
    meta: Mapped[str] = mapped_column(Text, default="{}")
    updated_at: Mapped[float] = mapped_column(Float)


class RawObjectRow(QuantBase):
    __tablename__ = "quant_raw_objects"
    sha256: Mapped[str] = mapped_column(String(64), primary_key=True)
    provider_id: Mapped[str] = mapped_column(String(32))
    path: Mapped[str] = mapped_column(String(255))
    bytes: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[float] = mapped_column(Float)


class ProvenanceRow(QuantBase):
    __tablename__ = "quant_dataset_provenance"
    id: Mapped[str] = mapped_column(String(128), primary_key=True)  # dataset_id@version
    dataset_id: Mapped[str] = mapped_column(String(80), index=True)
    version: Mapped[str] = mapped_column(String(40))
    instrument: Mapped[str] = mapped_column(String(32), index=True)
    timeframe: Mapped[str] = mapped_column(String(8))
    provider_id: Mapped[str] = mapped_column(String(32), index=True)
    source_id: Mapped[str] = mapped_column(String(255))
    acquisition_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    parameters: Mapped[str] = mapped_column(Text)
    normalization_version: Mapped[str] = mapped_column(String(16))
    validation_version: Mapped[str] = mapped_column(String(16))
    raw_hash: Mapped[str] = mapped_column(String(64))
    normalized_hash: Mapped[str] = mapped_column(String(64))
    code_version: Mapped[str] = mapped_column(String(64))
    instrument_metadata_version: Mapped[str] = mapped_column(String(32))
    parent: Mapped[str | None] = mapped_column(String(128), nullable=True)
    relation: Mapped[str | None] = mapped_column(String(32), nullable=True)
    created_at: Mapped[float] = mapped_column(Float, index=True)


class AssessmentRow(QuantBase):
    __tablename__ = "quant_quality_assessments"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    dataset_id: Mapped[str] = mapped_column(String(80), index=True)
    version: Mapped[str] = mapped_column(String(40))
    content_hash: Mapped[str] = mapped_column(String(64))
    validation_version: Mapped[str] = mapped_column(String(16))
    state: Mapped[str] = mapped_column(String(32), index=True)
    aggregate_score: Mapped[float] = mapped_column(Float)
    record: Mapped[str] = mapped_column(Text)
    created_at: Mapped[float] = mapped_column(Float, index=True)


class ExperimentRow(QuantBase):
    __tablename__ = "quant_experiments"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    kind: Mapped[str] = mapped_column(String(32), index=True)
    config_hash: Mapped[str] = mapped_column(String(64), index=True)
    spec: Mapped[str] = mapped_column(Text)
    code_version: Mapped[str] = mapped_column(String(64))
    repeat_of: Mapped[str | None] = mapped_column(String(32), nullable=True)
    created_by: Mapped[str] = mapped_column(String(80))
    created_at: Mapped[float] = mapped_column(Float, index=True)


class DependencyRow(QuantBase):
    __tablename__ = "quant_experiment_dependencies"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    experiment_id: Mapped[str] = mapped_column(String(32), index=True)
    dataset_id: Mapped[str] = mapped_column(String(80), index=True)
    version: Mapped[str] = mapped_column(String(40))
    content_hash: Mapped[str] = mapped_column(String(64))
    assessment_id: Mapped[str | None] = mapped_column(String(32), nullable=True)


class RunRow(_Versioned, QuantBase):
    __tablename__ = "quant_runs"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    experiment_id: Mapped[str] = mapped_column(String(32), index=True)
    status: Mapped[str] = mapped_column(String(24), index=True)
    units_total: Mapped[int] = mapped_column(Integer)
    units_done: Mapped[int] = mapped_column(Integer, default=0)
    state: Mapped[str] = mapped_column(Text, default="{}")
    cancel_requested: Mapped[bool] = mapped_column(Boolean, default=False)
    workflow_run_id: Mapped[str | None] = mapped_column(String(40), nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    requested_by: Mapped[str] = mapped_column(String(80))
    created_at: Mapped[float] = mapped_column(Float, index=True)
    updated_at: Mapped[float] = mapped_column(Float)
    started_at: Mapped[float | None] = mapped_column(Float, nullable=True)
    finished_at: Mapped[float | None] = mapped_column(Float, nullable=True)


class ResultRow(QuantBase):
    __tablename__ = "quant_results"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    run_id: Mapped[str] = mapped_column(String(32), unique=True)
    experiment_id: Mapped[str] = mapped_column(String(32), index=True)
    config_hash: Mapped[str] = mapped_column(String(64), index=True)
    result_hash: Mapped[str] = mapped_column(String(64))
    record: Mapped[str] = mapped_column(Text)
    environment: Mapped[str] = mapped_column(Text)
    created_at: Mapped[float] = mapped_column(Float)


class ComparisonRow(QuantBase):
    __tablename__ = "quant_comparisons"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    experiment_ids: Mapped[str] = mapped_column(Text)
    compatible: Mapped[bool] = mapped_column(Boolean)
    record: Mapped[str] = mapped_column(Text)
    created_at: Mapped[float] = mapped_column(Float)


class FeedRow(_Versioned, QuantBase):
    """A live feed (M19): keeps one instrument and timeframe current."""

    __tablename__ = "quant_feeds"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    provider_id: Mapped[str] = mapped_column(String(32), index=True)
    instrument: Mapped[str] = mapped_column(String(32), index=True)
    provider_symbol: Mapped[str] = mapped_column(String(32))
    timeframe: Mapped[str] = mapped_column(String(8))
    status: Mapped[str] = mapped_column(String(16), index=True)  # active, paused, stopped
    start: Mapped[int] = mapped_column(Integer)
    cursor: Mapped[int] = mapped_column(Integer)  # everything before it is recorded
    poll_s: Mapped[float] = mapped_column(Float)
    snapshot_every_s: Mapped[float] = mapped_column(Float)
    settle_s: Mapped[int] = mapped_column(Integer)
    align_s: Mapped[int] = mapped_column(Integer)
    max_segment_s: Mapped[int] = mapped_column(Integer)
    schedule_id: Mapped[str | None] = mapped_column(String(40), nullable=True)
    acquisition_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    segment_attempts: Mapped[int] = mapped_column(Integer, default=0)
    segments: Mapped[int] = mapped_column(Integer, default=0)
    rows: Mapped[int] = mapped_column(Integer, default=0)
    gaps: Mapped[int] = mapped_column(Integer, default=0)
    snapshots: Mapped[int] = mapped_column(Integer, default=0)
    rows_at_snapshot: Mapped[int] = mapped_column(Integer, default=0)
    last_snapshot: Mapped[str | None] = mapped_column(String(128), nullable=True)
    last_snapshot_at: Mapped[float | None] = mapped_column(Float, nullable=True)
    snapshot_requested: Mapped[bool] = mapped_column(Boolean, default=False)
    last_poll_at: Mapped[float | None] = mapped_column(Float, nullable=True)
    last_progress_at: Mapped[float | None] = mapped_column(Float, nullable=True)
    last_note: Mapped[str] = mapped_column(Text, default="")
    lease_owner: Mapped[str | None] = mapped_column(String(80), nullable=True)
    lease_until: Mapped[float | None] = mapped_column(Float, nullable=True)
    requested_by: Mapped[str] = mapped_column(String(80))
    created_at: Mapped[float] = mapped_column(Float, index=True)
    updated_at: Mapped[float] = mapped_column(Float)
    stopped_at: Mapped[float | None] = mapped_column(Float, nullable=True)
    # M20: an extension feed continues an existing dataset version ("id@version")
    # and, with ``until``, stops at a fixed historical bound.
    extends: Mapped[str | None] = mapped_column(String(200), nullable=True)
    until: Mapped[int | None] = mapped_column(Integer, nullable=True)


class FeedSegmentRow(QuantBase):
    """One recorded range of a feed: the acquisition that fetched it."""

    __tablename__ = "quant_feed_segments"
    __table_args__ = (UniqueConstraint("feed_id", "seq", name="uq_quant_feed_segment_seq"),)
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    feed_id: Mapped[str] = mapped_column(String(32), index=True)
    seq: Mapped[int] = mapped_column(Integer)
    acquisition_id: Mapped[str] = mapped_column(String(32))
    start: Mapped[int] = mapped_column(Integer)
    end: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(16))
    rows: Mapped[int] = mapped_column(Integer)
    invalid: Mapped[int] = mapped_column(Integer)
    gaps: Mapped[int] = mapped_column(Integer)
    raw_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    recorded_at: Mapped[float] = mapped_column(Float)


class FeedGapRow(QuantBase):
    """A range a feed did not receive. Recorded, never filled."""

    __tablename__ = "quant_feed_gaps"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    feed_id: Mapped[str] = mapped_column(String(32), index=True)
    segment_seq: Mapped[int] = mapped_column(Integer)
    start: Mapped[int] = mapped_column(Integer)
    end: Mapped[int] = mapped_column(Integer)
    kind: Mapped[str] = mapped_column(String(16))
    reason: Mapped[str] = mapped_column(Text)
    recorded_at: Mapped[float] = mapped_column(Float)


class FeedSnapshotRow(QuantBase):
    """A feed's rows up to its cursor, registered as an immutable dataset version."""

    __tablename__ = "quant_feed_snapshots"
    id: Mapped[str] = mapped_column(String(128), primary_key=True)  # dataset_id@version
    feed_id: Mapped[str] = mapped_column(String(32), index=True)
    seq: Mapped[int] = mapped_column(Integer)
    dataset_id: Mapped[str] = mapped_column(String(80))
    version: Mapped[str] = mapped_column(String(40))
    rows: Mapped[int] = mapped_column(Integer)
    start: Mapped[int] = mapped_column(Integer)
    end: Mapped[int] = mapped_column(Integer)
    segments: Mapped[int] = mapped_column(Integer)
    gaps: Mapped[int] = mapped_column(Integer)
    quality_state: Mapped[str] = mapped_column(String(32))
    assessment_id: Mapped[str] = mapped_column(String(32))
    raw_hash: Mapped[str] = mapped_column(String(64))
    parent: Mapped[str | None] = mapped_column(String(128), nullable=True)
    requested_by: Mapped[str] = mapped_column(String(80))
    created_at: Mapped[float] = mapped_column(Float)


class FocusRow(QuantBase):
    """M27: one change of the research focus; the newest row is the focus in force."""

    __tablename__ = "quant_focus"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    seq: Mapped[int] = mapped_column(Integer, unique=True)
    targets: Mapped[str] = mapped_column(Text)
    actor: Mapped[str] = mapped_column(String(80))
    created_at: Mapped[float] = mapped_column(Float)


class QuantTestRow(_Versioned, QuantBase):
    """WP2: one test-bench request and its progress (mutable, optimistic lock)."""

    __tablename__ = "quant_tests"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    request_hash: Mapped[str] = mapped_column(String(64), index=True)
    instrument: Mapped[str] = mapped_column(String(32), index=True)
    timeframe: Mapped[str] = mapped_column(String(8))
    kind: Mapped[str] = mapped_column(String(16), index=True)  # strategy | data
    origin: Mapped[str] = mapped_column(String(16), index=True)  # human | system
    depth: Mapped[str] = mapped_column(String(16))
    status: Mapped[str] = mapped_column(String(24), index=True)
    stage: Mapped[str] = mapped_column(String(24))
    progress: Mapped[float] = mapped_column(Float, default=0.0)
    request: Mapped[str] = mapped_column(Text)
    plan: Mapped[str] = mapped_column(Text, default="{}")
    strategy: Mapped[str | None] = mapped_column(Text, nullable=True)
    acquisition_ids: Mapped[str] = mapped_column(Text, default="[]")
    dataset_refs: Mapped[str] = mapped_column(Text, default="[]")
    state: Mapped[str] = mapped_column(Text, default="{}")
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    workflow_run_id: Mapped[str | None] = mapped_column(String(40), nullable=True)
    report_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    requested_by: Mapped[str] = mapped_column(String(80))
    created_at: Mapped[float] = mapped_column(Float, index=True)
    updated_at: Mapped[float] = mapped_column(Float)
    finished_at: Mapped[float | None] = mapped_column(Float, nullable=True)


class QuantTestReportRow(QuantBase):
    """WP2: one write-once, hashed test report. Never updated or deleted."""

    __tablename__ = "quant_test_reports"
    __table_args__ = (UniqueConstraint("test_id", name="uq_quant_test_report_test"),)
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    test_id: Mapped[str] = mapped_column(String(32), index=True)
    request_hash: Mapped[str] = mapped_column(String(64), index=True)
    report_hash: Mapped[str] = mapped_column(String(64), unique=True)
    deterministic_hash: Mapped[str] = mapped_column(String(64), index=True)
    created_at: Mapped[float] = mapped_column(Float, index=True)
    instrument: Mapped[str] = mapped_column(String(32), index=True)
    timeframe: Mapped[str] = mapped_column(String(8))
    kind: Mapped[str] = mapped_column(String(16))
    verdict: Mapped[str] = mapped_column(String(32))
    outcome: Mapped[str] = mapped_column(String(24), default="")
    origin: Mapped[str] = mapped_column(String(16))
    body: Mapped[str] = mapped_column(Text)


IMMUTABLE = (
    FocusRow,
    QuantTestReportRow,
    FeedSegmentRow,
    FeedGapRow,
    FeedSnapshotRow,
    ProviderEventRow,
    InstrumentVersionRow,
    RawObjectRow,
    ProvenanceRow,
    AssessmentRow,
    ExperimentRow,
    DependencyRow,
    ResultRow,
    ComparisonRow,
)


def _refuse(mapper: Any, connection: Any, target: Any) -> None:
    raise QuantStoreError(f"{type(target).__name__} records are immutable")


for _m in IMMUTABLE:
    event.listen(_m, "before_update", _refuse)
    event.listen(_m, "before_delete", _refuse)


def new_id(prefix: str = "") -> str:
    return prefix + uuid.uuid4().hex[: 32 - len(prefix)]


def dumps(value: Any) -> str:
    return json.dumps(value, sort_keys=True, default=_default)


def _default(o: Any) -> Any:
    import numpy as np

    if isinstance(o, np.generic):
        return o.item()
    if isinstance(o, np.ndarray):
        return o.tolist()
    return str(o)


def loads(text: str | None) -> Any:
    return json.loads(text) if text else None


def digest(value: Any) -> str:
    return hashlib.sha256(dumps(value).encode()).hexdigest()


def add_missing_columns(engine: Any, metadata: Any) -> list[str]:
    """The shared additive SQLite upgrade (``ai.core.schema_upgrade``), with
    its refusal raised as ``QuantStoreError`` as before."""
    try:
        return _add_missing_columns(engine, metadata)
    except SchemaUpgradeError as exc:
        raise QuantStoreError(str(exc)) from exc


class QuantStore:
    def __init__(self, url: str, *, create: bool = True) -> None:
        connect = {"check_same_thread": False} if url.startswith("sqlite") else {}
        self.engine = create_engine(url, connect_args=connect, pool_pre_ping=True)
        if create:
            QuantBase.metadata.create_all(self.engine)
            add_missing_columns(self.engine, QuantBase.metadata)

    @contextmanager
    def tx(self) -> Iterator[Session]:
        with Session(self.engine, expire_on_commit=False) as s:
            yield s
            s.commit()

    def retry(self, fn: Any, attempts: int = 5) -> Any:
        for i in range(attempts):
            try:
                return fn()
            except StaleDataError:
                if i == attempts - 1:
                    raise
                time.sleep(0.01 * (i + 1))
        return None

    # provider health ---------------------------------------------------------
    def provider_event(
        self,
        provider_id: str,
        kind: str,
        *,
        acquisition_id: str | None,
        http_status: int | None,
        detail: str,
        live: bool,
    ) -> None:
        with self.tx() as s:
            s.add(
                ProviderEventRow(
                    id=new_id(),
                    provider_id=provider_id,
                    kind=kind,
                    acquisition_id=acquisition_id,
                    http_status=http_status,
                    detail=detail[:2000],
                    live=live,
                    created_at=time.time(),
                )
            )

    def provider_history(self, provider_id: str, limit: int = 50) -> list[dict[str, Any]]:
        with self.tx() as s:
            rows = s.scalars(
                select(ProviderEventRow)
                .where(ProviderEventRow.provider_id == provider_id)
                .order_by(ProviderEventRow.created_at.desc())
                .limit(limit)
            ).all()
            return [
                {
                    "kind": r.kind,
                    "acquisition_id": r.acquisition_id,
                    "http_status": r.http_status,
                    "detail": r.detail,
                    "live": r.live,
                    "at": r.created_at,
                }
                for r in rows
            ]

    def provider_summary(self, provider_id: str) -> dict[str, Any]:
        with self.tx() as s:

            def last(kinds: tuple[str, ...], live_only: bool = False) -> ProviderEventRow | None:
                q = select(ProviderEventRow).where(
                    ProviderEventRow.provider_id == provider_id, ProviderEventRow.kind.in_(kinds)
                )
                if live_only:
                    q = q.where(ProviderEventRow.live.is_(True))
                return s.scalars(q.order_by(ProviderEventRow.created_at.desc()).limit(1)).first()

            ok = last(("success",))
            live_ok = last(("success",), live_only=True)
            bad = last(("failure", "rate_limited"))
            partial = last(("partial",))
            return {
                "last_success_at": ok.created_at if ok else None,
                "last_success_detail": ok.detail if ok else None,
                "last_failure_at": bad.created_at if bad else None,
                "last_failure_kind": bad.kind if bad else None,
                "last_failure_detail": bad.detail if bad else None,
                "last_partial_at": partial.created_at if partial else None,
                "live_tested": live_ok is not None,
                "live_tested_at": live_ok.created_at if live_ok else None,
            }

    # instruments ---------------------------------------------------------------
    def record_instruments(self, records: list[dict[str, Any]], version: str) -> int:
        added = 0
        with self.tx() as s:
            for r in records:
                exists = s.scalars(
                    select(InstrumentVersionRow).where(
                        InstrumentVersionRow.symbol == r["symbol"],
                        InstrumentVersionRow.metadata_version == version,
                    )
                ).first()
                if exists is None:
                    s.add(
                        InstrumentVersionRow(
                            id=new_id(),
                            symbol=r["symbol"],
                            metadata_version=version,
                            record=dumps(r),
                            created_at=time.time(),
                        )
                    )
                    added += 1
        return added

    def instrument_versions(self, symbol: str) -> list[dict[str, Any]]:
        with self.tx() as s:
            rows = s.scalars(
                select(InstrumentVersionRow)
                .where(InstrumentVersionRow.symbol == symbol)
                .order_by(InstrumentVersionRow.created_at)
            ).all()
            return [
                {"metadata_version": r.metadata_version, "recorded_at": r.created_at} for r in rows
            ]

    # acquisitions ------------------------------------------------------------
    @staticmethod
    def acquisition_dict(r: AcquisitionRow) -> dict[str, Any]:
        return {
            "acquisition_id": r.id,
            "provider_id": r.provider_id,
            "instrument": r.instrument,
            "provider_symbol": r.provider_symbol,
            "timeframe": r.timeframe,
            "start": r.start,
            "end": r.end,
            "options": loads(r.options),
            "status": r.status,
            "cancel_requested": r.cancel_requested,
            "chunks_total": r.chunks_total,
            "chunks_done": r.chunks_done,
            "rows": r.rows,
            "raw_bytes": r.raw_bytes,
            "report": loads(r.report) or {},
            "error": r.error,
            "dataset_id": r.dataset_id,
            "dataset_version": r.dataset_version,
            "requested_by": r.requested_by,
            "workflow_run_id": r.workflow_run_id,
            "live": r.live,
            "created_at": r.created_at,
            "updated_at": r.updated_at,
            "started_at": r.started_at,
            "finished_at": r.finished_at,
            "idempotency_key": r.idempotency_key,
        }

    def acquisition(self, acquisition_id: str) -> dict[str, Any] | None:
        with self.tx() as s:
            r = s.get(AcquisitionRow, acquisition_id)
            return self.acquisition_dict(r) if r else None

    def acquisition_by_key(self, key: str) -> dict[str, Any] | None:
        with self.tx() as s:
            r = s.scalars(
                select(AcquisitionRow).where(AcquisitionRow.idempotency_key == key)
            ).first()
            return self.acquisition_dict(r) if r else None

    def acquisitions(
        self, status: str | None = None, instrument: str | None = None, limit: int = 50
    ) -> list[dict[str, Any]]:
        with self.tx() as s:
            q = select(AcquisitionRow).order_by(AcquisitionRow.created_at.desc()).limit(limit)
            if status:
                q = q.where(AcquisitionRow.status == status)
            if instrument:
                q = q.where(AcquisitionRow.instrument == instrument)
            return [self.acquisition_dict(r) for r in s.scalars(q)]

    def count_acquisitions(self, statuses: tuple[str, ...]) -> int:
        with self.tx() as s:
            return int(
                s.scalar(
                    select(func.count())
                    .select_from(AcquisitionRow)
                    .where(AcquisitionRow.status.in_(statuses))
                )
                or 0
            )

    def update_acquisition(self, acquisition_id: str, **fields: Any) -> dict[str, Any]:
        def op() -> dict[str, Any]:
            with self.tx() as s:
                r = s.get(AcquisitionRow, acquisition_id)
                if r is None:
                    raise QuantStoreError(f"acquisition {acquisition_id} not found")
                for k, v in fields.items():
                    setattr(r, k, dumps(v) if k in ("report", "options") else v)
                r.updated_at = time.time()
                s.flush()
                return self.acquisition_dict(r)

        return self.retry(op)

    def chunks(self, acquisition_id: str) -> list[dict[str, Any]]:
        with self.tx() as s:
            rows = s.scalars(
                select(ChunkRow)
                .where(ChunkRow.acquisition_id == acquisition_id)
                .order_by(ChunkRow.seq)
            ).all()
            return [
                {
                    "seq": r.seq,
                    "start": r.start,
                    "end": r.end,
                    "key": r.key,
                    "status": r.status,
                    "attempts": r.attempts,
                    "raw_sha256": r.raw_sha256,
                    "http_status": r.http_status,
                    "reason": r.reason,
                    "rows": r.rows,
                    "invalid": r.invalid,
                    "out_of_range": r.out_of_range,
                    "meta": loads(r.meta) or {},
                }
                for r in rows
            ]

    def update_chunk(self, acquisition_id: str, seq: int, **fields: Any) -> None:
        def op() -> None:
            with self.tx() as s:
                r = s.scalars(
                    select(ChunkRow).where(
                        ChunkRow.acquisition_id == acquisition_id, ChunkRow.seq == seq
                    )
                ).one()
                for k, v in fields.items():
                    setattr(r, k, dumps(v) if k == "meta" else v)
                r.updated_at = time.time()

        self.retry(op)

    def raw_object(self, sha: str, provider_id: str, path: str, size: int) -> None:
        with self.tx() as s:
            if s.get(RawObjectRow, sha) is None:
                s.add(
                    RawObjectRow(
                        sha256=sha,
                        provider_id=provider_id,
                        path=path,
                        bytes=size,
                        created_at=time.time(),
                    )
                )

    # provenance & quality --------------------------------------------------------
    def add_provenance(self, record: dict[str, Any]) -> bool:
        key = f"{record['dataset_id']}@{record['version']}"
        with self.tx() as s:
            if s.get(ProvenanceRow, key) is not None:
                return False
            s.add(
                ProvenanceRow(
                    id=key,
                    created_at=time.time(),
                    **{k: (dumps(v) if k == "parameters" else v) for k, v in record.items()},
                )
            )
            return True

    @staticmethod
    def _prov(r: ProvenanceRow) -> dict[str, Any]:
        return {
            "dataset": r.id,
            "dataset_id": r.dataset_id,
            "version": r.version,
            "instrument": r.instrument,
            "timeframe": r.timeframe,
            "provider_id": r.provider_id,
            "source_id": r.source_id,
            "acquisition_id": r.acquisition_id,
            "parameters": loads(r.parameters),
            "normalization_version": r.normalization_version,
            "validation_version": r.validation_version,
            "raw_hash": r.raw_hash,
            "normalized_hash": r.normalized_hash,
            "code_version": r.code_version,
            "instrument_metadata_version": r.instrument_metadata_version,
            "parent": r.parent,
            "relation": r.relation,
            "created_at": r.created_at,
        }

    def provenance(self, dataset_id: str, version: str) -> dict[str, Any] | None:
        with self.tx() as s:
            r = s.get(ProvenanceRow, f"{dataset_id}@{version}")
            return self._prov(r) if r else None

    def provenance_children(self, dataset_id: str, version: str) -> list[dict[str, Any]]:
        with self.tx() as s:
            rows = s.scalars(
                select(ProvenanceRow).where(ProvenanceRow.parent == f"{dataset_id}@{version}")
            ).all()
            return [self._prov(r) for r in rows]

    def add_assessment(self, dataset_id: str, version: str, record: dict[str, Any]) -> str:
        aid = new_id()
        with self.tx() as s:
            s.add(
                AssessmentRow(
                    id=aid,
                    dataset_id=dataset_id,
                    version=version,
                    content_hash=record["content_hash"],
                    validation_version=record["validation_version"],
                    state=record["state"],
                    aggregate_score=float(record["aggregate_score"]),
                    record=dumps(record),
                    created_at=time.time(),
                )
            )
        return aid

    def latest_assessment(self, dataset_id: str, version: str) -> dict[str, Any] | None:
        with self.tx() as s:
            r = s.scalars(
                select(AssessmentRow)
                .where(AssessmentRow.dataset_id == dataset_id, AssessmentRow.version == version)
                .order_by(AssessmentRow.created_at.desc())
                .limit(1)
            ).first()
            if r is None:
                return None
            return {"assessment_id": r.id, "created_at": r.created_at, **loads(r.record)}

    def assessment_states(self) -> dict[str, str]:
        """Latest state per dataset@version."""
        with self.tx() as s:
            rows = s.execute(
                select(
                    AssessmentRow.dataset_id,
                    AssessmentRow.version,
                    AssessmentRow.state,
                    AssessmentRow.created_at,
                ).order_by(AssessmentRow.created_at)
            ).all()
        return {f"{d}@{v}": st for d, v, st, _ in rows}

    # experiments -------------------------------------------------------------
    def add_experiment(
        self,
        *,
        name: str,
        kind: str,
        config_hash: str,
        spec: dict[str, Any],
        code_version: str,
        created_by: str,
        dependencies: list[dict[str, Any]],
    ) -> dict[str, Any]:
        with self.tx() as s:
            first = s.scalars(
                select(ExperimentRow)
                .where(ExperimentRow.config_hash == config_hash)
                .order_by(ExperimentRow.created_at)
                .limit(1)
            ).first()
            eid = new_id("qx_")
            s.add(
                ExperimentRow(
                    id=eid,
                    name=name,
                    kind=kind,
                    config_hash=config_hash,
                    spec=dumps(spec),
                    code_version=code_version,
                    repeat_of=first.id if first else None,
                    created_by=created_by,
                    created_at=time.time(),
                )
            )
            for d in dependencies:
                s.add(DependencyRow(id=new_id(), experiment_id=eid, **d))
        exp = self.experiment(eid)
        assert exp is not None
        return exp

    def experiment(self, experiment_id: str) -> dict[str, Any] | None:
        with self.tx() as s:
            r = s.get(ExperimentRow, experiment_id)
            if r is None:
                return None
            deps = s.scalars(
                select(DependencyRow).where(DependencyRow.experiment_id == experiment_id)
            ).all()
            return {
                "experiment_id": r.id,
                "name": r.name,
                "kind": r.kind,
                "config_hash": r.config_hash,
                "spec": loads(r.spec),
                "code_version": r.code_version,
                "repeat_of": r.repeat_of,
                "created_by": r.created_by,
                "created_at": r.created_at,
                "dependencies": [
                    {
                        "dataset_id": d.dataset_id,
                        "version": d.version,
                        "content_hash": d.content_hash,
                        "assessment_id": d.assessment_id,
                    }
                    for d in deps
                ],
            }

    def experiments(self, kind: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
        with self.tx() as s:
            q = select(ExperimentRow).order_by(ExperimentRow.created_at.desc()).limit(limit)
            if kind:
                q = q.where(ExperimentRow.kind == kind)
            return [
                {
                    "experiment_id": r.id,
                    "name": r.name,
                    "kind": r.kind,
                    "config_hash": r.config_hash,
                    "repeat_of": r.repeat_of,
                    "created_at": r.created_at,
                }
                for r in s.scalars(q)
            ]

    def dependents(self, dataset_id: str, version: str) -> list[str]:
        """Experiments that used this exact dataset version."""
        with self.tx() as s:
            rows = s.scalars(
                select(DependencyRow.experiment_id).where(
                    DependencyRow.dataset_id == dataset_id, DependencyRow.version == version
                )
            ).all()
        return sorted(set(rows))

    def provenance_all(self) -> dict[str, dict[str, Any]]:
        with self.tx() as s:
            return {r.id: self._prov(r) for r in s.scalars(select(ProvenanceRow))}

    def distinct_configs(self) -> int:
        with self.tx() as s:
            return int(s.scalar(select(func.count(func.distinct(ExperimentRow.config_hash)))) or 0)

    # runs --------------------------------------------------------------------
    @staticmethod
    def run_dict(r: RunRow) -> dict[str, Any]:
        state = loads(r.state) or {}
        return {
            "run_id": r.id,
            "experiment_id": r.experiment_id,
            "status": r.status,
            "units_total": r.units_total,
            "units_done": r.units_done,
            "cancel_requested": r.cancel_requested,
            "workflow_run_id": r.workflow_run_id,
            "error": r.error,
            "requested_by": r.requested_by,
            "created_at": r.created_at,
            "updated_at": r.updated_at,
            "started_at": r.started_at,
            "finished_at": r.finished_at,
            "warnings": state.get("warnings", []),
        }

    def add_run(self, experiment_id: str, units: int, requested_by: str) -> dict[str, Any]:
        now = time.time()
        with self.tx() as s:
            r = RunRow(
                id=new_id("qr_"),
                experiment_id=experiment_id,
                status="queued",
                units_total=units,
                units_done=0,
                state="{}",
                cancel_requested=False,
                requested_by=requested_by,
                created_at=now,
                updated_at=now,
            )
            s.add(r)
            s.flush()
            return self.run_dict(r)

    def run(self, run_id: str, with_state: bool = False) -> dict[str, Any] | None:
        with self.tx() as s:
            r = s.get(RunRow, run_id)
            if r is None:
                return None
            d = self.run_dict(r)
            if with_state:
                d["state"] = loads(r.state) or {}
            return d

    def runs(self, experiment_id: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
        with self.tx() as s:
            q = select(RunRow).order_by(RunRow.created_at.desc()).limit(limit)
            if experiment_id:
                q = q.where(RunRow.experiment_id == experiment_id)
            return [self.run_dict(r) for r in s.scalars(q)]

    def count_runs(self, statuses: tuple[str, ...]) -> int:
        with self.tx() as s:
            return int(
                s.scalar(
                    select(func.count()).select_from(RunRow).where(RunRow.status.in_(statuses))
                )
                or 0
            )

    def update_run(self, run_id: str, **fields: Any) -> dict[str, Any]:
        def op() -> dict[str, Any]:
            with self.tx() as s:
                r = s.get(RunRow, run_id)
                if r is None:
                    raise QuantStoreError(f"run {run_id} not found")
                for k, v in fields.items():
                    setattr(r, k, dumps(v) if k == "state" else v)
                r.updated_at = time.time()
                s.flush()
                return self.run_dict(r)

        return self.retry(op)

    def add_result(
        self,
        run_id: str,
        experiment_id: str,
        config_hash: str,
        record: dict[str, Any],
        environment: dict[str, Any],
    ) -> dict[str, Any]:
        result_hash = digest(record)
        with self.tx() as s:
            existing = s.scalars(select(ResultRow).where(ResultRow.run_id == run_id)).first()
            if existing is None:
                s.add(
                    ResultRow(
                        id=new_id(),
                        run_id=run_id,
                        experiment_id=experiment_id,
                        config_hash=config_hash,
                        result_hash=result_hash,
                        record=dumps(record),
                        environment=dumps(environment),
                        created_at=time.time(),
                    )
                )
        out = self.result(run_id)
        assert out is not None
        return out

    def result(self, run_id: str) -> dict[str, Any] | None:
        with self.tx() as s:
            r = s.scalars(select(ResultRow).where(ResultRow.run_id == run_id)).first()
            if r is None:
                return None
            return {
                "run_id": r.run_id,
                "experiment_id": r.experiment_id,
                "config_hash": r.config_hash,
                "result_hash": r.result_hash,
                "record": loads(r.record),
                "environment": loads(r.environment),
                "created_at": r.created_at,
                "hash_verified": digest(loads(r.record)) == r.result_hash,
            }

    def results_for_config(self, config_hash: str) -> list[dict[str, Any]]:
        with self.tx() as s:
            rows = s.scalars(
                select(ResultRow)
                .where(ResultRow.config_hash == config_hash)
                .order_by(ResultRow.created_at)
            ).all()
            return [
                {
                    "run_id": r.run_id,
                    "experiment_id": r.experiment_id,
                    "result_hash": r.result_hash,
                    "environment": loads(r.environment),
                    "created_at": r.created_at,
                }
                for r in rows
            ]

    # comparisons ---------------------------------------------------------------
    def add_comparison(
        self, experiment_ids: list[str], compatible: bool, record: dict[str, Any]
    ) -> str:
        cid = new_id("qc_")
        with self.tx() as s:
            s.add(
                ComparisonRow(
                    id=cid,
                    experiment_ids=dumps(experiment_ids),
                    compatible=compatible,
                    record=dumps(record),
                    created_at=time.time(),
                )
            )
        return cid

    def comparison(self, comparison_id: str) -> dict[str, Any] | None:
        with self.tx() as s:
            r = s.get(ComparisonRow, comparison_id)
            if r is None:
                return None
            return {
                "comparison_id": r.id,
                "experiment_ids": loads(r.experiment_ids),
                "compatible": r.compatible,
                "created_at": r.created_at,
                **loads(r.record),
            }

    # research focus (M27) ------------------------------------------------------
    @staticmethod
    def _focus(r: FocusRow) -> dict[str, Any]:
        return {"seq": r.seq, "targets": loads(r.targets), "set_by": r.actor,
                "set_at": r.created_at}

    def add_focus(self, targets: list[dict[str, str]], actor: str) -> dict[str, Any]:
        for attempt in range(5):
            try:
                with self.tx() as s:
                    last = s.scalar(select(func.max(FocusRow.seq))) or 0
                    row = FocusRow(id=new_id("qf_"), seq=last + 1, targets=dumps(targets),
                                   actor=actor[:80], created_at=time.time())
                    s.add(row)
                    s.flush()
                    out = self._focus(row)
                return out
            except IntegrityError:
                # Two changes took the same sequence number; the later one tries again.
                if attempt == 4:
                    raise
                time.sleep(0.01 * (attempt + 1))
        raise QuantStoreError("focus change was not recorded")

    def focus(self) -> dict[str, Any] | None:
        with self.tx() as s:
            r = s.scalars(select(FocusRow).order_by(FocusRow.seq.desc()).limit(1)).first()
            return self._focus(r) if r is not None else None

    def focus_history(self, limit: int = 20) -> list[dict[str, Any]]:
        with self.tx() as s:
            rows = s.scalars(select(FocusRow).order_by(FocusRow.seq.desc()).limit(limit))
            return [self._focus(r) for r in rows]

    # test bench (WP2) ---------------------------------------------------------
    @staticmethod
    def _test_dict(r: QuantTestRow) -> dict[str, Any]:
        return {
            "test_id": r.id,
            "request_hash": r.request_hash,
            "instrument": r.instrument,
            "timeframe": r.timeframe,
            "kind": r.kind,
            "origin": r.origin,
            "depth": r.depth,
            "status": r.status,
            "stage": r.stage,
            "progress": r.progress,
            "request": loads(r.request) or {},
            "plan": loads(r.plan) or {},
            "strategy": loads(r.strategy) if r.strategy else None,
            "acquisition_ids": loads(r.acquisition_ids) or [],
            "dataset_refs": loads(r.dataset_refs) or [],
            "state": loads(r.state) or {},
            "error": r.error,
            "workflow_run_id": r.workflow_run_id,
            "report_id": r.report_id,
            "requested_by": r.requested_by,
            "created_at": r.created_at,
            "updated_at": r.updated_at,
            "finished_at": r.finished_at,
        }

    def create_test(self, row: dict[str, Any]) -> dict[str, Any]:
        now = time.time()
        values = {k: (dumps(v) if k in ("request", "plan", "strategy", "acquisition_ids",
                                       "dataset_refs", "state") else v)
                  for k, v in row.items()}
        values.setdefault("progress", 0.0)
        with self.tx() as s:
            t = QuantTestRow(created_at=now, updated_at=now, **values)
            s.add(t)
            s.flush()
            return self._test_dict(t)

    def test(self, test_id: str) -> dict[str, Any] | None:
        with self.tx() as s:
            r = s.get(QuantTestRow, test_id)
            return self._test_dict(r) if r is not None else None

    def tests(self, limit: int = 50, status: str | None = None) -> list[dict[str, Any]]:
        with self.tx() as s:
            q = select(QuantTestRow).order_by(QuantTestRow.created_at.desc()).limit(min(limit, 200))
            if status:
                q = q.where(QuantTestRow.status == status)
            return [self._test_dict(r) for r in s.scalars(q).all()]

    def update_test(self, test_id: str, **fields: Any) -> dict[str, Any]:
        json_fields = ("request", "plan", "strategy", "acquisition_ids", "dataset_refs", "state")
        terminal = ("completed", "data_partial", "failed", "cancelled")

        def op() -> dict[str, Any]:
            with self.tx() as s:
                r = s.get(QuantTestRow, test_id)
                if r is None:
                    raise QuantStoreError(f"test {test_id} not found")
                for k, v in fields.items():
                    if k not in self._test_dict(r) and k != "status":
                        raise QuantStoreError(f"unknown test field {k}")
                    setattr(r, k, dumps(v) if k in json_fields else v)
                if fields.get("status") in terminal:
                    r.finished_at = r.finished_at or time.time()
                r.updated_at = time.time()
                s.flush()
                return self._test_dict(r)

        return self.retry(op)

    def add_test_report(
        self, *, test_id: str, request_hash: str, report_hash: str,
        deterministic_hash: str, instrument: str, timeframe: str, kind: str,
        verdict: str, outcome: str, origin: str, body: dict[str, Any],
    ) -> dict[str, Any]:
        """Write once. A second report for the same test, or the same report hash, is refused."""
        rid = new_id("qr_")
        with self.tx() as s:
            existing = s.scalars(
                select(QuantTestReportRow).where(QuantTestReportRow.test_id == test_id)
            ).first()
            if existing is not None:
                raise QuantStoreError("a report already exists for this test")
            dup = s.scalars(
                select(QuantTestReportRow).where(QuantTestReportRow.report_hash == report_hash)
            ).first()
            if dup is not None:
                raise QuantStoreError("an identical report already exists")
            row = QuantTestReportRow(
                id=rid, test_id=test_id, request_hash=request_hash, report_hash=report_hash,
                deterministic_hash=deterministic_hash, created_at=time.time(),
                instrument=instrument, timeframe=timeframe, kind=kind, verdict=verdict,
                outcome=outcome, origin=origin, body=dumps(body),
            )
            s.add(row)
            s.flush()
            return self._report_dict(row)

    @staticmethod
    def _report_dict(r: QuantTestReportRow) -> dict[str, Any]:
        return {
            "id": r.id,
            "test_id": r.test_id,
            "request_hash": r.request_hash,
            "report_hash": r.report_hash,
            "deterministic_hash": r.deterministic_hash,
            "created_at": r.created_at,
            "instrument": r.instrument,
            "timeframe": r.timeframe,
            "kind": r.kind,
            "verdict": r.verdict,
            "outcome": r.outcome,
            "origin": r.origin,
            "body": loads(r.body),
        }

    def test_report(self, report_id: str) -> dict[str, Any] | None:
        with self.tx() as s:
            r = s.get(QuantTestReportRow, report_id)
            return self._report_dict(r) if r is not None else None

    def test_report_for_test(self, test_id: str) -> dict[str, Any] | None:
        with self.tx() as s:
            r = s.scalars(
                select(QuantTestReportRow).where(QuantTestReportRow.test_id == test_id)
            ).first()
            return self._report_dict(r) if r is not None else None

    def test_reports(self, limit: int = 50) -> list[dict[str, Any]]:
        with self.tx() as s:
            rows = s.scalars(
                select(QuantTestReportRow).order_by(QuantTestReportRow.created_at.desc())
                .limit(min(limit, 200))
            ).all()
            return [self._report_dict(r) for r in rows]

    def test_counts(self) -> dict[str, int]:
        with self.tx() as s:
            running = s.scalar(
                select(func.count()).select_from(QuantTestRow)
                .where(QuantTestRow.status.in_(("queued", "running")))
            ) or 0
            rejected = s.scalar(
                select(func.count()).select_from(QuantTestReportRow)
                .where(QuantTestReportRow.outcome == "rejected")
            ) or 0
            robust = s.scalar(
                select(func.count()).select_from(QuantTestReportRow)
                .where(QuantTestReportRow.verdict.like("PAPER ELIGIBLE%"))
            ) or 0
            total = s.scalar(select(func.count()).select_from(QuantTestReportRow)) or 0
            return {"running": int(running), "rejected": int(rejected),
                    "robust": int(robust), "reports": int(total)}

    # chunk creation (used once per acquisition) ----------------------------------
    def create_acquisition(
        self, row: dict[str, Any], chunks: list[tuple[int, int, int, str]]
    ) -> dict[str, Any]:
        now = time.time()
        with self.tx() as s:
            a = AcquisitionRow(
                created_at=now,
                updated_at=now,
                chunks_done=0,
                rows=0,
                raw_bytes=0,
                report="{}",
                cancel_requested=False,
                **{k: (dumps(v) if k == "options" else v) for k, v in row.items()},
            )
            s.add(a)
            for seq, start, end, key in chunks:
                s.add(
                    ChunkRow(
                        id=new_id(),
                        acquisition_id=a.id,
                        seq=seq,
                        start=start,
                        end=end,
                        key=key,
                        status="pending",
                        attempts=0,
                        reason="",
                        rows=0,
                        invalid=0,
                        out_of_range=0,
                        meta="{}",
                        updated_at=now,
                    )
                )
            s.flush()
            return self.acquisition_dict(a)

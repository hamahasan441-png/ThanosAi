"""Trading persistence (Phase 13): ``trading_*`` tables in the research
database, next to the Phase 08-12 tables (Alembic ``0008_trading``).

Append-only tables refuse UPDATE and DELETE through the ORM: strategy
packages, eligibility events, holdout reservations and accesses, risk
profile versions, trade events, kill-switch events, MT5 messages and the
journal. The journal is hash-chained, so a removed or edited row breaks
``verify_journal``. Paper accounts and MT5 terminal rows are mutable
state, guarded by a version counter.

Experiments go to the Phase 08 ``research_experiments`` registry and
failures to Phase 08 negative knowledge; there is no second ledger.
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
    select,
)
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column

from ai.core.schema_upgrade import create_and_upgrade
from research.trading import lifecycle
from research.trading.contracts import package_version, validate_package
from research.trading.risk import validate_profile


class TradingError(ValueError):
    pass


class TradingBase(DeclarativeBase):
    pass


class PackageRow(TradingBase):
    __tablename__ = "trading_packages"
    version: Mapped[str] = mapped_column(String(64), primary_key=True)
    strategy_id: Mapped[str] = mapped_column(String(40), index=True)
    research_version_id: Mapped[str] = mapped_column(String(64))
    parent_version: Mapped[str | None] = mapped_column(String(64), nullable=True)
    name: Mapped[str] = mapped_column(String(80))
    body: Mapped[str] = mapped_column(Text)
    created_by: Mapped[str] = mapped_column(String(80))
    created_at: Mapped[float] = mapped_column(Float, index=True)


class EligibilityRow(TradingBase):
    __tablename__ = "trading_eligibility"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    version: Mapped[str] = mapped_column(String(64), index=True)
    state: Mapped[str] = mapped_column(String(48))
    evidence: Mapped[str] = mapped_column(Text)
    experiment_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    actor: Mapped[str] = mapped_column(String(80))
    created_at: Mapped[float] = mapped_column(Float, index=True)


class ReservationRow(TradingBase):
    __tablename__ = "trading_holdout_reservations"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    dataset: Mapped[str] = mapped_column(String(160), index=True)
    dataset_hash: Mapped[str] = mapped_column(String(64))
    start_index: Mapped[int] = mapped_column(Integer)
    end_index: Mapped[int] = mapped_column(Integer)
    start_time: Mapped[int] = mapped_column(Integer)
    end_time: Mapped[int] = mapped_column(Integer)
    budget: Mapped[int] = mapped_column(Integer)
    actor: Mapped[str] = mapped_column(String(80))
    created_at: Mapped[float] = mapped_column(Float)


class HoldoutAccessRow(TradingBase):
    __tablename__ = "trading_holdout_access"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    reservation_id: Mapped[str] = mapped_column(String(32), index=True)
    version: Mapped[str] = mapped_column(String(64))
    strategy_id: Mapped[str] = mapped_column(String(40), index=True)
    purpose: Mapped[str] = mapped_column(String(80))
    outcome: Mapped[str] = mapped_column(String(24))
    detail: Mapped[str] = mapped_column(Text)
    created_at: Mapped[float] = mapped_column(Float)


class RiskProfileRow(TradingBase):
    __tablename__ = "trading_risk_profiles"
    id: Mapped[str] = mapped_column(String(48), primary_key=True)
    profile_id: Mapped[str] = mapped_column(String(40), index=True)
    version: Mapped[int] = mapped_column(Integer)
    body: Mapped[str] = mapped_column(Text)
    body_hash: Mapped[str] = mapped_column(String(64))
    reason: Mapped[str] = mapped_column(Text)
    actor: Mapped[str] = mapped_column(String(80))
    created_at: Mapped[float] = mapped_column(Float)
    __table_args__ = (UniqueConstraint("profile_id", "version"),)


class PaperAccountRow(TradingBase):
    __tablename__ = "trading_paper_accounts"
    account_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    name: Mapped[str] = mapped_column(String(80))
    package_version: Mapped[str] = mapped_column(String(64), index=True)
    risk_profile: Mapped[str] = mapped_column(String(48))
    feed: Mapped[str] = mapped_column(Text)
    symbol_spec: Mapped[str] = mapped_column(Text)
    seed: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(16), index=True)
    state: Mapped[str] = mapped_column(Text)
    pause_requested: Mapped[bool] = mapped_column(Boolean, default=False)
    stop_requested: Mapped[bool] = mapped_column(Boolean, default=False)
    workflow_run_id: Mapped[str | None] = mapped_column(String(40), nullable=True)
    row_version: Mapped[int] = mapped_column(Integer, default=1)
    created_at: Mapped[float] = mapped_column(Float)
    updated_at: Mapped[float] = mapped_column(Float)
    __mapper_args__ = {"version_id_col": row_version}


class TradeEventRow(TradingBase):
    __tablename__ = "trading_trade_events"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    account_id: Mapped[str] = mapped_column(String(32), index=True)
    trade_id: Mapped[str] = mapped_column(String(64), index=True)
    seq: Mapped[int] = mapped_column(Integer)
    state: Mapped[str] = mapped_column(String(32))
    payload: Mapped[str] = mapped_column(Text)
    created_at: Mapped[float] = mapped_column(Float)
    __table_args__ = (UniqueConstraint("trade_id", "seq"),)


class KillSwitchRow(TradingBase):
    __tablename__ = "trading_kill_switch"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    scope: Mapped[str] = mapped_column(String(16))
    target: Mapped[str] = mapped_column(String(64))
    engaged: Mapped[bool] = mapped_column(Boolean)
    reason: Mapped[str] = mapped_column(Text)
    actor: Mapped[str] = mapped_column(String(80))
    created_at: Mapped[float] = mapped_column(Float, index=True)


class JournalRow(TradingBase):
    __tablename__ = "trading_journal"
    seq: Mapped[int] = mapped_column(Integer, primary_key=True)
    kind: Mapped[str] = mapped_column(String(48), index=True)
    subject: Mapped[str] = mapped_column(String(80), index=True)
    payload: Mapped[str] = mapped_column(Text)
    actor: Mapped[str] = mapped_column(String(80))
    prev_hash: Mapped[str] = mapped_column(String(64))
    entry_hash: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[float] = mapped_column(Float)


class TerminalRow(TradingBase):
    __tablename__ = "trading_mt5_terminals"
    terminal_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    paired: Mapped[bool] = mapped_column(Boolean, default=False)
    paired_by: Mapped[str | None] = mapped_column(String(80), nullable=True)
    session_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    last_seq: Mapped[int] = mapped_column(Integer, default=0)
    last_message_at: Mapped[float | None] = mapped_column(Float, nullable=True)
    clock_offset_ms: Mapped[float | None] = mapped_column(Float, nullable=True)
    protocol: Mapped[str] = mapped_column(String(16))
    state: Mapped[str] = mapped_column(Text)
    row_version: Mapped[int] = mapped_column(Integer, default=1)
    created_at: Mapped[float] = mapped_column(Float)
    __mapper_args__ = {"version_id_col": row_version}


class Mt5MessageRow(TradingBase):
    __tablename__ = "trading_mt5_messages"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    terminal_id: Mapped[str] = mapped_column(String(64), index=True)
    session_id: Mapped[str] = mapped_column(String(64))
    message_id: Mapped[str] = mapped_column(String(64), unique=True)
    seq: Mapped[int] = mapped_column(Integer)
    kind: Mapped[str] = mapped_column(String(32))
    status: Mapped[str] = mapped_column(String(24))
    reason: Mapped[str] = mapped_column(Text)
    source_time: Mapped[float | None] = mapped_column(Float, nullable=True)
    payload_hash: Mapped[str] = mapped_column(String(64))
    received_at: Mapped[float] = mapped_column(Float, index=True)


class SymbolSpecRow(TradingBase):
    """Operator-declared symbol properties, one immutable row per change.
    MT5 terminal data is kept on the terminal row and preferred when fresh."""

    __tablename__ = "trading_symbol_specs"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    symbol: Mapped[str] = mapped_column(String(32), index=True)
    body: Mapped[str] = mapped_column(Text)
    body_hash: Mapped[str] = mapped_column(String(64))
    reason: Mapped[str] = mapped_column(Text)
    actor: Mapped[str] = mapped_column(String(80))
    created_at: Mapped[float] = mapped_column(Float, index=True)


IMMUTABLE = (
    SymbolSpecRow,
    PackageRow,
    EligibilityRow,
    ReservationRow,
    HoldoutAccessRow,
    RiskProfileRow,
    TradeEventRow,
    KillSwitchRow,
    JournalRow,
    Mt5MessageRow,
)


def _refuse(mapper: Any, connection: Any, target: Any) -> None:
    raise TradingError(f"{type(target).__name__} records are append-only")


for _m in IMMUTABLE:
    event.listen(_m, "before_update", _refuse)
    event.listen(_m, "before_delete", _refuse)


def new_id() -> str:
    return uuid.uuid4().hex


def dumps(v: Any) -> str:
    return json.dumps(v, sort_keys=True, default=_default)


def _default(o: Any) -> Any:
    try:
        import numpy as np

        if isinstance(o, np.generic):
            return o.item()
        if isinstance(o, np.ndarray):
            return o.tolist()
    except ImportError:  # pragma: no cover
        pass
    if isinstance(o, tuple):
        return list(o)
    return str(o)


def sha(v: Any) -> str:
    return hashlib.sha256(dumps(v).encode()).hexdigest()


class TradingStore:
    def __init__(self, url: str, *, create: bool = True) -> None:
        self.engine = create_engine(url, future=True)
        if create:
            create_and_upgrade(self.engine, TradingBase.metadata)

    @contextmanager
    def tx(self) -> Iterator[Session]:
        with Session(self.engine, expire_on_commit=False) as s:
            yield s
            s.commit()

    # ------------------------------------------------------------ journal
    def journal(
        self, kind: str, subject: str, payload: dict[str, Any], actor: str
    ) -> dict[str, Any]:
        for _ in range(8):
            try:
                with self.tx() as s:
                    head = s.scalars(
                        select(JournalRow).order_by(JournalRow.seq.desc()).limit(1)
                    ).first()
                    seq = (head.seq + 1) if head else 1
                    prev = head.entry_hash if head else "0" * 64
                    now = time.time()
                    body = {
                        "seq": seq,
                        "kind": kind,
                        "subject": subject[:80],
                        "payload": payload,
                        "actor": actor[:80],
                        "prev": prev,
                        "at": now,
                    }
                    row = JournalRow(
                        seq=seq,
                        kind=kind[:48],
                        subject=subject[:80],
                        payload=dumps(payload),
                        actor=actor[:80],
                        prev_hash=prev,
                        entry_hash=sha(body),
                        created_at=now,
                    )
                    s.add(row)
                return self._journal(row)
            except IntegrityError:
                # Another writer took this sequence number; read the head again.
                time.sleep(0.01)
        raise TradingError("journal write contention")

    @staticmethod
    def _journal(r: JournalRow) -> dict[str, Any]:
        return {
            "seq": r.seq,
            "kind": r.kind,
            "subject": r.subject,
            "payload": json.loads(r.payload),
            "actor": r.actor,
            "prev_hash": r.prev_hash,
            "entry_hash": r.entry_hash,
            "created_at": r.created_at,
        }

    def journal_entries(
        self, *, kind: str | None = None, subject: str | None = None, limit: int = 100
    ) -> list[dict[str, Any]]:
        with Session(self.engine) as s:
            q = select(JournalRow).order_by(JournalRow.seq.desc()).limit(limit)
            if kind:
                q = q.where(JournalRow.kind == kind)
            if subject:
                q = q.where(JournalRow.subject == subject)
            return [self._journal(r) for r in s.scalars(q)]

    def verify_journal(self) -> dict[str, Any]:
        with Session(self.engine) as s:
            rows = s.scalars(select(JournalRow).order_by(JournalRow.seq)).all()
        prev = "0" * 64
        for i, r in enumerate(rows, start=1):
            body = {
                "seq": r.seq,
                "kind": r.kind,
                "subject": r.subject,
                "payload": json.loads(r.payload),
                "actor": r.actor,
                "prev": r.prev_hash,
                "at": r.created_at,
            }
            if r.seq != i or r.prev_hash != prev or sha(body) != r.entry_hash:
                return {"intact": False, "entries": len(rows), "broken_at": r.seq}
            prev = r.entry_hash
        return {"intact": True, "entries": len(rows), "head": prev}

    # ----------------------------------------------------------- packages
    def add_package(
        self, body: dict[str, Any], *, strategy_id: str, research_version_id: str, actor: str
    ) -> tuple[dict[str, Any], bool]:
        validate_package(body)
        version = package_version(body)
        with self.tx() as s:
            got = s.get(PackageRow, version)
            if got is not None:
                return self._package(got), False
            parent = body.get("parent_version")
            if parent:
                prow = s.get(PackageRow, parent)
                if prow is None:
                    raise TradingError(f"unknown parent version {parent}")
                if prow.strategy_id != strategy_id:
                    raise TradingError("a new version must keep its parent's strategy id")
            row = PackageRow(
                version=version,
                strategy_id=strategy_id,
                research_version_id=research_version_id,
                parent_version=parent,
                name=body["name"],
                body=dumps(body),
                created_by=actor[:80],
                created_at=time.time(),
            )
            s.add(row)
            s.add(
                EligibilityRow(
                    id=new_id(),
                    version=version,
                    state="research_candidate",
                    evidence=dumps({"note": "registered; nothing is validated yet"}),
                    experiment_id=None,
                    actor=actor[:80],
                    created_at=time.time(),
                )
            )
        self.journal("package.registered", version[:24], {"strategy_id": strategy_id}, actor)
        return self._package(row), True

    def _package(self, r: PackageRow) -> dict[str, Any]:
        return {
            "version": r.version,
            "strategy_id": r.strategy_id,
            "research_version_id": r.research_version_id,
            "parent_version": r.parent_version,
            "name": r.name,
            "body": json.loads(r.body),
            "created_by": r.created_by,
            "created_at": r.created_at,
            "verified": package_version(json.loads(r.body)) == r.version,
        }

    def package(self, version: str) -> dict[str, Any] | None:
        with Session(self.engine) as s:
            r = s.get(PackageRow, version)
            if r is None:
                return None
            out = self._package(r)
        out["eligibility"] = self.eligibility(version)
        return out

    def packages(self, *, strategy_id: str | None = None, limit: int = 100) -> list[dict]:
        with Session(self.engine) as s:
            q = select(PackageRow).order_by(PackageRow.created_at.desc()).limit(limit)
            if strategy_id:
                q = q.where(PackageRow.strategy_id == strategy_id)
            rows = s.scalars(q).all()
            out = [self._package(r) for r in rows]
        for p in out:
            p["state"] = self.eligibility_state(p["version"])
        return out

    # -------------------------------------------------------- eligibility
    def eligibility(self, version: str) -> list[dict[str, Any]]:
        with Session(self.engine) as s:
            rows = s.scalars(
                select(EligibilityRow)
                .where(EligibilityRow.version == version)
                .order_by(EligibilityRow.created_at, EligibilityRow.id)
            ).all()
            return [
                {
                    "state": r.state,
                    "evidence": json.loads(r.evidence),
                    "experiment_id": r.experiment_id,
                    "actor": r.actor,
                    "created_at": r.created_at,
                }
                for r in rows
            ]

    def eligibility_state(self, version: str) -> str:
        hist = self.eligibility(version)
        return hist[-1]["state"] if hist else "unknown"

    def add_eligibility(
        self,
        version: str,
        state: str,
        evidence: dict[str, Any],
        actor: str,
        experiment_id: str | None = None,
    ) -> None:
        with self.tx() as s:
            s.add(
                EligibilityRow(
                    id=new_id(),
                    version=version,
                    state=state,
                    evidence=dumps(evidence),
                    experiment_id=experiment_id,
                    actor=actor[:80],
                    created_at=time.time(),
                )
            )
        self.journal(
            "eligibility." + state[:36], version[:24], {"experiment_id": experiment_id}, actor
        )

    # ------------------------------------------------------------ holdout
    def reserve_holdout(
        self,
        *,
        dataset: str,
        dataset_hash: str,
        start_index: int,
        end_index: int,
        start_time: int,
        end_time: int,
        budget: int,
        actor: str,
    ) -> dict[str, Any]:
        with self.tx() as s:
            existing = s.scalars(
                select(ReservationRow).where(
                    ReservationRow.dataset == dataset, ReservationRow.dataset_hash == dataset_hash
                )
            ).first()
            if existing is not None:
                return self._reservation(existing, s)
            row = ReservationRow(
                id=new_id(),
                dataset=dataset,
                dataset_hash=dataset_hash,
                start_index=start_index,
                end_index=end_index,
                start_time=start_time,
                end_time=end_time,
                budget=budget,
                actor=actor[:80],
                created_at=time.time(),
            )
            s.add(row)
            s.flush()
            out = self._reservation(row, s)
        self.journal("holdout.reserved", out["id"], {"dataset": dataset}, actor)
        return out

    def reservation(self, reservation_id: str) -> dict[str, Any] | None:
        with Session(self.engine) as s:
            r = s.get(ReservationRow, reservation_id)
            return self._reservation(r, s) if r else None

    def reservations(self, limit: int = 100) -> list[dict[str, Any]]:
        with Session(self.engine) as s:
            rows = s.scalars(
                select(ReservationRow).order_by(ReservationRow.created_at.desc()).limit(limit)
            ).all()
            return [self._reservation(r, s) for r in rows]

    def _reservation(self, r: ReservationRow, s: Session) -> dict[str, Any]:
        acc = s.scalars(
            select(HoldoutAccessRow)
            .where(HoldoutAccessRow.reservation_id == r.id)
            .order_by(HoldoutAccessRow.created_at)
        ).all()
        reads = [a for a in acc if a.outcome in ("opened", "passed", "failed", "replay")]
        strategies = {a.strategy_id for a in reads}
        failed_strategies = sorted({a.strategy_id for a in reads if a.outcome == "failed"})
        failed_structures = sorted(
            {json.loads(a.detail).get("structure", "") for a in reads if a.outcome == "failed"}
            - {""}
        )
        # Compromised is permanent, because access rows are never removed: an
        # operator declared it (the bars were used elsewhere), or more strategies
        # than the budget read it.
        compromised = any(a.outcome == "compromised" for a in acc) or len(strategies) > r.budget
        exhausted = len(strategies) >= r.budget
        return {
            "id": r.id,
            "dataset": r.dataset,
            "dataset_hash": r.dataset_hash,
            "start_index": r.start_index,
            "end_index": r.end_index,
            "start_time": r.start_time,
            "end_time": r.end_time,
            "budget": r.budget,
            "strategies_read": len(strategies),
            "failed_strategies": failed_strategies,
            "failed_structures": failed_structures,
            "status": "compromised"
            if compromised
            else ("untouched" if not reads else ("budget_exhausted" if exhausted else "in_use")),
            "accesses": [
                {
                    "version": a.version,
                    "strategy_id": a.strategy_id,
                    "purpose": a.purpose,
                    "outcome": a.outcome,
                    "detail": json.loads(a.detail),
                    "created_at": a.created_at,
                }
                for a in acc
            ],
        }

    def record_holdout_access(
        self,
        reservation_id: str,
        *,
        version: str,
        strategy_id: str,
        purpose: str,
        outcome: str,
        detail: dict[str, Any],
    ) -> None:
        with self.tx() as s:
            s.add(
                HoldoutAccessRow(
                    id=new_id(),
                    reservation_id=reservation_id,
                    version=version,
                    strategy_id=strategy_id,
                    purpose=purpose[:80],
                    outcome=outcome,
                    detail=dumps(detail),
                    created_at=time.time(),
                )
            )
        self.journal(
            "holdout.access", reservation_id, {"version": version, "outcome": outcome}, "system"
        )

    # -------------------------------------------------------- risk profiles
    def save_risk_profile(
        self, profile_id: str, body: dict[str, Any], *, reason: str, actor: str
    ) -> dict[str, Any]:
        validate_profile(body)
        if not reason.strip():
            raise TradingError("a risk profile change needs a reason")
        with self.tx() as s:
            cur = s.scalars(
                select(RiskProfileRow)
                .where(RiskProfileRow.profile_id == profile_id)
                .order_by(RiskProfileRow.version.desc())
                .limit(1)
            ).first()
            if cur is not None and cur.body_hash == sha(body):
                return self._profile(cur)
            version = (cur.version + 1) if cur else 1
            row = RiskProfileRow(
                id=f"{profile_id}@{version}",
                profile_id=profile_id,
                version=version,
                body=dumps(body),
                body_hash=sha(body),
                reason=reason[:2000],
                actor=actor[:80],
                created_at=time.time(),
            )
            s.add(row)
        before = json.loads(cur.body) if cur else None
        changed = {
            k: [before.get(k) if before else None, v]
            for k, v in body.items()
            if not before or before.get(k) != v
        }
        self.journal("risk.profile", row.id, {"reason": reason, "changed": changed}, actor)
        return self._profile(row)

    @staticmethod
    def _profile(r: RiskProfileRow) -> dict[str, Any]:
        return {
            "id": r.id,
            "profile_id": r.profile_id,
            "version": r.version,
            "limits": json.loads(r.body),
            "body_hash": r.body_hash,
            "reason": r.reason,
            "actor": r.actor,
            "created_at": r.created_at,
        }

    def risk_profile(self, pinned_id: str) -> dict[str, Any] | None:
        with Session(self.engine) as s:
            r = s.get(RiskProfileRow, pinned_id)
            return self._profile(r) if r else None

    def risk_profiles(self) -> list[dict[str, Any]]:
        with Session(self.engine) as s:
            rows = s.scalars(
                select(RiskProfileRow).order_by(RiskProfileRow.profile_id, RiskProfileRow.version)
            ).all()
            return [self._profile(r) for r in rows]

    # --------------------------------------------------------- symbol specs
    def save_symbol_spec(self, spec: dict[str, Any], *, reason: str, actor: str) -> dict:
        from research.trading.contracts import SymbolSpec

        clean = SymbolSpec.from_dict(
            spec | {"source": "operator_declared", "as_of": float(spec.get("as_of") or time.time())}
        ).to_dict()
        clean.pop("unavailable", None)
        if not reason.strip():
            raise TradingError("a symbol specification needs a reason")
        cur = self.symbol_spec(clean["symbol"])
        body = {k: v for k, v in clean.items() if k != "as_of"}
        if cur is not None and cur["body_hash"] == sha(body):
            return cur
        row = SymbolSpecRow(
            id=new_id(),
            symbol=clean["symbol"],
            body=dumps(clean),
            body_hash=sha(body),
            reason=reason[:2000],
            actor=actor[:80],
            created_at=time.time(),
        )
        with self.tx() as s:
            s.add(row)
        self.journal("symbol.spec", clean["symbol"], {"reason": reason, "spec": body}, actor)
        return self._spec(row)

    @staticmethod
    def _spec(r: SymbolSpecRow) -> dict[str, Any]:
        return {
            "symbol": r.symbol,
            "spec": json.loads(r.body),
            "body_hash": r.body_hash,
            "reason": r.reason,
            "actor": r.actor,
            "created_at": r.created_at,
        }

    def symbol_spec(self, symbol: str) -> dict[str, Any] | None:
        with Session(self.engine) as s:
            r = s.scalars(
                select(SymbolSpecRow)
                .where(SymbolSpecRow.symbol == symbol)
                .order_by(SymbolSpecRow.created_at.desc())
                .limit(1)
            ).first()
            return self._spec(r) if r else None

    def symbol_specs(self) -> list[dict[str, Any]]:
        with Session(self.engine) as s:
            rows = s.scalars(select(SymbolSpecRow).order_by(SymbolSpecRow.created_at)).all()
        latest: dict[str, dict[str, Any]] = {}
        for r in rows:
            latest[r.symbol] = self._spec(r)
        return list(latest.values())

    # ------------------------------------------------------- kill switches
    def set_kill(self, scope: str, target: str, engaged: bool, reason: str, actor: str) -> dict:
        if scope not in ("global", "account", "strategy"):
            raise TradingError("scope must be global, account or strategy")
        with self.tx() as s:
            s.add(
                KillSwitchRow(
                    id=new_id(),
                    scope=scope,
                    target=target[:64],
                    engaged=engaged,
                    reason=reason[:2000],
                    actor=actor[:80],
                    created_at=time.time(),
                )
            )
        self.journal(
            "kill_switch." + ("engaged" if engaged else "released"),
            f"{scope}:{target}"[:80],
            {"reason": reason},
            actor,
        )
        return self.kill_state()

    def kill_state(self) -> dict[str, Any]:
        with Session(self.engine) as s:
            rows = s.scalars(select(KillSwitchRow).order_by(KillSwitchRow.created_at)).all()
        state: dict[str, dict[str, Any]] = {}
        for r in rows:
            state[f"{r.scope}:{r.target}"] = {
                "scope": r.scope,
                "target": r.target,
                "engaged": r.engaged,
                "reason": r.reason,
                "actor": r.actor,
                "at": r.created_at,
            }
        return {"switches": list(state.values())}

    def engaged(self, *, account_id: str, strategy_id: str) -> dict[str, bool]:
        st = {f"{x['scope']}:{x['target']}": x["engaged"] for x in self.kill_state()["switches"]}
        return {
            "global": st.get("global:*", False),
            "account": st.get(f"account:{account_id}", False),
            "strategy": st.get(f"strategy:{strategy_id}", False),
        }

    # ------------------------------------------------------ paper accounts
    def create_account(
        self,
        *,
        name: str,
        package_version: str,
        risk_profile: str,
        feed: dict[str, Any],
        symbol_spec: dict[str, Any],
        seed: int,
        state: dict[str, Any],
        actor: str,
    ) -> dict[str, Any]:
        now = time.time()
        row = PaperAccountRow(
            account_id=new_id(),
            name=name[:80],
            package_version=package_version,
            risk_profile=risk_profile,
            feed=dumps(feed),
            symbol_spec=dumps(symbol_spec),
            seed=seed,
            status="created",
            state=dumps(state),
            pause_requested=False,
            stop_requested=False,
            created_at=now,
            updated_at=now,
        )
        with self.tx() as s:
            s.add(row)
        self.journal("paper.account_created", row.account_id, {"package": package_version}, actor)
        return self._account(row)

    @staticmethod
    def _account(r: PaperAccountRow) -> dict[str, Any]:
        return {
            "account_id": r.account_id,
            "name": r.name,
            "package_version": r.package_version,
            "risk_profile": r.risk_profile,
            "feed": json.loads(r.feed),
            "symbol_spec": json.loads(r.symbol_spec),
            "seed": r.seed,
            "status": r.status,
            "state": json.loads(r.state),
            "pause_requested": r.pause_requested,
            "stop_requested": r.stop_requested,
            "workflow_run_id": r.workflow_run_id,
            "created_at": r.created_at,
            "updated_at": r.updated_at,
            "mode": "paper",
        }

    def account(self, account_id: str) -> dict[str, Any] | None:
        with Session(self.engine) as s:
            r = s.get(PaperAccountRow, account_id)
            return self._account(r) if r else None

    def accounts(self, limit: int = 100) -> list[dict[str, Any]]:
        with Session(self.engine) as s:
            rows = s.scalars(
                select(PaperAccountRow).order_by(PaperAccountRow.created_at.desc()).limit(limit)
            ).all()
            return [self._account(r) for r in rows]

    def update_account(self, account_id: str, **fields: Any) -> dict[str, Any]:
        with self.tx() as s:
            r = s.get(PaperAccountRow, account_id)
            if r is None:
                raise TradingError(f"unknown paper account {account_id}")
            for k, v in fields.items():
                setattr(r, k, dumps(v) if k == "state" else v)
            r.updated_at = time.time()
        return self._account(r)

    # --------------------------------------------------------- trade events
    def trade_event(
        self, account_id: str, trade_id: str, state: str, payload: dict[str, Any]
    ) -> dict[str, Any]:
        """Append one lifecycle transition. Idempotent per (trade, seq): a
        retried write of the same transition returns the stored row."""
        with self.tx() as s:
            hist = s.scalars(
                select(TradeEventRow)
                .where(TradeEventRow.trade_id == trade_id)
                .order_by(TradeEventRow.seq)
            ).all()
            if hist and hist[-1].state == state and json.loads(hist[-1].payload) == payload:
                return {
                    "trade_id": trade_id,
                    "state": state,
                    "seq": hist[-1].seq,
                    "duplicate": True,
                }
            current = hist[-1].state if hist else None
            lifecycle.check(current, state)
            if current in lifecycle.RECONCILE_FROM and not payload.get("evidence"):
                raise TradingError("leaving unknown needs reconciliation evidence")
            seq = len(hist) + 1
            s.add(
                TradeEventRow(
                    id=new_id(),
                    account_id=account_id,
                    trade_id=trade_id,
                    seq=seq,
                    state=state,
                    payload=dumps(payload),
                    created_at=time.time(),
                )
            )
        return {"trade_id": trade_id, "state": state, "seq": seq, "duplicate": False}

    def trade_history(self, trade_id: str) -> list[dict[str, Any]]:
        with Session(self.engine) as s:
            rows = s.scalars(
                select(TradeEventRow)
                .where(TradeEventRow.trade_id == trade_id)
                .order_by(TradeEventRow.seq)
            ).all()
            return [
                {
                    "seq": r.seq,
                    "state": r.state,
                    "payload": json.loads(r.payload),
                    "at": r.created_at,
                }
                for r in rows
            ]

    def trades(
        self, *, account_id: str | None = None, state: str | None = None, limit: int = 200
    ) -> list[dict[str, Any]]:
        """Latest state of each trade."""
        with Session(self.engine) as s:
            q = select(TradeEventRow).order_by(TradeEventRow.created_at, TradeEventRow.seq)
            if account_id:
                q = q.where(TradeEventRow.account_id == account_id)
            rows = s.scalars(q).all()
        latest: dict[str, dict[str, Any]] = {}
        for r in rows:
            cur = latest.setdefault(
                r.trade_id, {"trade_id": r.trade_id, "account_id": r.account_id, "states": []}
            )
            cur["states"].append(r.state)
            cur["state"] = r.state
            cur.setdefault("detail", {}).update(json.loads(r.payload))
            cur["updated_at"] = r.created_at
        out = list(latest.values())
        if state:
            out = [t for t in out if t["state"] == state]
        out.sort(key=lambda t: t["updated_at"], reverse=True)
        return out[:limit]

    # ------------------------------------------------------------ MT5 rows
    def terminal(self, terminal_id: str) -> dict[str, Any] | None:
        with Session(self.engine) as s:
            r = s.get(TerminalRow, terminal_id)
            return self._terminal(r) if r else None

    def terminals(self) -> list[dict[str, Any]]:
        with Session(self.engine) as s:
            return [self._terminal(r) for r in s.scalars(select(TerminalRow)).all()]

    @staticmethod
    def _terminal(r: TerminalRow) -> dict[str, Any]:
        return {
            "terminal_id": r.terminal_id,
            "paired": r.paired,
            "paired_by": r.paired_by,
            "session_id": r.session_id,
            "last_seq": r.last_seq,
            "last_message_at": r.last_message_at,
            "clock_offset_ms": r.clock_offset_ms,
            "protocol": r.protocol,
            "state": json.loads(r.state),
            "created_at": r.created_at,
        }

    def upsert_terminal(self, terminal_id: str, **fields: Any) -> dict[str, Any]:
        with self.tx() as s:
            r = s.get(TerminalRow, terminal_id)
            if r is None:
                r = TerminalRow(
                    terminal_id=terminal_id,
                    paired=False,
                    last_seq=0,
                    protocol=str(fields.get("protocol", "")),
                    state=dumps({}),
                    created_at=time.time(),
                )
                s.add(r)
            for k, v in fields.items():
                setattr(r, k, dumps(v) if k == "state" else v)
        return self._terminal(r)

    def record_message(
        self,
        *,
        terminal_id: str,
        session_id: str,
        message_id: str,
        seq: int,
        kind: str,
        status: str,
        reason: str,
        source_time: float | None,
        payload_hash: str,
    ) -> bool:
        """False if this message id was already recorded (a duplicate)."""
        try:
            with self.tx() as s:
                s.add(
                    Mt5MessageRow(
                        id=new_id(),
                        terminal_id=terminal_id[:64],
                        session_id=session_id[:64],
                        message_id=message_id[:64],
                        seq=seq,
                        kind=kind[:32],
                        status=status,
                        reason=reason[:500],
                        source_time=source_time,
                        payload_hash=payload_hash,
                        received_at=time.time(),
                    )
                )
            return True
        except IntegrityError:
            return False

    def has_message(self, message_id: str) -> bool:
        with Session(self.engine) as s:
            return (
                s.scalars(
                    select(Mt5MessageRow.id).where(Mt5MessageRow.message_id == message_id[:64])
                ).first()
                is not None
            )

    def messages(self, terminal_id: str | None = None, limit: int = 100) -> list[dict]:
        with Session(self.engine) as s:
            q = select(Mt5MessageRow).order_by(Mt5MessageRow.received_at.desc()).limit(limit)
            if terminal_id:
                q = q.where(Mt5MessageRow.terminal_id == terminal_id)
            return [
                {
                    "message_id": r.message_id,
                    "terminal_id": r.terminal_id,
                    "session_id": r.session_id,
                    "seq": r.seq,
                    "kind": r.kind,
                    "status": r.status,
                    "reason": r.reason,
                    "source_time": r.source_time,
                    "received_at": r.received_at,
                }
                for r in s.scalars(q)
            ]

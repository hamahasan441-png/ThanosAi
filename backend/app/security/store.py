"""Security persistence: one SQLAlchemy store, PostgreSQL in production.

Append-only tables (audit, events, evidence, agent policies and kill switches,
recovery runs) refuse UPDATE and DELETE through the ORM; migration
``0009_security`` also installs PostgreSQL triggers for the audit and evidence
tables. A database owner can still bypass both. That is why the audit trail is
also hash-chained and verified: it makes an edit detectable, not impossible.
"""

from __future__ import annotations

import json
import threading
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
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, sessionmaker

from ai.core.schema_upgrade import create_and_upgrade
from app.security.crypto import sha256_hex


class SecurityBase(DeclarativeBase):
    pass


def _id() -> str:
    return uuid.uuid4().hex


def canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), default=str)


class SecUser(SecurityBase):
    __tablename__ = "sec_users"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_id)
    username: Mapped[str] = mapped_column(String(64), unique=True)
    display_name: Mapped[str] = mapped_column(String(120), default="")
    role: Mapped[str] = mapped_column(String(24))
    password_hash: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(16), default="active")
    failed_logins: Mapped[int] = mapped_column(Integer, default=0)
    locked_until: Mapped[float | None] = mapped_column(Float, nullable=True)
    mfa_secret_enc: Mapped[str | None] = mapped_column(Text, nullable=True)
    mfa_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    mfa_last_step: Mapped[int] = mapped_column(Integer, default=0)
    created_by: Mapped[str] = mapped_column(String(80), default="")
    created_at: Mapped[float] = mapped_column(Float)
    updated_at: Mapped[float] = mapped_column(Float)


class SecRecoveryCode(SecurityBase):
    __tablename__ = "sec_recovery_codes"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_id)
    user_id: Mapped[str] = mapped_column(String(32), index=True)
    code_hash: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[float] = mapped_column(Float)
    used_at: Mapped[float | None] = mapped_column(Float, nullable=True)


class SecSession(SecurityBase):
    __tablename__ = "sec_sessions"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_id)
    user_id: Mapped[str] = mapped_column(String(32), index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    device: Mapped[str] = mapped_column(String(120), default="")
    client: Mapped[str] = mapped_column(String(64), default="")
    mfa: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[float] = mapped_column(Float)
    last_seen_at: Mapped[float] = mapped_column(Float)
    expires_at: Mapped[float] = mapped_column(Float)
    revoked_at: Mapped[float | None] = mapped_column(Float, nullable=True)
    revoked_reason: Mapped[str] = mapped_column(String(200), default="")


class SecServiceToken(SecurityBase):
    __tablename__ = "sec_service_tokens"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_id)
    name: Mapped[str] = mapped_column(String(80))
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    permissions: Mapped[str] = mapped_column(Text)
    created_by: Mapped[str] = mapped_column(String(80))
    created_at: Mapped[float] = mapped_column(Float)
    expires_at: Mapped[float] = mapped_column(Float)
    revoked_at: Mapped[float | None] = mapped_column(Float, nullable=True)
    last_used_at: Mapped[float | None] = mapped_column(Float, nullable=True)


class SecAudit(SecurityBase):
    __tablename__ = "sec_audit"
    seq: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    event_id: Mapped[str] = mapped_column(String(32), unique=True)
    at: Mapped[float] = mapped_column(Float, index=True)
    actor: Mapped[str] = mapped_column(String(120))
    actor_type: Mapped[str] = mapped_column(String(24))
    action: Mapped[str] = mapped_column(String(120), index=True)
    resource: Mapped[str] = mapped_column(String(300))
    decision: Mapped[str] = mapped_column(String(16))
    reason: Mapped[str] = mapped_column(Text, default="")
    request_id: Mapped[str] = mapped_column(String(64), default="")
    correlation_id: Mapped[str] = mapped_column(String(64), default="")
    detail: Mapped[str] = mapped_column(Text, default="{}")
    prev_hash: Mapped[str] = mapped_column(String(64))
    hash: Mapped[str] = mapped_column(String(64))


class SecEvent(SecurityBase):
    __tablename__ = "sec_events"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_id)
    at: Mapped[float] = mapped_column(Float, index=True)
    kind: Mapped[str] = mapped_column(String(64), index=True)
    severity: Mapped[str] = mapped_column(String(16))
    fingerprint: Mapped[str] = mapped_column(String(64), index=True)
    actor: Mapped[str] = mapped_column(String(120), default="")
    request_id: Mapped[str] = mapped_column(String(64), default="")
    detail: Mapped[str] = mapped_column(Text, default="{}")


class SecIncident(SecurityBase):
    __tablename__ = "sec_incidents"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_id)
    fingerprint: Mapped[str] = mapped_column(String(64), index=True)
    kind: Mapped[str] = mapped_column(String(64))
    severity: Mapped[str] = mapped_column(String(16))
    status: Mapped[str] = mapped_column(String(16), default="open", index=True)
    title: Mapped[str] = mapped_column(String(300))
    first_at: Mapped[float] = mapped_column(Float)
    last_at: Mapped[float] = mapped_column(Float)
    count: Mapped[int] = mapped_column(Integer, default=1)
    acked_by: Mapped[str] = mapped_column(String(120), default="")
    acked_at: Mapped[float | None] = mapped_column(Float, nullable=True)
    escalated_at: Mapped[float | None] = mapped_column(Float, nullable=True)
    resolved_by: Mapped[str] = mapped_column(String(120), default="")
    resolved_at: Mapped[float | None] = mapped_column(Float, nullable=True)
    resolution: Mapped[str] = mapped_column(Text, default="")


class SecEvidence(SecurityBase):
    __tablename__ = "sec_evidence"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_id)
    incident_id: Mapped[str] = mapped_column(String(32), index=True)
    at: Mapped[float] = mapped_column(Float)
    event_id: Mapped[str] = mapped_column(String(32), default="")
    body: Mapped[str] = mapped_column(Text)
    sha256: Mapped[str] = mapped_column(String(64))


class SecIdempotency(SecurityBase):
    __tablename__ = "sec_idempotency"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    principal: Mapped[str] = mapped_column(String(120))
    method: Mapped[str] = mapped_column(String(8))
    path: Mapped[str] = mapped_column(String(400))
    body_hash: Mapped[str] = mapped_column(String(64))
    status_code: Mapped[int] = mapped_column(Integer, default=0)
    response: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[float] = mapped_column(Float, index=True)


class SecAgentPolicy(SecurityBase):
    __tablename__ = "sec_agent_policies"
    __table_args__ = (UniqueConstraint("agent_id", "version"),)
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_id)
    agent_id: Mapped[str] = mapped_column(String(120), index=True)
    version: Mapped[int] = mapped_column(Integer)
    body: Mapped[str] = mapped_column(Text)
    body_hash: Mapped[str] = mapped_column(String(64))
    created_by: Mapped[str] = mapped_column(String(120))
    reason: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[float] = mapped_column(Float)


class SecAgentGrant(SecurityBase):
    __tablename__ = "sec_agent_grants"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_id)
    agent_id: Mapped[str] = mapped_column(String(120), index=True)
    capability: Mapped[str] = mapped_column(String(120))
    granted_by: Mapped[str] = mapped_column(String(120))
    reason: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[float] = mapped_column(Float)
    expires_at: Mapped[float] = mapped_column(Float)
    revoked_at: Mapped[float | None] = mapped_column(Float, nullable=True)
    revoked_by: Mapped[str] = mapped_column(String(120), default="")


class SecAgentKill(SecurityBase):
    __tablename__ = "sec_agent_kill"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_id)
    scope: Mapped[str] = mapped_column(String(16))  # global | agent
    target: Mapped[str] = mapped_column(String(120))
    engaged: Mapped[bool] = mapped_column(Boolean)
    reason: Mapped[str] = mapped_column(Text)
    actor: Mapped[str] = mapped_column(String(120))
    at: Mapped[float] = mapped_column(Float, index=True)


class SecAgentUsage(SecurityBase):
    __tablename__ = "sec_agent_usage"
    __table_args__ = (UniqueConstraint("agent_id", "day"),)
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_id)
    agent_id: Mapped[str] = mapped_column(String(120), index=True)
    day: Mapped[str] = mapped_column(String(10))
    calls: Mapped[int] = mapped_column(Integer, default=0)
    denied: Mapped[int] = mapped_column(Integer, default=0)
    seconds: Mapped[float] = mapped_column(Float, default=0.0)


class SecMt5Key(SecurityBase):
    __tablename__ = "sec_mt5_keys"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)  # the key id (kid)
    terminal_id: Mapped[str] = mapped_column(String(64), index=True)
    secret_enc: Mapped[str] = mapped_column(Text)
    created_by: Mapped[str] = mapped_column(String(120))
    created_at: Mapped[float] = mapped_column(Float)
    expires_at: Mapped[float] = mapped_column(Float)
    revoked_at: Mapped[float | None] = mapped_column(Float, nullable=True)
    revoked_reason: Mapped[str] = mapped_column(String(200), default="")
    last_used_at: Mapped[float | None] = mapped_column(Float, nullable=True)


class SecNonce(SecurityBase):
    __tablename__ = "sec_nonces"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    kid: Mapped[str] = mapped_column(String(32))
    at: Mapped[float] = mapped_column(Float, index=True)


class SecRecoveryRun(SecurityBase):
    __tablename__ = "sec_recovery_runs"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_id)
    action: Mapped[str] = mapped_column(String(64), index=True)
    status: Mapped[str] = mapped_column(String(16))
    attempt: Mapped[int] = mapped_column(Integer)
    actor: Mapped[str] = mapped_column(String(120))
    started_at: Mapped[float] = mapped_column(Float, index=True)
    finished_at: Mapped[float | None] = mapped_column(Float, nullable=True)
    detail: Mapped[str] = mapped_column(Text, default="{}")


class SecBackup(SecurityBase):
    __tablename__ = "sec_backups"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_id)
    path: Mapped[str] = mapped_column(Text)
    created_at: Mapped[float] = mapped_column(Float)
    created_by: Mapped[str] = mapped_column(String(120))
    sha256: Mapped[str] = mapped_column(String(64))
    size: Mapped[int] = mapped_column(Integer)
    encrypted: Mapped[bool] = mapped_column(Boolean)
    status: Mapped[str] = mapped_column(String(24))
    verified_at: Mapped[float | None] = mapped_column(Float, nullable=True)
    restore_tested_at: Mapped[float | None] = mapped_column(Float, nullable=True)
    detail: Mapped[str] = mapped_column(Text, default="{}")


class SecConfigSnapshot(SecurityBase):
    __tablename__ = "sec_config_snapshots"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_id)
    created_at: Mapped[float] = mapped_column(Float)
    created_by: Mapped[str] = mapped_column(String(120))
    body: Mapped[str] = mapped_column(Text)
    body_hash: Mapped[str] = mapped_column(String(64))


APPEND_ONLY = (SecAudit, SecEvent, SecEvidence, SecAgentPolicy, SecAgentKill, SecConfigSnapshot)


class AppendOnlyError(RuntimeError):
    pass


def _refuse(mapper: Any, connection: Any, target: Any) -> None:
    raise AppendOnlyError(f"{type(target).__name__} records are append-only")


for _m in APPEND_ONLY:
    event.listen(_m, "before_update", _refuse)
    event.listen(_m, "before_delete", _refuse)


AUDIT_FIELDS = (
    "seq",
    "event_id",
    "at",
    "actor",
    "actor_type",
    "action",
    "resource",
    "decision",
    "reason",
    "request_id",
    "correlation_id",
    "detail",
    "prev_hash",
)
GENESIS = "0" * 64


def audit_hash(row: dict[str, Any]) -> str:
    return sha256_hex(canonical({k: row[k] for k in AUDIT_FIELDS}))


class SecurityStore:
    def __init__(self, url: str, *, create: bool = True) -> None:
        kw: dict[str, Any] = {"future": True, "pool_pre_ping": True}
        if url.startswith("sqlite"):
            kw["connect_args"] = {"check_same_thread": False, "timeout": 30}
        self.engine = create_engine(url, **kw)
        self.url_kind = url.split(":", 1)[0]
        if create:
            create_and_upgrade(self.engine, SecurityBase.metadata)
        self._sessions = sessionmaker(self.engine, expire_on_commit=False)
        self._audit_lock = threading.Lock()

    @contextmanager
    def tx(self) -> Iterator[Session]:
        s = self._sessions()
        try:
            yield s
            s.commit()
        except BaseException:
            s.rollback()
            raise
        finally:
            s.close()

    def ping(self) -> bool:
        try:
            with self.engine.connect() as c:
                c.exec_driver_sql("SELECT 1")
            return True
        except Exception:
            return False

    # ------------------------------------------------------------ audit
    def audit(
        self,
        *,
        actor: str,
        actor_type: str,
        action: str,
        resource: str,
        decision: str,
        reason: str = "",
        request_id: str = "",
        correlation_id: str = "",
        detail: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Append one record to the chain. A concurrent writer that took the
        same sequence number loses on the primary key and retries."""
        from app.security.redaction import redact_obj

        body = canonical(redact_obj(detail or {}))[:20_000]
        for _ in range(20):
            with self._audit_lock:
                try:
                    with self.tx() as s:
                        last = s.scalars(
                            select(SecAudit).order_by(SecAudit.seq.desc()).limit(1)
                        ).first()
                        row = {
                            "seq": (last.seq + 1) if last else 1,
                            "event_id": _id(),
                            "at": round(time.time(), 6),
                            "actor": actor[:120],
                            "actor_type": actor_type[:24],
                            "action": action[:120],
                            "resource": resource[:300],
                            "decision": decision[:16],
                            "reason": reason[:2000],
                            "request_id": request_id[:64],
                            "correlation_id": correlation_id[:64],
                            "detail": body,
                            "prev_hash": last.hash if last else GENESIS,
                        }
                        row["hash"] = audit_hash(row)
                        s.add(SecAudit(**row))
                    return row
                except IntegrityError:
                    time.sleep(0.01)
        raise RuntimeError("audit append failed after retries")

    def audit_rows(
        self,
        *,
        after: int = 0,
        limit: int = 200,
        action: str | None = None,
        actor: str | None = None,
    ) -> list[dict[str, Any]]:
        with self.tx() as s:
            q = select(SecAudit).where(SecAudit.seq > after)
            if action:
                q = q.where(SecAudit.action.like(f"{action}%"))
            if actor:
                q = q.where(SecAudit.actor == actor)
            rows = s.scalars(q.order_by(SecAudit.seq.desc()).limit(min(limit, 1000))).all()
            return [self._audit_dict(r) for r in rows]

    @staticmethod
    def _audit_dict(r: SecAudit) -> dict[str, Any]:
        return {k: getattr(r, k) for k in (*AUDIT_FIELDS, "hash")}

    def verify_audit(self) -> dict[str, Any]:
        """Walk the chain: contiguous sequence, unique ids, linked and correct hashes."""
        problems: list[dict[str, Any]] = []
        seen: set[str] = set()
        prev, expect, count = GENESIS, 1, 0
        with self.tx() as s:
            for r in s.scalars(select(SecAudit).order_by(SecAudit.seq)).yield_per(1000):
                d = self._audit_dict(r)
                count += 1
                if d["seq"] != expect:
                    problems.append(
                        {"seq": d["seq"], "problem": f"missing records before (expected {expect})"}
                    )
                if d["event_id"] in seen:
                    problems.append({"seq": d["seq"], "problem": "duplicate event id"})
                seen.add(d["event_id"])
                if d["prev_hash"] != prev:
                    problems.append({"seq": d["seq"], "problem": "previous hash does not link"})
                if audit_hash(d) != d["hash"]:
                    problems.append(
                        {"seq": d["seq"], "problem": "record hash does not match its content"}
                    )
                prev, expect = d["hash"], d["seq"] + 1
                if len(problems) >= 50:
                    break
        return {
            "intact": not problems,
            "records": count,
            "head": prev,
            "problems": problems,
            "verified_at": time.time(),
        }

    # ------------------------------------------------------------ generic helpers
    def count(self, model: Any, *where: Any) -> int:
        with self.tx() as s:
            return int(s.scalar(select(func.count()).select_from(model).where(*where)) or 0)

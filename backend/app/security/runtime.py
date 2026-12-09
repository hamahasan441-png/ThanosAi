"""Builds the security services from settings, once per process."""

from __future__ import annotations

import logging
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from typing import Any

from app.config.settings import Settings
from app.security.agents import AgentRegistry
from app.security.backup import BackupService
from app.security.crypto import SecretBox, parse_keys, sha256_hex
from app.security.identity import IdentityService
from app.security.monitoring import MonitoringService
from app.security.mt5_keys import Mt5KeyService
from app.security.recovery import RecoveryAction, RecoveryRegistry, purge_replay_records
from app.security.store import SecConfigSnapshot, SecurityStore, canonical

log = logging.getLogger("thanos.security")


def security_url(settings: Settings) -> str | None:
    return settings.security_url or settings.database_url or settings.workflow_url


class RateLimiter:
    """Sliding one-minute window per key, in process memory. With several
    API processes each enforces its own window (documented limitation)."""

    def __init__(self) -> None:
        self._hits: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def hit(self, key: str, limit: int, now: float | None = None) -> tuple[bool, int]:
        now = time.monotonic() if now is None else now
        with self._lock:
            q = self._hits.setdefault(key, deque())
            while q and now - q[0] > 60:
                q.popleft()
            if len(q) >= limit:
                return False, int(60 - (now - q[0])) + 1
            q.append(now)
            if len(self._hits) > 50_000:  # bound memory under a key flood
                for k in [k for k, v in self._hits.items() if not v][:10_000]:
                    self._hits.pop(k, None)
            return True, 0


def config_view(settings: Settings) -> dict[str, Any]:
    """Non-secret configuration: secret values become presence flags and
    URLs lose their credentials."""
    out: dict[str, Any] = {}
    for name, value in settings.model_dump().items():
        if name.endswith(("_key", "_secret", "_keys")) or "secret" in name:
            out[name] = "set" if value else "unset"
        elif name.endswith("_url") and isinstance(value, str):
            out[name] = _strip_credentials(value)
        else:
            out[name] = value
    return out


def _strip_credentials(url: str) -> str:
    if "@" in url and "://" in url:
        scheme, rest = url.split("://", 1)
        return f"{scheme}://[redacted]@{rest.split('@', 1)[1]}"
    return url


@dataclass
class SecurityRuntime:
    settings: Settings
    store: SecurityStore | None
    box: SecretBox | None
    identity: IdentityService | None
    monitor: MonitoringService | None
    agents: AgentRegistry | None
    mt5_keys: Mt5KeyService | None
    recovery: RecoveryRegistry | None
    backups: BackupService | None
    rate: RateLimiter = field(default_factory=RateLimiter)
    error: str | None = None

    @property
    def enforced(self) -> bool:
        return self.settings.auth_mode == "enforced"

    @property
    def configured(self) -> bool:
        return self.store is not None

    def audit(self, **kw: Any) -> dict[str, Any] | None:
        if self.store is None:
            return None
        try:
            return self.store.audit(**kw)
        except Exception:
            # Fail loudly but do not crash the request that already happened;
            # a missing record is caught by the chain's contiguity check only
            # if it was never written, so this is logged as an error.
            log.exception("audit append failed for %s", kw.get("action"))
            return None

    def record(self, kind: str, **kw: Any) -> None:
        if self.monitor is None:
            return
        try:
            self.monitor.record(kind, **kw)
        except Exception:
            log.exception("security event %s was not stored", kind)

    def config_integrity(self) -> dict[str, Any]:
        current = config_view(self.settings)
        digest = sha256_hex(canonical(current))
        last = None
        if self.store is not None:
            from sqlalchemy import select

            with self.store.tx() as s:
                row = s.scalars(
                    select(SecConfigSnapshot).order_by(SecConfigSnapshot.created_at.desc()).limit(1)
                ).first()
                if row is not None:
                    last = {
                        "id": row.id,
                        "created_at": row.created_at,
                        "created_by": row.created_by,
                        "hash": row.body_hash,
                        "intact": sha256_hex(row.body) == row.body_hash,
                        "body": row.body,
                    }
        changed: list[str] = []
        if last is not None and last["intact"]:
            import json

            before = json.loads(last.pop("body"))
            changed = sorted(
                k for k in set(before) | set(current) if before.get(k) != current.get(k)
            )
        elif last is not None:
            last.pop("body", None)
        return {
            "current_hash": digest,
            "baseline": last,
            "matches_baseline": last is not None and last["hash"] == digest,
            "changed_fields": changed,
            "config": current,
        }

    def snapshot_config(self, actor: str) -> dict[str, Any]:
        if self.store is None:
            raise RuntimeError("security store is not configured")
        body = canonical(config_view(self.settings))
        with self.store.tx() as s:
            row = SecConfigSnapshot(
                created_at=time.time(), created_by=actor, body=body, body_hash=sha256_hex(body)
            )
            s.add(row)
            s.flush()
            return {"id": row.id, "hash": row.body_hash, "created_at": row.created_at}


def build_security(settings: Settings) -> SecurityRuntime:
    box = None
    if settings.secret_keys is not None:
        box = SecretBox(parse_keys(settings.secret_keys.get_secret_value()))
    url = security_url(settings)
    if not url:
        if settings.auth_mode == "enforced":
            log.warning("no security database: enforced routes will answer 503 until one is set")
        return SecurityRuntime(
            settings,
            None,
            box,
            None,
            None,
            None,
            None,
            None,
            None,
            error="THANOS_SECURITY_URL, THANOS_DATABASE_URL and THANOS_WORKFLOW_URL are unset",
        )
    try:
        store = SecurityStore(url, create=url.startswith("sqlite"))
    except Exception as exc:
        log.error("security store unavailable: %s", type(exc).__name__)
        return SecurityRuntime(
            settings,
            None,
            box,
            None,
            None,
            None,
            None,
            None,
            None,
            error=f"security store unavailable: {type(exc).__name__}",
        )
    monitor = MonitoringService(store)
    identity = IdentityService(
        store,
        box,
        session_ttl_s=settings.session_ttl_seconds,
        idle_timeout_s=settings.session_idle_seconds,
        max_failed=settings.login_max_failures,
        lockout_s=settings.login_lockout_seconds,
    )
    agents = AgentRegistry(store, audit=store.audit, monitor=monitor)
    mt5 = Mt5KeyService(store, box, window_s=settings.mt5_signature_window_seconds)
    recovery = RecoveryRegistry(store, audit=store.audit, monitor=monitor)
    backups = BackupService(
        store,
        box,
        settings.backup_path,
        keep=settings.backup_keep,
        config=lambda: config_view(settings),
    )
    rt = SecurityRuntime(settings, store, box, identity, monitor, agents, mt5, recovery, backups)
    _register_core_actions(rt)
    return rt


def _register_core_actions(rt: SecurityRuntime) -> None:
    assert rt.store is not None and rt.recovery is not None
    store, monitor = rt.store, rt.monitor

    def verify_audit() -> dict[str, Any]:
        res = store.verify_audit()
        if not res["intact"] and monitor is not None:
            monitor.record(
                "audit_integrity", subject="sec_audit", detail={"problems": res["problems"][:10]}
            )
        return {k: res[k] for k in ("intact", "records", "head")} | {
            "problems": len(res["problems"])
        }

    rt.recovery.register(
        RecoveryAction(
            "audit.verify",
            "Verify the audit hash chain; open a critical incident if it is broken.",
            "recovery:run",
            True,
            120,
            30,
            "no_change",
            ("read_only",),
            verify_audit,
            auto_every_s=900,
        )
    )
    rt.recovery.register(
        RecoveryAction(
            "security.purge_replay_records",
            "Remove idempotency records older than 24 h and nonces older than 1 h (not evidence).",
            "recovery:run",
            True,
            60,
            12,
            "records_kept",
            ("retention",),
            lambda: purge_replay_records(store),
            auto_every_s=3600,
        )
    )
    if rt.backups is not None and rt.backups.configured:
        backups = rt.backups

        def verify_latest() -> dict[str, Any]:
            items = [
                b
                for b in backups.list()
                if b["status"] in ("verified", "restore_tested", "written")
            ]
            if not items:
                return {"verified": None, "reason": "no backup exists"}
            res = backups.verify(items[0]["id"])
            if res["status"] != "verified" and monitor is not None:
                monitor.record("backup_failed", subject=items[0]["id"], detail=res)
            return res

        rt.recovery.register(
            RecoveryAction(
                "backup.verify_latest",
                "Re-verify the newest backup file against its manifest and audit chain.",
                "recovery:run",
                True,
                300,
                6,
                "no_change",
                ("read_only",),
                verify_latest,
                auto_every_s=6 * 3600,
            )
        )


def register_runtime_actions(rt: SecurityRuntime, state: Any) -> None:
    """Actions that need other runtimes (workflows, trading, AI)."""
    if rt.recovery is None:
        return
    from app.security.provider_guard import BREAKERS
    from app.security.recovery import stuck_report

    wf = getattr(state, "workflows", None)
    if wf is not None:
        engine = wf.engine
        rt.recovery.register(
            RecoveryAction(
                "workflow.reconcile",
                "Phase 10 reconcile: expire lost leases, requeue due steps, republish messages.",
                "recovery:run",
                True,
                120,
                60,
                "no_change",
                ("workflow_state",),
                lambda: engine.reconcile("recovery"),
            )
        )
        rt.recovery.register(
            RecoveryAction(
                "workflow.stuck_report",
                "Find steps running far beyond their timeout and executions past their deadline.",
                "recovery:read",
                True,
                60,
                60,
                "no_change",
                ("read_only",),
                lambda: stuck_report(engine),
            )
        )
    _backup_sources(rt, state)
    tr = getattr(state, "trading", None)
    if tr is not None:

        def verify_journal() -> dict[str, Any]:
            res = tr.store.verify_journal()
            if not res.get("intact") and rt.monitor is not None:
                rt.monitor.record("audit_integrity", subject="trading_journal", detail=res)
            return res

        rt.recovery.register(
            RecoveryAction(
                "trading.verify_journal",
                "Verify the hash-chained trading journal.",
                "recovery:run",
                True,
                120,
                30,
                "no_change",
                ("read_only",),
                verify_journal,
                auto_every_s=1800,
            )
        )

    def reset_breakers() -> dict[str, Any]:
        opened = [b["name"] for b in BREAKERS.views() if b["state"] == "open"]
        for name in opened:
            BREAKERS.reset(name)
        return {"reset": opened}

    rt.recovery.register(
        RecoveryAction(
            "provider.reset_breakers",
            "Close open provider circuit breakers so the next call is a trial.",
            "recovery:run",
            True,
            10,
            12,
            "breakers_stay_open",
            ("provider_availability",),
            reset_breakers,
        )
    )


# Trading records and dataset metadata (not bars, not raw MT5 telemetry) join
# the security tables in each encrypted backup.
_TRADING_SKIP = {"trading_mt5_messages"}
_QUANT_METADATA = (
    "quant_instrument_versions",
    "quant_dataset_provenance",
    "quant_quality_assessments",
)


def _backup_sources(rt: SecurityRuntime, state: Any) -> None:
    if rt.backups is None:
        return
    from sqlalchemy import MetaData

    tr = getattr(state, "trading", None)
    if tr is not None:
        md = MetaData()
        for t in _trading_tables():
            if t.name not in _TRADING_SKIP:
                t.to_metadata(md)
        rt.backups.sources["trading"] = (tr.store.engine, md)
    qt = getattr(state, "quant", None)
    if qt is not None:
        from research.quant.store import QuantBase

        md = MetaData()
        for name in _QUANT_METADATA:
            QuantBase.metadata.tables[name].to_metadata(md)
        rt.backups.sources["datasets"] = (qt.store.engine, md)


def _trading_tables() -> list[Any]:
    from research.trading.store import TradingBase

    return list(TradingBase.metadata.sorted_tables)

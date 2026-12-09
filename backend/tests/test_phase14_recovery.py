"""Phase 14 reliability: allowlisted recovery actions, encrypted backups,
restore tests into a temporary database, and the recovery API."""

from __future__ import annotations

import base64
import gzip
import threading
import time
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import Column, Integer, MetaData, String, Table, create_engine, text
from test_phase14_api import Env

from app.security import crypto
from app.security.backup import BackupError, BackupService
from app.security.monitoring import MonitoringService
from app.security.recovery import (
    FORBIDDEN_EFFECTS,
    RecoveryAction,
    RecoveryRefused,
    RecoveryRegistry,
)
from app.security.store import SecurityStore

KEY = "k1:" + base64.b64encode(b"\x05" * 32).decode()
KEY2 = "k2:" + base64.b64encode(b"\x06" * 32).decode()


class Clock:
    def __init__(self, t: float = 1_800_000_000.0) -> None:
        self.t = t

    def __call__(self) -> float:
        return self.t


def _action(run: Any, **kw: Any) -> RecoveryAction:
    base: dict[str, Any] = {
        "id": "test.action",
        "description": "a test action",
        "permission": "recovery:run",
        "idempotent": True,
        "timeout_s": 2.0,
        "max_per_hour": 3,
        "safe_failure": "nothing changes",
        "effects": ("cache",),
        "run": run,
    }
    return RecoveryAction(**(base | kw))


def _reg(tmp_path: Path, clock: Clock | None = None) -> RecoveryRegistry:
    st = SecurityStore(f"sqlite:///{tmp_path / 'sec.db'}")
    return RecoveryRegistry(
        st, audit=st.audit, monitor=MonitoringService(st), clock=clock or Clock()
    )


# ------------------------------------------------------------------ recovery registry
def test_recovery_actions_must_be_idempotent_and_harmless(tmp_path: Path) -> None:
    reg = _reg(tmp_path)
    for effect in FORBIDDEN_EFFECTS:
        with pytest.raises(ValueError):
            reg.register(_action(lambda: {}, effects=(effect,)))
    with pytest.raises(ValueError):
        reg.register(_action(lambda: {}, idempotent=False))
    with pytest.raises(RecoveryRefused) as e:
        reg.run("rm -rf /", "user:a")
    assert e.value.code == "unknown_action"
    assert reg.list() == []


def test_recovery_runs_are_bounded_audited_and_failures_open_incidents(tmp_path: Path) -> None:
    clock = Clock()
    reg = _reg(tmp_path, clock)
    calls = {"n": 0}

    def ok() -> dict[str, Any]:
        calls["n"] += 1
        return {"fixed": calls["n"]}

    reg.register(_action(ok))
    for i in range(3):
        out = reg.run("test.action", "user:a")
        assert out["status"] == "succeeded" and out["attempt"] == i + 1
    with pytest.raises(RecoveryRefused) as e:
        reg.run("test.action", "user:a")
    assert e.value.code == "rate_bounded"
    clock.t += 3601
    assert reg.run("test.action", "user:a")["status"] == "succeeded"

    def boom() -> dict[str, Any]:
        raise RuntimeError("cannot reach the database password=hunter2hunter2")

    reg.register(_action(boom, id="test.boom"))
    out = reg.run("test.boom", "worker:w1")
    assert out["status"] == "failed" and out["safe_state"] == "nothing changes"
    incidents = reg.monitor.incidents()
    assert any(i["kind"] == "recovery_failed" for i in incidents)
    audit = reg.store.audit_rows()
    assert any(r["action"] == "recovery.test.boom" and r["decision"] == "error" for r in audit)
    assert "hunter2" not in str(audit)
    assert reg.store.verify_audit()["intact"]


def test_a_hung_action_is_reported_as_uncertain_not_success(tmp_path: Path) -> None:
    reg = _reg(tmp_path)
    gate = threading.Event()

    def hang() -> dict[str, Any]:
        gate.wait(5)
        return {}

    reg.register(_action(hang, id="test.hang", timeout_s=0.2))
    out = reg.run("test.hang", "user:a")
    gate.set()
    assert out["status"] == "outcome_uncertain"
    assert reg.runs(action="test.hang")[0]["status"] == "outcome_uncertain"


def test_automatic_actions_run_on_their_period(tmp_path: Path) -> None:
    clock = Clock()
    reg = _reg(tmp_path, clock)
    reg.register(_action(lambda: {"ok": True}, id="auto", auto_every_s=60, max_per_hour=100))
    reg.register(_action(lambda: {"ok": True}, id="manual"))
    assert [r["action"] for r in reg.run_due("worker:w")] == ["auto"]
    assert reg.run_due("worker:w") == []
    clock.t += 61
    assert len(reg.run_due("worker:w")) == 1


# ------------------------------------------------------------------ backups
def _research_source(tmp_path: Path) -> tuple[Any, MetaData]:
    md = MetaData()
    t = Table("notes", md, Column("id", Integer, primary_key=True), Column("body", String(80)))
    eng = create_engine(f"sqlite:///{tmp_path / 'research.db'}")
    md.create_all(eng)
    with eng.begin() as c:
        c.execute(t.insert(), [{"id": i, "body": f"note-{i}"} for i in range(25)])
    return eng, md


def _backups(
    tmp_path: Path, key: str = KEY, keep: int = 2, clock: Clock | None = None
) -> BackupService:
    st = SecurityStore(f"sqlite:///{tmp_path / 'sec.db'}")
    for i in range(4):
        st.audit(actor="u", actor_type="user", action=f"a{i}", resource="r", decision="allow")
    with st.engine.begin() as c:
        c.execute(
            text(
                "INSERT INTO sec_sessions (id, user_id, token_hash, created_at, last_seen_at,"
                " expires_at, device, client, mfa, revoked_reason) VALUES ('s1', 'u1',"
                " 'live-session-hash', 0, 0, 9999999999, '', '', 0, '')"
            )
        )
    box = crypto.SecretBox(crypto.parse_keys(key))
    return BackupService(
        st,
        box,
        str(tmp_path / "backups"),
        keep=keep,
        sources={"research": _research_source(tmp_path)},
        config=lambda: {"app_env": "test"},
        clock=clock or Clock(),
    )


def test_backup_is_encrypted_verified_and_restore_tested(tmp_path: Path) -> None:
    svc = _backups(tmp_path)
    out = svc.create("user:a")
    assert out["status"] == "verified", out
    row = svc.list()[0]
    blob = (tmp_path / "backups" / row["file"]).read_bytes()
    assert b"note-1" not in blob and b"live-session-hash" not in blob
    with pytest.raises(OSError):
        gzip.decompress(blob)  # not a plain archive
    assert oct((tmp_path / "backups" / row["file"]).stat().st_mode & 0o777) == "0o600"
    _manifest, tables = svc._load(row["id"])
    assert "security.sec_sessions" not in tables and "security.sec_idempotency" not in tables
    assert len(tables["research.notes"]) == 25
    rt = svc.restore_test(row["id"])
    assert rt["status"] == "restore_tested", rt
    assert rt["audit_chain_intact"] and rt["temporary_database_removed"]
    assert rt["rows_restored"] >= 29
    assert svc.status()["status"] == "ok"


def test_tampered_or_foreign_backups_fail_verification(tmp_path: Path) -> None:
    svc = _backups(tmp_path)
    good = svc.create("user:a")
    path = tmp_path / "backups" / svc.list()[0]["file"]
    data = bytearray(path.read_bytes())
    data[-5] ^= 1
    path.write_bytes(bytes(data))
    bad = svc.verify(good["id"])
    assert bad["status"] == "failed" and bad["problems"] == ["hash_mismatch"]
    with pytest.raises(BackupError):
        svc.restore_test(good["id"])
    # A backup encrypted under a key the service no longer holds cannot be read.
    (tmp_path / "o").mkdir()
    other = _backups(tmp_path / "o")
    b2 = other.create("user:a")
    other.box = crypto.SecretBox(crypto.parse_keys(KEY2))
    res = other.verify(b2["id"])
    assert res["status"] == "failed" and res["problems"][0].startswith("unreadable")


def test_pruning_never_removes_the_newest_verified_backup(tmp_path: Path) -> None:
    clock = Clock()
    svc = _backups(tmp_path, keep=2, clock=clock)
    ids = []
    for _ in range(4):
        clock.t += 60
        ids.append(svc.create("user:a")["id"])
    rows = {b["id"]: b["status"] for b in svc.list()}
    assert rows[ids[-1]] == "verified" and rows[ids[-2]] == "verified"
    assert rows[ids[0]] == "pruned" and rows[ids[1]] == "pruned"
    files = list((tmp_path / "backups").glob("*.thb"))
    assert len(files) == 2
    # Damage the newest: the older verified copy is still kept.
    newest = tmp_path / "backups" / svc.list()[0]["file"]
    newest.write_bytes(newest.read_bytes()[:-3] + b"xyz")
    assert svc.verify(ids[-1])["status"] == "failed"
    assert svc.prune() == []
    assert len(list((tmp_path / "backups").glob("*.thb"))) == 2


def test_backups_need_a_key_and_a_path(tmp_path: Path) -> None:
    st = SecurityStore(f"sqlite:///{tmp_path / 'sec.db'}")
    svc = BackupService(st, None, str(tmp_path / "b"))
    assert svc.status()["status"] == "not_configured"
    assert "THANOS_SECRET_KEYS" in svc.status()["missing"]
    with pytest.raises(BackupError):
        svc.create("user:a")


# ------------------------------------------------------------------ recovery API
def test_recovery_and_backup_api(tmp_path: Path) -> None:
    env = Env(tmp_path)
    c = env.client
    assert c.get("/api/v1/recovery/actions", headers=env.h("observer")).status_code == 403
    acts = c.get("/api/v1/recovery/actions", headers=env.h("operator"))
    assert acts.status_code == 200
    ids = {a["id"] for a in acts.json()["actions"]}
    assert {"audit.verify", "security.purge_replay_records", "backup.verify_latest"} <= ids
    for a in acts.json()["actions"]:
        assert not set(a["effects"]) & set(FORBIDDEN_EFFECTS)
    run = c.post(
        "/api/v1/recovery/actions/audit.verify/run",
        headers=env.h("administrator", "idem-rec-0001"),
        json={},
    )
    assert run.status_code == 200 and run.json()["status"] == "succeeded", run.text
    denied = c.post(
        "/api/v1/recovery/actions/audit.verify/run",
        headers=env.h("operator", "idem-rec-0002"),
        json={},
    )
    assert denied.status_code == 403
    unknown = c.post(
        "/api/v1/recovery/actions/shell.exec/run",
        headers=env.h("owner", "idem-rec-0003"),
        json={},
    )
    assert unknown.status_code == 404
    made = c.post("/api/v1/recovery/backups", headers=env.h("owner", "idem-bak-0001"), json={})
    assert made.status_code in (200, 201), made.text
    bid = made.json()["id"]
    assert made.json()["status"] == "verified"
    rt = c.post(
        f"/api/v1/recovery/backups/{bid}/restore-test",
        headers=env.h("owner", "idem-bak-0002"),
        json={},
    )
    assert rt.status_code == 200 and rt.json()["status"] == "restore_tested", rt.text
    st = c.get("/api/v1/recovery/backups", headers=env.h("operator")).json()
    assert st["status"] == "ok" and st["backups"][0]["status"] == "restore_tested"
    health = c.get("/api/v1/recovery/health", headers=env.h("operator"))
    assert health.status_code == 200
    assert time.time() - st["backups"][0]["created_at"] < 600


def test_runtime_backups_include_trading_records_and_dataset_metadata(tmp_path: Path) -> None:
    from types import SimpleNamespace

    from app.security.runtime import _backup_sources
    from research.quant.store import QuantStore
    from research.trading.store import TradingStore

    svc = _backups(tmp_path)
    svc.sources.clear()
    trading = TradingStore(f"sqlite:///{tmp_path / 'trading.db'}")
    trading.journal("risk.profile", "p1", {"max_positions": 1}, "owner")
    trading.journal("kill.engage", "global", {"reason": "drill"}, "owner")
    quant = QuantStore(f"sqlite:///{tmp_path / 'quant.db'}")
    rt = SimpleNamespace(backups=svc)
    state = SimpleNamespace(
        trading=SimpleNamespace(store=trading), quant=SimpleNamespace(store=quant)
    )
    _backup_sources(rt, state)  # type: ignore[arg-type]
    trading_md = svc.sources["trading"][1]
    assert "trading_journal" in trading_md.tables and "trading_packages" in trading_md.tables
    assert "trading_mt5_messages" not in trading_md.tables  # raw telemetry is not backed up
    assert set(svc.sources["datasets"][1].tables) == {
        "quant_instrument_versions",
        "quant_dataset_provenance",
        "quant_quality_assessments",
    }
    out = svc.create("owner")
    assert out["status"] == "verified", out
    tested = svc.restore_test(out["id"])
    assert tested["status"] == "restore_tested", tested
    manifest = svc._load(out["id"])[0]
    assert manifest["tables"]["trading.trading_journal"]["rows"] == 2

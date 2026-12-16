"""Phase 14 on a real PostgreSQL: migration 0009 from a clean database and from
a Phase 13 database with data, the append-only triggers, concurrent audit
writers, and the downgrade. Runs only against a disposable database named by
THANOS_TEST_POSTGRES_URL; the test downgrades it to base."""

from __future__ import annotations

import base64
import os
import threading
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.exc import DBAPIError

from app.security import crypto
from app.security.agents import AgentRegistry
from app.security.backup import BackupService
from app.security.identity import IdentityService
from app.security.store import SecurityStore
from research.trading.store import TradingStore

PG_URL = os.environ.get("THANOS_TEST_POSTGRES_URL", "").strip()
pytestmark = pytest.mark.skipif(not PG_URL, reason="THANOS_TEST_POSTGRES_URL is not set")
KEY = "k1:" + base64.b64encode(b"\x0b" * 32).decode()
PW = "correct horse battery staple"


def _cfg(monkeypatch: Any) -> Any:
    from alembic.config import Config

    backend = Path(__file__).resolve().parents[1]
    monkeypatch.setenv("THANOS_DATABASE_URL", PG_URL)
    cfg = Config(str(backend / "alembic.ini"))
    cfg.set_main_option("script_location", str(backend / "migrations"))
    return cfg


def _tables() -> set[str]:
    eng = create_engine(PG_URL)
    try:
        return set(inspect(eng).get_table_names())
    finally:
        eng.dispose()


def test_postgres_migration_0009_from_phase13_with_data(monkeypatch: Any, tmp_path: Path) -> None:
    from alembic import command

    cfg = _cfg(monkeypatch)
    command.downgrade(cfg, "base")
    command.upgrade(cfg, "0008_trading")  # an existing Phase 13 deployment
    assert "sec_audit" not in _tables()
    ts = TradingStore(PG_URL, create=False)
    ts.set_kill("global", "*", True, "phase 13 data", "t")
    entries_before = ts.verify_journal()["entries"]
    ts.engine.dispose()

    command.upgrade(cfg, "head")
    sec_tables = {t for t in _tables() if t.startswith("sec_")}
    assert len(sec_tables) == 18, sorted(sec_tables)
    ts = TradingStore(PG_URL, create=False)
    switches = ts.kill_state()["switches"]
    assert [k["engaged"] for k in switches if k["scope"] == "global"] == [True]  # data kept
    assert ts.verify_journal()["entries"] == entries_before
    ts.engine.dispose()

    st = SecurityStore(PG_URL, create=False)
    box = crypto.SecretBox(crypto.parse_keys(KEY))
    ids = IdentityService(st, box)
    ids.bootstrap_owner("root", PW)
    tok = ids.login("root", PW)["token"]
    assert ids.resolve(tok) is not None

    def work(n: int) -> None:
        for i in range(15):
            st.audit(
                actor=f"w{n}", actor_type="worker", action="x", resource=str(i), decision="allow"
            )

    threads = [threading.Thread(target=work, args=(n,)) for n in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    v = st.verify_audit()
    assert v["intact"] and v["records"] >= 60

    # The database itself refuses to edit or delete audit history.
    for stmt in ("UPDATE sec_audit SET reason='edited' WHERE seq=1", "DELETE FROM sec_audit"):
        with pytest.raises(DBAPIError), st.engine.begin() as c:
            c.execute(text(stmt))
    assert st.verify_audit()["intact"]

    reg = AgentRegistry(st)
    reg.set_kill("agent", "supervisor", True, "user:a", "pg drill")
    assert reg.kill_state()["agents_engaged"] == ["supervisor"]

    svc = BackupService(st, box, str(tmp_path / "b"))
    made = svc.create("user:a")
    assert made["status"] == "verified", made
    rt = svc.restore_test(made["id"])
    assert rt["status"] == "restore_tested" and rt["audit_chain_intact"]
    st.engine.dispose()

    command.downgrade(cfg, "0008_trading")
    left = _tables()
    assert not {t for t in left if t.startswith("sec_")}
    assert "trading_packages" in left
    command.upgrade(cfg, "head")
    assert {t for t in _tables() if t.startswith("sec_")} == sec_tables


def test_postgres_clean_install_reaches_head(monkeypatch: Any) -> None:
    from alembic import command

    cfg = _cfg(monkeypatch)
    command.downgrade(cfg, "base")
    command.upgrade(cfg, "head")
    eng = create_engine(PG_URL)
    with eng.connect() as c:
        head = c.execute(text("SELECT version_num FROM alembic_version")).scalar()
        trig = c.execute(
            text(
                "SELECT count(*) FROM pg_trigger WHERE NOT tgisinternal AND tgrelid IN "
                "('sec_audit'::regclass, 'sec_evidence'::regclass)"
            )
        ).scalar()
    eng.dispose()
    assert head == "0013_test_reports"  # M19 feeds, M20 extension columns, M27 focus, WP2 test bench
    assert trig >= 2

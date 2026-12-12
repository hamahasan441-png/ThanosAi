"""Schema integrity across the two ways THANOS builds a database.

A server applies Alembic migrations; the phone and local SQLite stores build
their tables from the ORM models. These tests fail if the two disagree on a
table, a column or nullability, and they check that every store opens a
SQLite file written by an earlier release that lacked a newer nullable column.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from sqlalchemy import Column, Integer, MetaData, String, Table, create_engine, inspect

import research.intelligence.memory  # noqa: F401  (registers its tables on ResearchBase)
from ai.core.schema_upgrade import SchemaUpgradeError, add_missing_columns, create_and_upgrade
from ai.memory.engine import MemoryEngine
from ai.memory.schema import MemoryBase
from ai.workflows.storage import Store as WorkflowStore
from ai.workflows.storage import WorkflowBase
from app.models.base import Base
from app.security.store import SecurityBase, SecurityStore
from research.amqi_x.knowledge import AmqiBase, KnowledgeStore
from research.discovery.store import ResearchBase
from research.quant.store import QuantBase, QuantStore, QuantStoreError
from research.quant.store import add_missing_columns as quant_add_missing_columns
from research.trading.store import TradingBase, TradingStore

BACKEND = Path(__file__).resolve().parents[1]
BASES = (
    Base, SecurityBase, ResearchBase, AmqiBase, TradingBase, QuantBase, WorkflowBase, MemoryBase,
)
# Differences that do not change what a store can read or write:
# String vs Text on SQLite, and a unique index vs a unique constraint.
COSMETIC = {"modify_type", "add_index", "remove_index", "add_constraint", "remove_constraint"}
ALEMBIC_ONLY_TABLES = {"schema_meta", "alembic_version"}


def _flatten(diffs: list) -> list[tuple]:
    out: list[tuple] = []
    for d in diffs:
        out.extend(d if isinstance(d, list) else [d])
    return out


def _combined() -> MetaData:
    md = MetaData()
    for base in BASES:
        for table in base.metadata.tables.values():
            assert table.name not in md.tables, f"table {table.name} is owned by two ORM bases"
            table.to_metadata(md)
    return md


def test_alembic_head_matches_every_orm_model(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    url = f"sqlite:///{tmp_path / 'head.db'}"
    monkeypatch.setenv("THANOS_DATABASE_URL", url)
    cfg = Config(str(BACKEND / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND / "migrations"))
    command.upgrade(cfg, "head")
    engine = create_engine(url)
    try:
        with engine.connect() as conn:
            ctx = MigrationContext.configure(conn, opts={"compare_type": False})
            diffs = _flatten(compare_metadata(ctx, _combined()))
    finally:
        engine.dispose()
    real = []
    for d in diffs:
        kind = d[0]
        if kind in COSMETIC:
            continue
        if kind == "remove_table" and d[1].name in ALEMBIC_ONLY_TABLES:
            continue
        real.append(d)
    assert real == [], "Alembic head and the ORM models disagree:\n" + "\n".join(map(repr, real))


def _old_sqlite(url_path: Path, base, table: str, column: str) -> str:
    """A SQLite file as an earlier release wrote it: every table, minus one
    nullable column that a later release added."""
    url = f"sqlite:///{url_path}"
    engine = create_engine(url)
    base.metadata.create_all(engine)
    engine.dispose()
    con = sqlite3.connect(url_path)
    try:
        con.execute(f'ALTER TABLE "{table}" DROP COLUMN "{column}"')
        con.commit()
    finally:
        con.close()
    return url


def _columns(url: str, table: str) -> set[str]:
    engine = create_engine(url)
    try:
        return {c["name"] for c in inspect(engine).get_columns(table)}
    finally:
        engine.dispose()


@pytest.mark.parametrize(
    ("opener", "base", "table", "column"),
    [
        (lambda u: SecurityStore(u), SecurityBase, "sec_incidents", "acked_at"),
        (lambda u: KnowledgeStore(u), AmqiBase, "amqi_trials", "p_value"),
        (lambda u: TradingStore(u), TradingBase, "trading_mt5_terminals", "paired_by"),
        (lambda u: QuantStore(u), QuantBase, "quant_acquisitions", "error"),
        (lambda u: WorkflowStore(u), WorkflowBase, "wf_approvals", "note"),
        (lambda u: MemoryEngine(u), MemoryBase, "memories", "source_id"),
    ],
    ids=["security", "amqi_x", "trading", "quant", "workflows", "memory"],
)
def test_store_opens_a_database_from_an_earlier_release(
    tmp_path, opener, base, table, column
) -> None:
    url = _old_sqlite(tmp_path / "old.db", base, table, column)
    assert column not in _columns(url, table)
    store = opener(url)
    store.engine.dispose()
    assert column in _columns(url, table)
    # Opening again is a no-op.
    store = opener(url)
    store.engine.dispose()


def _tiny(md: MetaData, *, required: bool) -> Table:
    return Table(
        "t", md,
        Column("id", Integer, primary_key=True),
        Column("name", String(20), nullable=False),
        Column("extra", String(20), nullable=not required),
    )


def test_upgrade_adds_nullable_columns_and_keeps_rows(tmp_path: Path) -> None:
    engine = create_engine(f"sqlite:///{tmp_path / 'u.db'}")
    old = MetaData()
    Table("t", old, Column("id", Integer, primary_key=True),
          Column("name", String(20), nullable=False))
    old.create_all(engine)
    with engine.begin() as conn:
        conn.exec_driver_sql("INSERT INTO t (id, name) VALUES (1, 'kept')")
    new = MetaData()
    _tiny(new, required=False)
    assert create_and_upgrade(engine, new) == ["t.extra"]
    assert create_and_upgrade(engine, new) == []
    with engine.connect() as conn:
        assert conn.exec_driver_sql("SELECT id, name, extra FROM t").all() == [(1, "kept", None)]
    engine.dispose()


def test_upgrade_refuses_a_required_column(tmp_path: Path) -> None:
    engine = create_engine(f"sqlite:///{tmp_path / 'r.db'}")
    old = MetaData()
    Table("t", old, Column("id", Integer, primary_key=True),
          Column("name", String(20), nullable=False))
    old.create_all(engine)
    new = MetaData()
    _tiny(new, required=True)
    with pytest.raises(SchemaUpgradeError, match="t lacks the required column extra"):
        add_missing_columns(engine, new)
    # The quant store keeps its own error type for the same refusal.
    with pytest.raises(QuantStoreError, match="needs a migration"):
        quant_add_missing_columns(engine, new)
    assert "extra" not in {c["name"] for c in inspect(engine).get_columns("t")}
    engine.dispose()


def test_upgrade_never_touches_postgresql_style_engines() -> None:
    class _Dialect:
        name = "postgresql"

    class _Engine:
        dialect = _Dialect()

    assert add_missing_columns(_Engine(), MetaData()) == []

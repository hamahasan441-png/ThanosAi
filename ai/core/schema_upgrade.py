"""Create a store's tables and add new nullable columns to an older SQLite file.

PostgreSQL deployments are migrated by Alembic. The phone (embedded mode) and
local SQLite stores build their schema from the ORM models with
``create_all``, which creates missing tables but never alters an existing one.
After an app update that adds a column, the first query of that column would
fail on a database written by the earlier release.

Only additive, nullable, non-key columns are added. Anything else (a new
required column, a changed type, a dropped column) is refused with the table
and column named: that needs a reviewed migration, and the existing data is
never rewritten here.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import inspect, text


class SchemaUpgradeError(RuntimeError):
    """An existing SQLite table cannot be upgraded additively."""


def add_missing_columns(engine: Any, metadata: Any) -> list[str]:
    """Add the nullable columns that ``metadata`` has and an existing SQLite
    table lacks. Returns ``table.column`` for each column added. A no-op on any
    other dialect."""
    if engine.dialect.name != "sqlite":
        return []
    insp = inspect(engine)
    existing_tables = set(insp.get_table_names())
    added: list[str] = []
    for table in metadata.sorted_tables:
        if table.name not in existing_tables:
            continue
        have = {c["name"] for c in insp.get_columns(table.name)}
        for col in table.columns:
            if col.name in have:
                continue
            if not col.nullable or col.primary_key:
                raise SchemaUpgradeError(
                    f"table {table.name} lacks the required column {col.name}; "
                    "this database needs a migration, not an additive upgrade"
                )
            ddl = col.type.compile(dialect=engine.dialect)
            with engine.begin() as conn:
                # Names and type come from the ORM metadata, never from input.
                stmt = f'ALTER TABLE "{table.name}" ADD COLUMN "{col.name}" {ddl}'  # nosec B608
                conn.execute(text(stmt))
            added.append(f"{table.name}.{col.name}")
    return added


def create_and_upgrade(engine: Any, metadata: Any) -> list[str]:
    """``create_all`` followed by the additive SQLite upgrade."""
    metadata.create_all(engine)
    return add_missing_columns(engine, metadata)

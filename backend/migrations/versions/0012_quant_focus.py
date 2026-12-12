"""Research focus (THANOS Infinity M27): the target pairs and timeframes the
owner chose for research

Revision ID: 0012_quant_focus
Revises: 0011_feed_extends
Create Date: 2026-12-12

Adds one append-only table, ``quant_focus``. Each row is one change of the
focus; the newest row is the focus in force. No existing table or row is
changed. The downgrade drops only this table.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0012_quant_focus"
down_revision: str | None = "0011_feed_extends"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "quant_focus",
        sa.Column("id", sa.String(length=32), primary_key=True),
        sa.Column("seq", sa.Integer(), nullable=False, unique=True),
        sa.Column("targets", sa.Text(), nullable=False),
        sa.Column("actor", sa.String(length=80), nullable=False),
        sa.Column("created_at", sa.Float(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("quant_focus")

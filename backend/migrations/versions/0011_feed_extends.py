"""Extension feeds (THANOS Infinity M20): a feed may continue an existing
dataset version and stop at a fixed historical bound

Revision ID: 0011_feed_extends
Revises: 0010_quant_feeds
Create Date: 2026-12-11

Adds two nullable columns to ``quant_feeds``. No row is changed and no
column is dropped; existing feeds read as ``extends = NULL, until = NULL``,
which is the M19 behaviour. The downgrade drops only these two columns.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0011_feed_extends"
down_revision: str | None = "0010_quant_feeds"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("quant_feeds", sa.Column("extends", sa.String(length=200), nullable=True))
    op.add_column("quant_feeds", sa.Column("until", sa.Integer(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("quant_feeds") as batch:
        batch.drop_column("until")
        batch.drop_column("extends")

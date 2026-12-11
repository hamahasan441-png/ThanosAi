"""Quant live feeds (THANOS Infinity M19): feeds, their recorded segments,
the gap ledger and the snapshots registered as dataset versions

Revision ID: 0010_quant_feeds
Revises: 0009_security
Create Date: 2026-12-11

Generated from research/quant/store.py (QuantBase metadata). New tables
only; no existing table is altered. Segments, gaps and snapshots are
append-only (the ORM refuses updates and deletes); a feed row is
operational state with optimistic concurrency (row_version). The rows a
feed records stay in the Phase 11 acquisition ledger and raw store.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0010_quant_feeds"
down_revision: str | None = "0009_security"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLES = ("quant_feed_snapshots", "quant_feed_gaps", "quant_feed_segments", "quant_feeds")


def upgrade() -> None:
    op.create_table(
        "quant_feeds",
        sa.Column("id", sa.String(length=32), primary_key=True),
        sa.Column("provider_id", sa.String(length=32), nullable=False),
        sa.Column("instrument", sa.String(length=32), nullable=False),
        sa.Column("provider_symbol", sa.String(length=32), nullable=False),
        sa.Column("timeframe", sa.String(length=8), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("start", sa.Integer(), nullable=False),
        sa.Column("cursor", sa.Integer(), nullable=False),
        sa.Column("poll_s", sa.Float(), nullable=False),
        sa.Column("snapshot_every_s", sa.Float(), nullable=False),
        sa.Column("settle_s", sa.Integer(), nullable=False),
        sa.Column("align_s", sa.Integer(), nullable=False),
        sa.Column("max_segment_s", sa.Integer(), nullable=False),
        sa.Column("schedule_id", sa.String(length=40), nullable=True),
        sa.Column("acquisition_id", sa.String(length=32), nullable=True),
        sa.Column("segment_attempts", sa.Integer(), nullable=False),
        sa.Column("segments", sa.Integer(), nullable=False),
        sa.Column("rows", sa.Integer(), nullable=False),
        sa.Column("gaps", sa.Integer(), nullable=False),
        sa.Column("snapshots", sa.Integer(), nullable=False),
        sa.Column("rows_at_snapshot", sa.Integer(), nullable=False),
        sa.Column("last_snapshot", sa.String(length=128), nullable=True),
        sa.Column("last_snapshot_at", sa.Float(), nullable=True),
        sa.Column("snapshot_requested", sa.Boolean(), nullable=False),
        sa.Column("last_poll_at", sa.Float(), nullable=True),
        sa.Column("last_progress_at", sa.Float(), nullable=True),
        sa.Column("last_note", sa.Text(), nullable=False),
        sa.Column("lease_owner", sa.String(length=80), nullable=True),
        sa.Column("lease_until", sa.Float(), nullable=True),
        sa.Column("requested_by", sa.String(length=80), nullable=False),
        sa.Column("created_at", sa.Float(), nullable=False),
        sa.Column("updated_at", sa.Float(), nullable=False),
        sa.Column("stopped_at", sa.Float(), nullable=True),
        sa.Column("row_version", sa.Integer(), nullable=False),
    )
    op.create_index("ix_quant_feeds_created_at", "quant_feeds", ["created_at"], unique=False)
    op.create_index("ix_quant_feeds_instrument", "quant_feeds", ["instrument"], unique=False)
    op.create_index("ix_quant_feeds_provider_id", "quant_feeds", ["provider_id"], unique=False)
    op.create_index("ix_quant_feeds_status", "quant_feeds", ["status"], unique=False)
    op.create_table(
        "quant_feed_segments",
        sa.Column("id", sa.String(length=32), primary_key=True),
        sa.Column("feed_id", sa.String(length=32), nullable=False),
        sa.Column("seq", sa.Integer(), nullable=False),
        sa.Column("acquisition_id", sa.String(length=32), nullable=False),
        sa.Column("start", sa.Integer(), nullable=False),
        sa.Column("end", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("rows", sa.Integer(), nullable=False),
        sa.Column("invalid", sa.Integer(), nullable=False),
        sa.Column("gaps", sa.Integer(), nullable=False),
        sa.Column("raw_hash", sa.String(length=64), nullable=True),
        sa.Column("recorded_at", sa.Float(), nullable=False),
        sa.UniqueConstraint("feed_id", "seq", name="uq_quant_feed_segment_seq"),
    )
    op.create_index(
        "ix_quant_feed_segments_feed_id", "quant_feed_segments", ["feed_id"], unique=False
    )
    op.create_table(
        "quant_feed_gaps",
        sa.Column("id", sa.String(length=32), primary_key=True),
        sa.Column("feed_id", sa.String(length=32), nullable=False),
        sa.Column("segment_seq", sa.Integer(), nullable=False),
        sa.Column("start", sa.Integer(), nullable=False),
        sa.Column("end", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("recorded_at", sa.Float(), nullable=False),
    )
    op.create_index("ix_quant_feed_gaps_feed_id", "quant_feed_gaps", ["feed_id"], unique=False)
    op.create_table(
        "quant_feed_snapshots",
        sa.Column("id", sa.String(length=128), primary_key=True),
        sa.Column("feed_id", sa.String(length=32), nullable=False),
        sa.Column("seq", sa.Integer(), nullable=False),
        sa.Column("dataset_id", sa.String(length=80), nullable=False),
        sa.Column("version", sa.String(length=40), nullable=False),
        sa.Column("rows", sa.Integer(), nullable=False),
        sa.Column("start", sa.Integer(), nullable=False),
        sa.Column("end", sa.Integer(), nullable=False),
        sa.Column("segments", sa.Integer(), nullable=False),
        sa.Column("gaps", sa.Integer(), nullable=False),
        sa.Column("quality_state", sa.String(length=32), nullable=False),
        sa.Column("assessment_id", sa.String(length=32), nullable=False),
        sa.Column("raw_hash", sa.String(length=64), nullable=False),
        sa.Column("parent", sa.String(length=128), nullable=True),
        sa.Column("requested_by", sa.String(length=80), nullable=False),
        sa.Column("created_at", sa.Float(), nullable=False),
    )
    op.create_index(
        "ix_quant_feed_snapshots_feed_id", "quant_feed_snapshots", ["feed_id"], unique=False
    )


def downgrade() -> None:
    for name in TABLES:
        op.drop_table(name)

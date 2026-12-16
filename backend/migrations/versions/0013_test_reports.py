"""Test bench requests and immutable hashed reports (Master Plan v1 WP2)

Revision ID: 0013_test_reports
Revises: 0012_quant_focus
Create Date: 2026-12-13

Adds ``quant_tests`` (mutable request/progress with optimistic locking) and
``quant_test_reports`` (append-only write-once hashed reports). No existing
table or row is changed. The downgrade drops only these two tables.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0013_test_reports"
down_revision: str | None = "0012_quant_focus"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "quant_tests",
        sa.Column("id", sa.String(length=32), primary_key=True),
        sa.Column("request_hash", sa.String(length=64), nullable=False),
        sa.Column("instrument", sa.String(length=32), nullable=False),
        sa.Column("timeframe", sa.String(length=8), nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("origin", sa.String(length=16), nullable=False),
        sa.Column("depth", sa.String(length=16), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("stage", sa.String(length=24), nullable=False),
        sa.Column("progress", sa.Float(), nullable=False),
        sa.Column("request", sa.Text(), nullable=False),
        sa.Column("plan", sa.Text(), nullable=False),
        sa.Column("strategy", sa.Text(), nullable=True),
        sa.Column("acquisition_ids", sa.Text(), nullable=False),
        sa.Column("dataset_refs", sa.Text(), nullable=False),
        sa.Column("state", sa.Text(), nullable=False),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("workflow_run_id", sa.String(length=40), nullable=True),
        sa.Column("report_id", sa.String(length=32), nullable=True),
        sa.Column("requested_by", sa.String(length=80), nullable=False),
        sa.Column("created_at", sa.Float(), nullable=False),
        sa.Column("updated_at", sa.Float(), nullable=False),
        sa.Column("finished_at", sa.Float(), nullable=True),
        sa.Column("row_version", sa.Integer(), nullable=False),
    )
    for col in ("request_hash", "instrument", "kind", "origin", "status", "created_at"):
        op.create_index(f"ix_quant_tests_{col}", "quant_tests", [col], unique=False)
    op.create_table(
        "quant_test_reports",
        sa.Column("id", sa.String(length=32), primary_key=True),
        sa.Column("test_id", sa.String(length=32), nullable=False),
        sa.Column("request_hash", sa.String(length=64), nullable=False),
        sa.Column("report_hash", sa.String(length=64), nullable=False),
        sa.Column("deterministic_hash", sa.String(length=64), nullable=False),
        sa.Column("created_at", sa.Float(), nullable=False),
        sa.Column("instrument", sa.String(length=32), nullable=False),
        sa.Column("timeframe", sa.String(length=8), nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("verdict", sa.String(length=32), nullable=False),
        sa.Column("outcome", sa.String(length=24), nullable=False),
        sa.Column("origin", sa.String(length=16), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.UniqueConstraint("test_id", name="uq_quant_test_report_test"),
        sa.UniqueConstraint("report_hash"),
    )
    for col in ("test_id", "request_hash", "deterministic_hash", "created_at", "instrument"):
        op.create_index(f"ix_quant_test_reports_{col}", "quant_test_reports", [col], unique=False)


def downgrade() -> None:
    op.drop_table("quant_test_reports")
    op.drop_table("quant_tests")

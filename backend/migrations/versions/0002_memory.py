"""memory tables

Revision ID: 0002_memory
Revises: 0001_baseline
Create Date: 2026-12-08

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0002_memory"
down_revision: str | None = "0001_baseline"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "memories",
        sa.Column("id", sa.String(length=32), primary_key=True),
        sa.Column("owner_id", sa.String(length=80), nullable=False),
        sa.Column("project_id", sa.String(length=80), nullable=True),
        sa.Column("namespace", sa.String(length=120), nullable=False),
        sa.Column("kind", sa.String(length=32), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("summary", sa.Text(), nullable=False),
        sa.Column("trust", sa.String(length=32), nullable=False),
        sa.Column("confidence", sa.Float(), nullable=False),
        sa.Column("importance", sa.Float(), nullable=False),
        sa.Column("importance_source", sa.String(length=32), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("verification", sa.String(length=32), nullable=False),
        sa.Column("fact_key", sa.String(length=120), nullable=True),
        sa.Column("source_id", sa.String(length=32), nullable=True),
        sa.Column("parent_id", sa.String(length=32), nullable=True),
        sa.Column("supersedes", sa.String(length=32), nullable=True),
        sa.Column("retention", sa.String(length=32), nullable=False),
        sa.Column("expires_at", sa.String(length=40), nullable=True),
        sa.Column("tags", sa.String(length=400), nullable=False),
        sa.Column("created_at", sa.String(length=40), nullable=False),
        sa.Column("valid_from", sa.String(length=40), nullable=True),
        sa.Column("valid_to", sa.String(length=40), nullable=True),
        sa.Column("sensitive", sa.Boolean(), nullable=False),
        sa.Column("source_revision", sa.String(length=64), nullable=True),
        sa.Column("evidence_ids", sa.Text(), nullable=False),
        sa.Column("criteria", sa.Text(), nullable=False),
    )
    op.create_index("ix_memories_owner_id", "memories", ["owner_id"])
    op.create_index("ix_memories_project_id", "memories", ["project_id"])
    op.create_table(
        "memory_edges",
        sa.Column("id", sa.String(length=32), primary_key=True),
        sa.Column("owner_id", sa.String(length=80), nullable=False),
        sa.Column("project_id", sa.String(length=80), nullable=True),
        sa.Column("src_id", sa.String(length=32), nullable=False),
        sa.Column("rel", sa.String(length=64), nullable=False),
        sa.Column("dst_id", sa.String(length=32), nullable=False),
        sa.Column("confidence", sa.Float(), nullable=False),
        sa.Column("evidence_id", sa.String(length=32), nullable=True),
        sa.Column("valid_from", sa.String(length=40), nullable=True),
        sa.Column("valid_to", sa.String(length=40), nullable=True),
        sa.Column("current", sa.Boolean(), nullable=False),
    )
    op.create_index("ix_memory_edges_owner_id", "memory_edges", ["owner_id"])
    op.create_table(
        "memory_vectors",
        sa.Column("id", sa.String(length=32), primary_key=True),
        sa.Column("memory_id", sa.String(length=32), nullable=False),
        sa.Column("owner_id", sa.String(length=80), nullable=False),
        sa.Column("model_id", sa.String(length=120), nullable=False),
        sa.Column("dimensions", sa.Integer(), nullable=False),
        sa.Column("vector", sa.Text(), nullable=False),
        sa.Column("created_at", sa.String(length=40), nullable=False),
    )
    op.create_index("ix_memory_vectors_memory_id", "memory_vectors", ["memory_id"])
    op.create_index("ix_memory_vectors_owner_id", "memory_vectors", ["owner_id"])
    op.create_table(
        "memory_audit",
        sa.Column("id", sa.String(length=32), primary_key=True),
        sa.Column("owner_id", sa.String(length=80), nullable=False),
        sa.Column("action", sa.String(length=64), nullable=False),
        sa.Column("memory_id", sa.String(length=32), nullable=False),
        sa.Column("created_at", sa.String(length=40), nullable=False),
    )
    op.create_index("ix_memory_audit_owner_id", "memory_audit", ["owner_id"])


def downgrade() -> None:
    op.drop_table("memory_audit")
    op.drop_table("memory_vectors")
    op.drop_table("memory_edges")
    op.drop_table("memories")

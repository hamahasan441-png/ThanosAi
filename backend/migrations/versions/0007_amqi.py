"""AMQI X knowledge library, ledgers and research programs

Revision ID: 0007_amqi
Revises: 0006_quant
Create Date: 2026-12-09

Knowledge records with lineage, hypothesis lifecycle transitions, the trial
ledger used for multiple-testing correction, the sealed-holdout access
register, the Research Director's decision log, and research programs.
Every table except amqi_programs is append-only (the ORM refuses updates
and deletes). Negative knowledge stays in the Phase 08 table.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0007_amqi"
down_revision: str | None = "0006_quant"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLES = (
    "amqi_programs",
    "amqi_decisions",
    "amqi_holdout_access",
    "amqi_trials",
    "amqi_transitions",
    "amqi_lineage",
    "amqi_records",
)


def upgrade() -> None:
    op.create_table(
        "amqi_decisions",
        sa.Column("id", sa.String(length=32), primary_key=True),
        sa.Column("program_id", sa.String(length=32), nullable=True),
        sa.Column("kind", sa.String(length=40), nullable=False),
        sa.Column("subject", sa.String(length=300), nullable=False),
        sa.Column("decision", sa.String(length=40), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("scores", sa.Text(), nullable=False),
        sa.Column("created_at", sa.Float(), nullable=False),
    )
    op.create_index("ix_amqi_decisions_created_at", "amqi_decisions", ["created_at"])
    op.create_index("ix_amqi_decisions_program_id", "amqi_decisions", ["program_id"])
    op.create_table(
        "amqi_holdout_access",
        sa.Column("id", sa.String(length=32), primary_key=True),
        sa.Column("dataset", sa.String(length=512), nullable=False),
        sa.Column("holdout_start", sa.Integer(), nullable=False),
        sa.Column("config_hash", sa.String(length=64), nullable=False),
        sa.Column("purpose", sa.String(length=200), nullable=False),
        sa.Column("created_at", sa.Float(), nullable=False),
        sa.UniqueConstraint("dataset", "config_hash", name="uq_amqi_holdout"),
    )
    op.create_index("ix_amqi_holdout_access_dataset", "amqi_holdout_access", ["dataset"])
    op.create_table(
        "amqi_lineage",
        sa.Column("id", sa.String(length=32), primary_key=True),
        sa.Column("parent_id", sa.String(length=64), nullable=False),
        sa.Column("child_id", sa.String(length=64), nullable=False),
        sa.Column("relation", sa.String(length=32), nullable=False),
        sa.Column("created_at", sa.Float(), nullable=False),
        sa.UniqueConstraint("parent_id", "child_id", "relation", name="uq_amqi_edge"),
    )
    op.create_index("ix_amqi_lineage_child_id", "amqi_lineage", ["child_id"])
    op.create_index("ix_amqi_lineage_parent_id", "amqi_lineage", ["parent_id"])
    op.create_table(
        "amqi_programs",
        sa.Column("id", sa.String(length=32), primary_key=True),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("config", sa.Text(), nullable=False),
        sa.Column("config_hash", sa.String(length=64), nullable=False),
        sa.Column("plan", sa.Text(), nullable=False),
        sa.Column("cursor", sa.Integer(), nullable=False),
        sa.Column("results", sa.Text(), nullable=False),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("pause_requested", sa.Integer(), nullable=False),
        sa.Column("cancel_requested", sa.Integer(), nullable=False),
        sa.Column("workflow_run_id", sa.String(length=64), nullable=True),
        sa.Column("created_at", sa.Float(), nullable=False),
        sa.Column("updated_at", sa.Float(), nullable=False),
        sa.Column("row_version", sa.Integer(), nullable=False),
    )
    op.create_index("ix_amqi_programs_config_hash", "amqi_programs", ["config_hash"])
    op.create_index("ix_amqi_programs_status", "amqi_programs", ["status"])
    op.create_table(
        "amqi_records",
        sa.Column("id", sa.String(length=32), primary_key=True),
        sa.Column("kind", sa.String(length=32), nullable=False),
        sa.Column("created_at", sa.Float(), nullable=False),
        sa.Column("source", sa.String(length=64), nullable=False),
        sa.Column("dataset", sa.String(length=512), nullable=False),
        sa.Column("instrument", sa.String(length=64), nullable=False),
        sa.Column("timeframe", sa.String(length=8), nullable=False),
        sa.Column("series", sa.String(length=16), nullable=False),
        sa.Column("data_end", sa.Integer(), nullable=False),
        sa.Column("code_version", sa.String(length=64), nullable=False),
        sa.Column("config_hash", sa.String(length=64), nullable=False),
        sa.Column("evidence_grade", sa.String(length=40), nullable=False),
        sa.Column("confidence", sa.Text(), nullable=False),
        sa.Column("limitations", sa.Text(), nullable=False),
        sa.Column("title", sa.String(length=300), nullable=False),
        sa.Column("payload", sa.Text(), nullable=False),
        sa.Column("record_hash", sa.String(length=64), nullable=False),
        sa.UniqueConstraint("kind", "config_hash", name="uq_amqi_record_config"),
    )
    op.create_index("ix_amqi_records_created_at", "amqi_records", ["created_at"])
    op.create_index("ix_amqi_records_dataset", "amqi_records", ["dataset"])
    op.create_index("ix_amqi_records_evidence_grade", "amqi_records", ["evidence_grade"])
    op.create_index("ix_amqi_records_instrument", "amqi_records", ["instrument"])
    op.create_index("ix_amqi_records_kind", "amqi_records", ["kind"])
    op.create_table(
        "amqi_transitions",
        sa.Column("id", sa.String(length=32), primary_key=True),
        sa.Column("hypothesis_id", sa.String(length=64), nullable=False),
        sa.Column("seq", sa.Integer(), nullable=False),
        sa.Column("from_state", sa.String(length=40), nullable=False),
        sa.Column("to_state", sa.String(length=40), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("evidence", sa.Text(), nullable=False),
        sa.Column("created_at", sa.Float(), nullable=False),
        sa.UniqueConstraint("hypothesis_id", "seq", name="uq_amqi_transition"),
    )
    op.create_index("ix_amqi_transitions_hypothesis_id", "amqi_transitions", ["hypothesis_id"])
    op.create_table(
        "amqi_trials",
        sa.Column("id", sa.String(length=32), primary_key=True),
        sa.Column("family", sa.String(length=48), nullable=False),
        sa.Column("config_hash", sa.String(length=64), nullable=False),
        sa.Column("dataset", sa.String(length=512), nullable=False),
        sa.Column("statistic", sa.Float(), nullable=True),
        sa.Column("p_value", sa.Float(), nullable=True),
        sa.Column("n", sa.Integer(), nullable=False),
        sa.Column("signature", sa.Text(), nullable=False),
        sa.Column("repeat_of", sa.String(length=32), nullable=True),
        sa.Column("created_at", sa.Float(), nullable=False),
    )
    op.create_index("ix_amqi_trials_config_hash", "amqi_trials", ["config_hash"])
    op.create_index("ix_amqi_trials_dataset", "amqi_trials", ["dataset"])
    op.create_index("ix_amqi_trials_family", "amqi_trials", ["family"])


def downgrade() -> None:
    for name in TABLES:
        op.drop_table(name)

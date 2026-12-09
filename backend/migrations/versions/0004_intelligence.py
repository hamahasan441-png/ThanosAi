"""chart intelligence and research memory tables

Revision ID: 0004_intelligence
Revises: 0003_research
Create Date: 2026-12-09

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0004_intelligence"
down_revision: str | None = "0003_research"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "research_approvals",
        sa.Column("id", sa.String(length=32), primary_key=True),
        sa.Column("subject_kind", sa.String(length=24), nullable=False),
        sa.Column("subject_id", sa.String(length=64), nullable=False),
        sa.Column("decision", sa.String(length=40), nullable=False),
        sa.Column("actor", sa.String(length=64), nullable=False),
        sa.Column("reason", sa.String(length=None), nullable=False),
        sa.Column("created_at", sa.Float(), nullable=False),
    )
    op.create_index("ix_research_approvals_subject_id", "research_approvals", ["subject_id"])
    op.create_table(
        "research_chart_events",
        sa.Column("event_id", sa.String(length=40), primary_key=True),
        sa.Column("name", sa.String(length=64), nullable=False),
        sa.Column("family", sa.String(length=32), nullable=False),
        sa.Column("instrument", sa.String(length=32), nullable=False),
        sa.Column("timeframe", sa.String(length=8), nullable=False),
        sa.Column("dataset", sa.String(length=160), nullable=False),
        sa.Column("time", sa.Integer(), nullable=False),
        sa.Column("known_at", sa.Integer(), nullable=False),
        sa.Column("record", sa.String(length=None), nullable=False),
        sa.Column("created_at", sa.Float(), nullable=False),
    )
    op.create_index("ix_research_chart_events_name", "research_chart_events", ["name"])
    op.create_index("ix_research_chart_events_family", "research_chart_events", ["family"])
    op.create_index("ix_research_chart_events_instrument", "research_chart_events", ["instrument"])
    op.create_index("ix_research_chart_events_dataset", "research_chart_events", ["dataset"])
    op.create_table(
        "research_hypotheses",
        sa.Column("hypothesis_id", sa.String(length=40), primary_key=True),
        sa.Column("fingerprint", sa.String(length=64), nullable=False),
        sa.Column("template", sa.String(length=64), nullable=False),
        sa.Column("instrument", sa.String(length=32), nullable=False),
        sa.Column("timeframe", sa.String(length=8), nullable=False),
        sa.Column("statement", sa.String(length=None), nullable=False),
        sa.Column("record", sa.String(length=None), nullable=False),
        sa.Column("record_hash", sa.String(length=64), nullable=False),
        sa.Column("created_at", sa.Float(), nullable=False),
    )
    op.create_index("ix_research_hypotheses_fingerprint", "research_hypotheses", ["fingerprint"])
    op.create_index("ix_research_hypotheses_instrument", "research_hypotheses", ["instrument"])
    op.create_table(
        "research_hypothesis_tests",
        sa.Column("id", sa.String(length=32), primary_key=True),
        sa.Column("hypothesis_id", sa.String(length=40), nullable=False),
        sa.Column("dataset", sa.String(length=160), nullable=False),
        sa.Column("data_end", sa.Integer(), nullable=False),
        sa.Column("outcome", sa.String(length=32), nullable=False),
        sa.Column("retest_reason", sa.String(length=64), nullable=False),
        sa.Column("record", sa.String(length=None), nullable=False),
        sa.Column("record_hash", sa.String(length=64), nullable=False),
        sa.Column("created_at", sa.Float(), nullable=False),
    )
    op.create_index(
        "ix_research_hypothesis_tests_hypothesis_id", "research_hypothesis_tests", ["hypothesis_id"]
    )
    op.create_index(
        "ix_research_hypothesis_tests_outcome", "research_hypothesis_tests", ["outcome"]
    )
    op.create_table(
        "research_jobs",
        sa.Column("job_id", sa.String(length=32), primary_key=True),
        sa.Column("kind", sa.String(length=32), nullable=False),
        sa.Column("config_hash", sa.String(length=64), nullable=False),
        sa.Column("config", sa.String(length=None), nullable=False),
        sa.Column("priority", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("stage", sa.String(length=48), nullable=False),
        sa.Column("progress", sa.Float(), nullable=False),
        sa.Column("checkpoint", sa.String(length=None), nullable=False),
        sa.Column("result", sa.String(length=None), nullable=False),
        sa.Column("error", sa.String(length=None), nullable=False),
        sa.Column("resources", sa.String(length=None), nullable=False),
        sa.Column("requested_by", sa.String(length=64), nullable=False),
        sa.Column("created_at", sa.Float(), nullable=False),
        sa.Column("updated_at", sa.Float(), nullable=False),
    )
    op.create_index("ix_research_jobs_kind", "research_jobs", ["kind"])
    op.create_index("ix_research_jobs_config_hash", "research_jobs", ["config_hash"])
    op.create_index("ix_research_jobs_status", "research_jobs", ["status"])
    op.create_table(
        "research_lineage",
        sa.Column("id", sa.String(length=32), primary_key=True),
        sa.Column("child_kind", sa.String(length=16), nullable=False),
        sa.Column("child_id", sa.String(length=64), nullable=False),
        sa.Column("parent_kind", sa.String(length=16), nullable=False),
        sa.Column("parent_id", sa.String(length=64), nullable=False),
        sa.Column("relation", sa.String(length=64), nullable=False),
        sa.Column("created_at", sa.Float(), nullable=False),
    )
    op.create_index("ix_research_lineage_child_kind", "research_lineage", ["child_kind"])
    op.create_index("ix_research_lineage_child_id", "research_lineage", ["child_id"])
    op.create_index("ix_research_lineage_parent_id", "research_lineage", ["parent_id"])
    op.create_table(
        "research_market_profiles",
        sa.Column("profile_version", sa.String(length=40), primary_key=True),
        sa.Column("instrument", sa.String(length=32), nullable=False),
        sa.Column("timeframe", sa.String(length=8), nullable=False),
        sa.Column("dataset", sa.String(length=160), nullable=False),
        sa.Column("series", sa.String(length=16), nullable=False),
        sa.Column("record", sa.String(length=None), nullable=False),
        sa.Column("record_hash", sa.String(length=64), nullable=False),
        sa.Column("created_at", sa.Float(), nullable=False),
    )
    op.create_index(
        "ix_research_market_profiles_instrument", "research_market_profiles", ["instrument"]
    )
    op.create_table(
        "research_pattern_dna",
        sa.Column("version_id", sa.String(length=64), primary_key=True),
        sa.Column("pattern_key", sa.String(length=40), nullable=False),
        sa.Column("name", sa.String(length=96), nullable=False),
        sa.Column("version", sa.String(length=16), nullable=False),
        sa.Column("record", sa.String(length=None), nullable=False),
        sa.Column("record_hash", sa.String(length=64), nullable=False),
        sa.Column("created_at", sa.Float(), nullable=False),
    )
    op.create_index("ix_research_pattern_dna_pattern_key", "research_pattern_dna", ["pattern_key"])
    op.create_table(
        "research_pattern_evaluations",
        sa.Column("id", sa.String(length=32), primary_key=True),
        sa.Column("pattern_key", sa.String(length=40), nullable=False),
        sa.Column("instrument", sa.String(length=32), nullable=False),
        sa.Column("timeframe", sa.String(length=8), nullable=False),
        sa.Column("dataset", sa.String(length=160), nullable=False),
        sa.Column("series", sa.String(length=16), nullable=False),
        sa.Column("evidence_level", sa.String(length=40), nullable=False),
        sa.Column("record", sa.String(length=None), nullable=False),
        sa.Column("record_hash", sa.String(length=64), nullable=False),
        sa.Column("created_at", sa.Float(), nullable=False),
    )
    op.create_index(
        "ix_research_pattern_evaluations_pattern_key",
        "research_pattern_evaluations",
        ["pattern_key"],
    )
    op.create_index(
        "ix_research_pattern_evaluations_instrument", "research_pattern_evaluations", ["instrument"]
    )
    op.create_index(
        "ix_research_pattern_evaluations_evidence_level",
        "research_pattern_evaluations",
        ["evidence_level"],
    )
    op.create_table(
        "research_relationships",
        sa.Column("id", sa.String(length=32), primary_key=True),
        sa.Column("a", sa.String(length=32), nullable=False),
        sa.Column("b", sa.String(length=32), nullable=False),
        sa.Column("timeframe", sa.String(length=8), nullable=False),
        sa.Column("relationship", sa.String(length=40), nullable=False),
        sa.Column("period_end", sa.Integer(), nullable=False),
        sa.Column("revalidate_after", sa.Integer(), nullable=False),
        sa.Column("record", sa.String(length=None), nullable=False),
        sa.Column("record_hash", sa.String(length=64), nullable=False),
        sa.Column("created_at", sa.Float(), nullable=False),
    )
    op.create_index("ix_research_relationships_a", "research_relationships", ["a"])
    op.create_index("ix_research_relationships_b", "research_relationships", ["b"])
    op.create_table(
        "research_reports",
        sa.Column("report_id", sa.String(length=32), primary_key=True),
        sa.Column("kind", sa.String(length=32), nullable=False),
        sa.Column("subject", sa.String(length=160), nullable=False),
        sa.Column("report_hash", sa.String(length=64), nullable=False),
        sa.Column("record", sa.String(length=None), nullable=False),
        sa.Column("created_at", sa.Float(), nullable=False),
    )
    op.create_index("ix_research_reports_subject", "research_reports", ["subject"])
    op.create_table(
        "research_schedules",
        sa.Column("schedule_id", sa.String(length=32), primary_key=True),
        sa.Column("name", sa.String(length=96), nullable=False),
        sa.Column("kind", sa.String(length=32), nullable=False),
        sa.Column("config", sa.String(length=None), nullable=False),
        sa.Column("interval_s", sa.Integer(), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("last_run", sa.Float(), nullable=False),
        sa.Column("next_run", sa.Float(), nullable=False),
        sa.Column("created_at", sa.Float(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("research_schedules")
    op.drop_table("research_reports")
    op.drop_table("research_relationships")
    op.drop_table("research_pattern_evaluations")
    op.drop_table("research_pattern_dna")
    op.drop_table("research_market_profiles")
    op.drop_table("research_lineage")
    op.drop_table("research_jobs")
    op.drop_table("research_hypothesis_tests")
    op.drop_table("research_hypotheses")
    op.drop_table("research_chart_events")
    op.drop_table("research_approvals")

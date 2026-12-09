"""quantitative research lab tables

Revision ID: 0006_quant
Revises: 0005_workflows
Create Date: 2026-12-09

Providers' health history, instrument metadata versions, acquisitions and
their chunk ledger, raw object references, dataset provenance, quality
assessments, experiments with their dataset dependencies, runs, results and
comparisons. Dataset bars stay in the Phase 08 dataset store; nothing here
duplicates it.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0006_quant"
down_revision: str | None = "0005_workflows"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "quant_acquisition_chunks",
        sa.Column("id", sa.String(length=32), primary_key=True),
        sa.Column("acquisition_id", sa.String(length=32), nullable=False),
        sa.Column("seq", sa.Integer(), nullable=False),
        sa.Column("start", sa.Integer(), nullable=False),
        sa.Column("end", sa.Integer(), nullable=False),
        sa.Column("key", sa.String(length=80), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("raw_sha256", sa.String(length=64), nullable=True),
        sa.Column("http_status", sa.Integer(), nullable=True),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("rows", sa.Integer(), nullable=False),
        sa.Column("invalid", sa.Integer(), nullable=False),
        sa.Column("out_of_range", sa.Integer(), nullable=False),
        sa.Column("meta", sa.Text(), nullable=False),
        sa.Column("updated_at", sa.Float(), nullable=False),
        sa.Column("row_version", sa.Integer(), nullable=False),
        sa.UniqueConstraint("acquisition_id", "seq", name="uq_quant_chunk_seq"),
    )
    op.create_index(
        "ix_quant_acquisition_chunks_acquisition_id", "quant_acquisition_chunks", ["acquisition_id"]
    )
    op.create_index("ix_quant_acquisition_chunks_status", "quant_acquisition_chunks", ["status"])
    op.create_table(
        "quant_acquisitions",
        sa.Column("id", sa.String(length=32), primary_key=True),
        sa.Column("idempotency_key", sa.String(length=64), nullable=False, unique=True),
        sa.Column("provider_id", sa.String(length=32), nullable=False),
        sa.Column("instrument", sa.String(length=32), nullable=False),
        sa.Column("provider_symbol", sa.String(length=32), nullable=False),
        sa.Column("timeframe", sa.String(length=8), nullable=False),
        sa.Column("start", sa.Integer(), nullable=False),
        sa.Column("end", sa.Integer(), nullable=False),
        sa.Column("options", sa.Text(), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("cancel_requested", sa.Boolean(), nullable=False),
        sa.Column("chunks_total", sa.Integer(), nullable=False),
        sa.Column("chunks_done", sa.Integer(), nullable=False),
        sa.Column("rows", sa.Integer(), nullable=False),
        sa.Column("raw_bytes", sa.Integer(), nullable=False),
        sa.Column("report", sa.Text(), nullable=False),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("dataset_id", sa.String(length=80), nullable=True),
        sa.Column("dataset_version", sa.String(length=40), nullable=True),
        sa.Column("requested_by", sa.String(length=80), nullable=False),
        sa.Column("workflow_run_id", sa.String(length=40), nullable=True),
        sa.Column("live", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.Float(), nullable=False),
        sa.Column("updated_at", sa.Float(), nullable=False),
        sa.Column("started_at", sa.Float(), nullable=True),
        sa.Column("finished_at", sa.Float(), nullable=True),
        sa.Column("row_version", sa.Integer(), nullable=False),
    )
    op.create_index("ix_quant_acquisitions_created_at", "quant_acquisitions", ["created_at"])
    op.create_index("ix_quant_acquisitions_instrument", "quant_acquisitions", ["instrument"])
    op.create_index("ix_quant_acquisitions_provider_id", "quant_acquisitions", ["provider_id"])
    op.create_index("ix_quant_acquisitions_status", "quant_acquisitions", ["status"])
    op.create_table(
        "quant_comparisons",
        sa.Column("id", sa.String(length=32), primary_key=True),
        sa.Column("experiment_ids", sa.Text(), nullable=False),
        sa.Column("compatible", sa.Boolean(), nullable=False),
        sa.Column("record", sa.Text(), nullable=False),
        sa.Column("created_at", sa.Float(), nullable=False),
    )
    op.create_table(
        "quant_dataset_provenance",
        sa.Column("id", sa.String(length=128), primary_key=True),
        sa.Column("dataset_id", sa.String(length=80), nullable=False),
        sa.Column("version", sa.String(length=40), nullable=False),
        sa.Column("instrument", sa.String(length=32), nullable=False),
        sa.Column("timeframe", sa.String(length=8), nullable=False),
        sa.Column("provider_id", sa.String(length=32), nullable=False),
        sa.Column("source_id", sa.String(length=255), nullable=False),
        sa.Column("acquisition_id", sa.String(length=32), nullable=True),
        sa.Column("parameters", sa.Text(), nullable=False),
        sa.Column("normalization_version", sa.String(length=16), nullable=False),
        sa.Column("validation_version", sa.String(length=16), nullable=False),
        sa.Column("raw_hash", sa.String(length=64), nullable=False),
        sa.Column("normalized_hash", sa.String(length=64), nullable=False),
        sa.Column("code_version", sa.String(length=64), nullable=False),
        sa.Column("instrument_metadata_version", sa.String(length=32), nullable=False),
        sa.Column("parent", sa.String(length=128), nullable=True),
        sa.Column("relation", sa.String(length=32), nullable=True),
        sa.Column("created_at", sa.Float(), nullable=False),
    )
    op.create_index(
        "ix_quant_dataset_provenance_created_at", "quant_dataset_provenance", ["created_at"]
    )
    op.create_index(
        "ix_quant_dataset_provenance_dataset_id", "quant_dataset_provenance", ["dataset_id"]
    )
    op.create_index(
        "ix_quant_dataset_provenance_instrument", "quant_dataset_provenance", ["instrument"]
    )
    op.create_index(
        "ix_quant_dataset_provenance_provider_id", "quant_dataset_provenance", ["provider_id"]
    )
    op.create_table(
        "quant_experiment_dependencies",
        sa.Column("id", sa.String(length=32), primary_key=True),
        sa.Column("experiment_id", sa.String(length=32), nullable=False),
        sa.Column("dataset_id", sa.String(length=80), nullable=False),
        sa.Column("version", sa.String(length=40), nullable=False),
        sa.Column("content_hash", sa.String(length=64), nullable=False),
        sa.Column("assessment_id", sa.String(length=32), nullable=True),
    )
    op.create_index(
        "ix_quant_experiment_dependencies_dataset_id",
        "quant_experiment_dependencies",
        ["dataset_id"],
    )
    op.create_index(
        "ix_quant_experiment_dependencies_experiment_id",
        "quant_experiment_dependencies",
        ["experiment_id"],
    )
    op.create_table(
        "quant_experiments",
        sa.Column("id", sa.String(length=32), primary_key=True),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("kind", sa.String(length=32), nullable=False),
        sa.Column("config_hash", sa.String(length=64), nullable=False),
        sa.Column("spec", sa.Text(), nullable=False),
        sa.Column("code_version", sa.String(length=64), nullable=False),
        sa.Column("repeat_of", sa.String(length=32), nullable=True),
        sa.Column("created_by", sa.String(length=80), nullable=False),
        sa.Column("created_at", sa.Float(), nullable=False),
    )
    op.create_index("ix_quant_experiments_config_hash", "quant_experiments", ["config_hash"])
    op.create_index("ix_quant_experiments_created_at", "quant_experiments", ["created_at"])
    op.create_index("ix_quant_experiments_kind", "quant_experiments", ["kind"])
    op.create_table(
        "quant_instrument_versions",
        sa.Column("id", sa.String(length=32), primary_key=True),
        sa.Column("symbol", sa.String(length=32), nullable=False),
        sa.Column("metadata_version", sa.String(length=32), nullable=False),
        sa.Column("record", sa.Text(), nullable=False),
        sa.Column("created_at", sa.Float(), nullable=False),
        sa.UniqueConstraint("symbol", "metadata_version", name="uq_quant_instrument_version"),
    )
    op.create_index("ix_quant_instrument_versions_symbol", "quant_instrument_versions", ["symbol"])
    op.create_table(
        "quant_provider_events",
        sa.Column("id", sa.String(length=32), primary_key=True),
        sa.Column("provider_id", sa.String(length=32), nullable=False),
        sa.Column("kind", sa.String(length=24), nullable=False),
        sa.Column("acquisition_id", sa.String(length=32), nullable=True),
        sa.Column("http_status", sa.Integer(), nullable=True),
        sa.Column("detail", sa.Text(), nullable=False),
        sa.Column("live", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.Float(), nullable=False),
    )
    op.create_index("ix_quant_provider_events_created_at", "quant_provider_events", ["created_at"])
    op.create_index(
        "ix_quant_provider_events_provider_id", "quant_provider_events", ["provider_id"]
    )
    op.create_table(
        "quant_quality_assessments",
        sa.Column("id", sa.String(length=32), primary_key=True),
        sa.Column("dataset_id", sa.String(length=80), nullable=False),
        sa.Column("version", sa.String(length=40), nullable=False),
        sa.Column("content_hash", sa.String(length=64), nullable=False),
        sa.Column("validation_version", sa.String(length=16), nullable=False),
        sa.Column("state", sa.String(length=32), nullable=False),
        sa.Column("aggregate_score", sa.Float(), nullable=False),
        sa.Column("record", sa.Text(), nullable=False),
        sa.Column("created_at", sa.Float(), nullable=False),
    )
    op.create_index(
        "ix_quant_quality_assessments_created_at", "quant_quality_assessments", ["created_at"]
    )
    op.create_index(
        "ix_quant_quality_assessments_dataset_id", "quant_quality_assessments", ["dataset_id"]
    )
    op.create_index("ix_quant_quality_assessments_state", "quant_quality_assessments", ["state"])
    op.create_table(
        "quant_raw_objects",
        sa.Column("sha256", sa.String(length=64), primary_key=True),
        sa.Column("provider_id", sa.String(length=32), nullable=False),
        sa.Column("path", sa.String(length=255), nullable=False),
        sa.Column("bytes", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.Float(), nullable=False),
    )
    op.create_table(
        "quant_results",
        sa.Column("id", sa.String(length=32), primary_key=True),
        sa.Column("run_id", sa.String(length=32), nullable=False, unique=True),
        sa.Column("experiment_id", sa.String(length=32), nullable=False),
        sa.Column("config_hash", sa.String(length=64), nullable=False),
        sa.Column("result_hash", sa.String(length=64), nullable=False),
        sa.Column("record", sa.Text(), nullable=False),
        sa.Column("environment", sa.Text(), nullable=False),
        sa.Column("created_at", sa.Float(), nullable=False),
    )
    op.create_index("ix_quant_results_config_hash", "quant_results", ["config_hash"])
    op.create_index("ix_quant_results_experiment_id", "quant_results", ["experiment_id"])
    op.create_table(
        "quant_runs",
        sa.Column("id", sa.String(length=32), primary_key=True),
        sa.Column("experiment_id", sa.String(length=32), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("units_total", sa.Integer(), nullable=False),
        sa.Column("units_done", sa.Integer(), nullable=False),
        sa.Column("state", sa.Text(), nullable=False),
        sa.Column("cancel_requested", sa.Boolean(), nullable=False),
        sa.Column("workflow_run_id", sa.String(length=40), nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("requested_by", sa.String(length=80), nullable=False),
        sa.Column("created_at", sa.Float(), nullable=False),
        sa.Column("updated_at", sa.Float(), nullable=False),
        sa.Column("started_at", sa.Float(), nullable=True),
        sa.Column("finished_at", sa.Float(), nullable=True),
        sa.Column("row_version", sa.Integer(), nullable=False),
    )
    op.create_index("ix_quant_runs_created_at", "quant_runs", ["created_at"])
    op.create_index("ix_quant_runs_experiment_id", "quant_runs", ["experiment_id"])
    op.create_index("ix_quant_runs_status", "quant_runs", ["status"])


def downgrade() -> None:
    op.drop_table("quant_runs")
    op.drop_table("quant_results")
    op.drop_table("quant_raw_objects")
    op.drop_table("quant_quality_assessments")
    op.drop_table("quant_provider_events")
    op.drop_table("quant_instrument_versions")
    op.drop_table("quant_experiments")
    op.drop_table("quant_experiment_dependencies")
    op.drop_table("quant_dataset_provenance")
    op.drop_table("quant_comparisons")
    op.drop_table("quant_acquisitions")
    op.drop_table("quant_acquisition_chunks")

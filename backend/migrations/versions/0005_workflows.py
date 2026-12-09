"""workflow and automation engine tables

Revision ID: 0005_workflows
Revises: 0004_intelligence
Create Date: 2026-12-09

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0005_workflows"
down_revision: str | None = "0004_intelligence"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "wf_definitions",
        sa.Column("id", sa.String(length=64), primary_key=True),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("latest_version", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.Float(), nullable=False),
        sa.Column("updated_at", sa.Float(), nullable=False),
        sa.Column("row_version", sa.Integer(), nullable=False),
    )
    op.create_table(
        "wf_versions",
        sa.Column("id", sa.String(length=80), primary_key=True),
        sa.Column("workflow_id", sa.String(length=64), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("content_hash", sa.String(length=64), nullable=False),
        sa.Column("spec", sa.Text(), nullable=False),
        sa.Column("created_by", sa.String(length=120), nullable=False),
        sa.Column("created_at", sa.Float(), nullable=False),
        sa.UniqueConstraint("workflow_id", "version", name="uq_wf_versions_version"),
    )
    op.create_index("ix_wf_versions_content_hash", "wf_versions", ["content_hash"])
    op.create_index("ix_wf_versions_workflow_id", "wf_versions", ["workflow_id"])
    op.create_table(
        "wf_executions",
        sa.Column("id", sa.String(length=32), primary_key=True),
        sa.Column("workflow_id", sa.String(length=64), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("content_hash", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("inputs", sa.Text(), nullable=False),
        sa.Column("outputs", sa.Text(), nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("correlation_id", sa.String(length=64), nullable=False),
        sa.Column("idempotency_key", sa.String(length=200), nullable=True),
        sa.Column("trigger", sa.String(length=16), nullable=False),
        sa.Column("trigger_ref", sa.String(length=200), nullable=False),
        sa.Column("parent_execution_id", sa.String(length=32), nullable=True),
        sa.Column("parent_step_id", sa.String(length=48), nullable=True),
        sa.Column("depth", sa.Integer(), nullable=False),
        sa.Column("chain_depth", sa.Integer(), nullable=False),
        sa.Column("advance_count", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.Float(), nullable=False),
        sa.Column("started_at", sa.Float(), nullable=True),
        sa.Column("finished_at", sa.Float(), nullable=True),
        sa.Column("deadline_at", sa.Float(), nullable=False),
        sa.Column("updated_at", sa.Float(), nullable=False),
        sa.Column("row_version", sa.Integer(), nullable=False),
    )
    op.create_index("ix_wf_executions_correlation_id", "wf_executions", ["correlation_id"])
    op.create_index("ix_wf_executions_created_at", "wf_executions", ["created_at"])
    op.create_index("ix_wf_executions_idempotency_key", "wf_executions", ["idempotency_key"])
    op.create_index(
        "ix_wf_executions_parent_execution_id", "wf_executions", ["parent_execution_id"]
    )
    op.create_index("ix_wf_executions_status", "wf_executions", ["status"])
    op.create_index("ix_wf_executions_updated_at", "wf_executions", ["updated_at"])
    op.create_index("ix_wf_executions_workflow_id", "wf_executions", ["workflow_id"])
    op.create_table(
        "wf_step_executions",
        sa.Column("id", sa.String(length=84), primary_key=True),
        sa.Column("execution_id", sa.String(length=32), nullable=False),
        sa.Column("step_id", sa.String(length=48), nullable=False),
        sa.Column("step_type", sa.String(length=16), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("attempt", sa.Integer(), nullable=False),
        sa.Column("polls", sa.Integer(), nullable=False),
        sa.Column("output", sa.Text(), nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("external_ref", sa.Text(), nullable=True),
        sa.Column("outcome_uncertain", sa.Boolean(), nullable=False),
        sa.Column("available_at", sa.Float(), nullable=True),
        sa.Column("lease_owner", sa.String(length=80), nullable=True),
        sa.Column("lease_expires_at", sa.Float(), nullable=True),
        sa.Column("approval_id", sa.String(length=40), nullable=True),
        sa.Column("child_execution_id", sa.String(length=32), nullable=True),
        sa.Column("started_at", sa.Float(), nullable=True),
        sa.Column("finished_at", sa.Float(), nullable=True),
        sa.Column("updated_at", sa.Float(), nullable=False),
        sa.Column("row_version", sa.Integer(), nullable=False),
    )
    op.create_index("ix_wf_step_executions_available_at", "wf_step_executions", ["available_at"])
    op.create_index("ix_wf_step_executions_execution_id", "wf_step_executions", ["execution_id"])
    op.create_index(
        "ix_wf_step_executions_lease_expires_at", "wf_step_executions", ["lease_expires_at"]
    )
    op.create_index("ix_wf_step_executions_status", "wf_step_executions", ["status"])
    op.create_index("ix_wf_step_executions_updated_at", "wf_step_executions", ["updated_at"])
    op.create_table(
        "wf_transitions",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("execution_id", sa.String(length=32), nullable=False),
        sa.Column("step_id", sa.String(length=48), nullable=True),
        sa.Column("kind", sa.String(length=8), nullable=False),
        sa.Column("old", sa.String(length=24), nullable=False),
        sa.Column("new", sa.String(length=24), nullable=False),
        sa.Column("at", sa.Float(), nullable=False),
        sa.Column("reason", sa.String(length=400), nullable=False),
        sa.Column("worker_id", sa.String(length=80), nullable=False),
        sa.Column("correlation_id", sa.String(length=64), nullable=False),
        sa.Column("attempt", sa.Integer(), nullable=False),
    )
    op.create_index("ix_wf_transitions_execution_id", "wf_transitions", ["execution_id"])
    op.create_table(
        "wf_attempts",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("execution_id", sa.String(length=32), nullable=False),
        sa.Column("step_row", sa.String(length=84), nullable=False),
        sa.Column("step_id", sa.String(length=48), nullable=False),
        sa.Column("attempt", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(length=8), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("started_at", sa.Float(), nullable=False),
        sa.Column("finished_at", sa.Float(), nullable=True),
        sa.Column("duration_ms", sa.Integer(), nullable=True),
        sa.Column("error_category", sa.String(length=32), nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("worker_id", sa.String(length=80), nullable=False),
        sa.Column("idempotency_key", sa.String(length=200), nullable=False),
    )
    op.create_index("ix_wf_attempts_execution_id", "wf_attempts", ["execution_id"])
    op.create_index("ix_wf_attempts_step_row", "wf_attempts", ["step_row"])
    op.create_table(
        "wf_schedules",
        sa.Column("id", sa.String(length=32), primary_key=True),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("workflow_id", sa.String(length=64), nullable=False),
        sa.Column("version", sa.Integer(), nullable=True),
        sa.Column("kind", sa.String(length=10), nullable=False),
        sa.Column("cron", sa.String(length=120), nullable=True),
        sa.Column("interval_s", sa.Float(), nullable=True),
        sa.Column("run_at", sa.Float(), nullable=True),
        sa.Column("timezone", sa.String(length=64), nullable=False),
        sa.Column("start_at", sa.Float(), nullable=True),
        sa.Column("end_at", sa.Float(), nullable=True),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("missed_policy", sa.String(length=12), nullable=False),
        sa.Column("inputs", sa.Text(), nullable=False),
        sa.Column("next_run_at", sa.Float(), nullable=True),
        sa.Column("last_run_at", sa.Float(), nullable=True),
        sa.Column("last_execution_id", sa.String(length=32), nullable=True),
        sa.Column("created_at", sa.Float(), nullable=False),
        sa.Column("updated_at", sa.Float(), nullable=False),
        sa.Column("row_version", sa.Integer(), nullable=False),
    )
    op.create_index("ix_wf_schedules_next_run_at", "wf_schedules", ["next_run_at"])
    op.create_index("ix_wf_schedules_workflow_id", "wf_schedules", ["workflow_id"])
    op.create_table(
        "wf_schedule_runs",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("schedule_id", sa.String(length=32), nullable=False),
        sa.Column("due_at", sa.Float(), nullable=False),
        sa.Column("fired_at", sa.Float(), nullable=False),
        sa.Column("status", sa.String(length=12), nullable=False),
        sa.Column("execution_id", sa.String(length=32), nullable=True),
        sa.Column("scheduler_id", sa.String(length=80), nullable=False),
        sa.Column("note", sa.String(length=200), nullable=False),
        sa.UniqueConstraint("schedule_id", "due_at", name="uq_wf_schedule_runs_due"),
    )
    op.create_index("ix_wf_schedule_runs_schedule_id", "wf_schedule_runs", ["schedule_id"])
    op.create_table(
        "wf_approvals",
        sa.Column("id", sa.String(length=40), primary_key=True),
        sa.Column("execution_id", sa.String(length=32), nullable=False),
        sa.Column("step_id", sa.String(length=48), nullable=False),
        sa.Column("step_row", sa.String(length=84), nullable=False),
        sa.Column("attempt", sa.Integer(), nullable=False),
        sa.Column("action", sa.String(length=200), nullable=False),
        sa.Column("action_hash", sa.String(length=64), nullable=False),
        sa.Column("content_hash", sa.String(length=64), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("risk", sa.String(length=8), nullable=False),
        sa.Column("status", sa.String(length=12), nullable=False),
        sa.Column("requested_at", sa.Float(), nullable=False),
        sa.Column("expires_at", sa.Float(), nullable=False),
        sa.Column("decided_at", sa.Float(), nullable=True),
        sa.Column("approver_ref", sa.String(length=160), nullable=True),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("row_version", sa.Integer(), nullable=False),
    )
    op.create_index("ix_wf_approvals_execution_id", "wf_approvals", ["execution_id"])
    op.create_index("ix_wf_approvals_expires_at", "wf_approvals", ["expires_at"])
    op.create_index("ix_wf_approvals_status", "wf_approvals", ["status"])
    op.create_table(
        "wf_workers",
        sa.Column("id", sa.String(length=80), primary_key=True),
        sa.Column("hostname", sa.String(length=120), nullable=False),
        sa.Column("pid", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=12), nullable=False),
        sa.Column("concurrency", sa.Integer(), nullable=False),
        sa.Column("queue_mode", sa.String(length=12), nullable=False),
        sa.Column("version", sa.String(length=32), nullable=False),
        sa.Column("started_at", sa.Float(), nullable=False),
        sa.Column("heartbeat_at", sa.Float(), nullable=False),
        sa.Column("stopped_at", sa.Float(), nullable=True),
    )
    op.create_index("ix_wf_workers_heartbeat_at", "wf_workers", ["heartbeat_at"])
    op.create_index("ix_wf_workers_status", "wf_workers", ["status"])
    op.create_table(
        "wf_heartbeats",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("worker_id", sa.String(length=80), nullable=False),
        sa.Column("at", sa.Float(), nullable=False),
        sa.Column("active_steps", sa.Integer(), nullable=False),
        sa.Column("queue_mode", sa.String(length=12), nullable=False),
    )
    op.create_index("ix_wf_heartbeats_at", "wf_heartbeats", ["at"])
    op.create_index("ix_wf_heartbeats_worker_id", "wf_heartbeats", ["worker_id"])
    op.create_table(
        "wf_outbox",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("kind", sa.String(length=12), nullable=False),
        sa.Column("ref", sa.String(length=84), nullable=False),
        sa.Column("created_at", sa.Float(), nullable=False),
        sa.Column("published_at", sa.Float(), nullable=True),
        sa.Column("published_via", sa.String(length=80), nullable=True),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("last_error", sa.String(length=400), nullable=True),
    )
    op.create_index("ix_wf_outbox_published_at", "wf_outbox", ["published_at"])
    op.create_table(
        "wf_dead_letters",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("source", sa.String(length=16), nullable=False),
        sa.Column("message_id", sa.String(length=64), nullable=False),
        sa.Column("kind", sa.String(length=12), nullable=False),
        sa.Column("ref", sa.String(length=84), nullable=False),
        sa.Column("reason", sa.String(length=400), nullable=False),
        sa.Column("deliveries", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.Float(), nullable=False),
        sa.Column("resolved_at", sa.Float(), nullable=True),
        sa.Column("resolution", sa.String(length=200), nullable=True),
    )
    op.create_index("ix_wf_dead_letters_created_at", "wf_dead_letters", ["created_at"])
    op.create_index("ix_wf_dead_letters_ref", "wf_dead_letters", ["ref"])
    op.create_table(
        "wf_idempotency",
        sa.Column("key", sa.String(length=200), primary_key=True),
        sa.Column("scope", sa.String(length=32), nullable=False),
        sa.Column("request_hash", sa.String(length=64), nullable=False),
        sa.Column("result_ref", sa.String(length=84), nullable=False),
        sa.Column("created_at", sa.Float(), nullable=False),
        sa.Column("expires_at", sa.Float(), nullable=False),
    )
    op.create_index("ix_wf_idempotency_expires_at", "wf_idempotency", ["expires_at"])
    op.create_table(
        "wf_events",
        sa.Column("id", sa.String(length=96), primary_key=True),
        sa.Column("type", sa.String(length=96), nullable=False),
        sa.Column("source", sa.String(length=120), nullable=False),
        sa.Column("correlation_id", sa.String(length=64), nullable=False),
        sa.Column("schema_version", sa.Integer(), nullable=False),
        sa.Column("payload", sa.Text(), nullable=False),
        sa.Column("occurred_at", sa.Float(), nullable=False),
        sa.Column("execution_id", sa.String(length=32), nullable=True),
        sa.Column("chain_depth", sa.Integer(), nullable=False),
    )
    op.create_index("ix_wf_events_correlation_id", "wf_events", ["correlation_id"])
    op.create_index("ix_wf_events_execution_id", "wf_events", ["execution_id"])
    op.create_index("ix_wf_events_occurred_at", "wf_events", ["occurred_at"])
    op.create_index("ix_wf_events_type", "wf_events", ["type"])
    op.create_table(
        "wf_subscriptions",
        sa.Column("id", sa.String(length=32), primary_key=True),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("event_type", sa.String(length=96), nullable=False),
        sa.Column("filter", sa.Text(), nullable=False),
        sa.Column("workflow_id", sa.String(length=64), nullable=False),
        sa.Column("version", sa.Integer(), nullable=True),
        sa.Column("inputs", sa.Text(), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("max_per_hour", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.Float(), nullable=False),
        sa.Column("updated_at", sa.Float(), nullable=False),
        sa.Column("row_version", sa.Integer(), nullable=False),
    )
    op.create_index("ix_wf_subscriptions_event_type", "wf_subscriptions", ["event_type"])
    op.create_table(
        "wf_event_deliveries",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("event_id", sa.String(length=96), nullable=False),
        sa.Column("subscription_id", sa.String(length=32), nullable=False),
        sa.Column("status", sa.String(length=12), nullable=False),
        sa.Column("execution_id", sa.String(length=32), nullable=True),
        sa.Column("reason", sa.String(length=200), nullable=False),
        sa.Column("at", sa.Float(), nullable=False),
        sa.UniqueConstraint("event_id", "subscription_id", name="uq_wf_event_deliveries_pair"),
    )
    op.create_index("ix_wf_event_deliveries_event_id", "wf_event_deliveries", ["event_id"])
    op.create_index(
        "ix_wf_event_deliveries_subscription_id", "wf_event_deliveries", ["subscription_id"]
    )


def downgrade() -> None:
    op.drop_table("wf_event_deliveries")
    op.drop_table("wf_subscriptions")
    op.drop_table("wf_events")
    op.drop_table("wf_idempotency")
    op.drop_table("wf_dead_letters")
    op.drop_table("wf_outbox")
    op.drop_table("wf_heartbeats")
    op.drop_table("wf_workers")
    op.drop_table("wf_approvals")
    op.drop_table("wf_schedule_runs")
    op.drop_table("wf_schedules")
    op.drop_table("wf_attempts")
    op.drop_table("wf_transitions")
    op.drop_table("wf_step_executions")
    op.drop_table("wf_executions")
    op.drop_table("wf_versions")
    op.drop_table("wf_definitions")

"""Security: users, sessions, service tokens, the hash-chained audit trail,
security events, incidents and evidence, idempotency records, the agent
permission registry (policies, grants, kill switches, usage), MT5 bridge
keys and nonces, recovery runs, backups and configuration snapshots

Revision ID: 0009_security
Revises: 0008_trading
Create Date: 2026-12-09

Generated from backend/app/security/store.py (SecurityBase metadata). On
PostgreSQL, triggers refuse UPDATE and DELETE on sec_audit and sec_evidence,
in addition to the ORM guard. A database owner can still drop a trigger:
that is why the audit trail is hash-chained and verified (see
docs/PHASE14_SECURITY_ARCHITECTURE.md). Secrets are stored hashed (tokens,
recovery codes) or encrypted (TOTP secrets, bridge keys); nothing here holds
a plaintext credential.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0009_security"
down_revision: str | None = "0008_trading"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLES = (
    "sec_users",
    "sec_sessions",
    "sec_service_tokens",
    "sec_recovery_runs",
    "sec_recovery_codes",
    "sec_nonces",
    "sec_mt5_keys",
    "sec_incidents",
    "sec_idempotency",
    "sec_evidence",
    "sec_events",
    "sec_config_snapshots",
    "sec_backups",
    "sec_audit",
    "sec_agent_usage",
    "sec_agent_policies",
    "sec_agent_kill",
    "sec_agent_grants",
)
APPEND_ONLY = ("sec_audit", "sec_evidence")


def upgrade() -> None:
    op.create_table(
        "sec_agent_grants",
        sa.Column("id", sa.String(length=32), primary_key=True),
        sa.Column("agent_id", sa.String(length=120), nullable=False),
        sa.Column("capability", sa.String(length=120), nullable=False),
        sa.Column("granted_by", sa.String(length=120), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("created_at", sa.Float(), nullable=False),
        sa.Column("expires_at", sa.Float(), nullable=False),
        sa.Column("revoked_at", sa.Float(), nullable=True),
        sa.Column("revoked_by", sa.String(length=120), nullable=False),
    )
    op.create_index("ix_sec_agent_grants_agent_id", "sec_agent_grants", ["agent_id"], unique=False)
    op.create_table(
        "sec_agent_kill",
        sa.Column("id", sa.String(length=32), primary_key=True),
        sa.Column("scope", sa.String(length=16), nullable=False),
        sa.Column("target", sa.String(length=120), nullable=False),
        sa.Column("engaged", sa.Boolean(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("actor", sa.String(length=120), nullable=False),
        sa.Column("at", sa.Float(), nullable=False),
    )
    op.create_index("ix_sec_agent_kill_at", "sec_agent_kill", ["at"], unique=False)
    op.create_table(
        "sec_agent_policies",
        sa.Column("id", sa.String(length=32), primary_key=True),
        sa.Column("agent_id", sa.String(length=120), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("body_hash", sa.String(length=64), nullable=False),
        sa.Column("created_by", sa.String(length=120), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("created_at", sa.Float(), nullable=False),
        sa.UniqueConstraint("agent_id", "version"),
    )
    op.create_index(
        "ix_sec_agent_policies_agent_id", "sec_agent_policies", ["agent_id"], unique=False
    )
    op.create_table(
        "sec_agent_usage",
        sa.Column("id", sa.String(length=32), primary_key=True),
        sa.Column("agent_id", sa.String(length=120), nullable=False),
        sa.Column("day", sa.String(length=10), nullable=False),
        sa.Column("calls", sa.Integer(), nullable=False),
        sa.Column("denied", sa.Integer(), nullable=False),
        sa.Column("seconds", sa.Float(), nullable=False),
        sa.UniqueConstraint("agent_id", "day"),
    )
    op.create_index("ix_sec_agent_usage_agent_id", "sec_agent_usage", ["agent_id"], unique=False)
    op.create_table(
        "sec_audit",
        sa.Column("seq", sa.Integer(), primary_key=True, autoincrement=False),
        sa.Column("event_id", sa.String(length=32), nullable=False),
        sa.Column("at", sa.Float(), nullable=False),
        sa.Column("actor", sa.String(length=120), nullable=False),
        sa.Column("actor_type", sa.String(length=24), nullable=False),
        sa.Column("action", sa.String(length=120), nullable=False),
        sa.Column("resource", sa.String(length=300), nullable=False),
        sa.Column("decision", sa.String(length=16), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("request_id", sa.String(length=64), nullable=False),
        sa.Column("correlation_id", sa.String(length=64), nullable=False),
        sa.Column("detail", sa.Text(), nullable=False),
        sa.Column("prev_hash", sa.String(length=64), nullable=False),
        sa.Column("hash", sa.String(length=64), nullable=False),
        sa.UniqueConstraint("event_id"),
    )
    op.create_index("ix_sec_audit_event_id", "sec_audit", ["event_id"], unique=True)
    op.create_index("ix_sec_audit_at", "sec_audit", ["at"], unique=False)
    op.create_index("ix_sec_audit_action", "sec_audit", ["action"], unique=False)
    op.create_table(
        "sec_backups",
        sa.Column("id", sa.String(length=32), primary_key=True),
        sa.Column("path", sa.Text(), nullable=False),
        sa.Column("created_at", sa.Float(), nullable=False),
        sa.Column("created_by", sa.String(length=120), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column("size", sa.Integer(), nullable=False),
        sa.Column("encrypted", sa.Boolean(), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("verified_at", sa.Float(), nullable=True),
        sa.Column("restore_tested_at", sa.Float(), nullable=True),
        sa.Column("detail", sa.Text(), nullable=False),
    )
    op.create_table(
        "sec_config_snapshots",
        sa.Column("id", sa.String(length=32), primary_key=True),
        sa.Column("created_at", sa.Float(), nullable=False),
        sa.Column("created_by", sa.String(length=120), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("body_hash", sa.String(length=64), nullable=False),
    )
    op.create_table(
        "sec_events",
        sa.Column("id", sa.String(length=32), primary_key=True),
        sa.Column("at", sa.Float(), nullable=False),
        sa.Column("kind", sa.String(length=64), nullable=False),
        sa.Column("severity", sa.String(length=16), nullable=False),
        sa.Column("fingerprint", sa.String(length=64), nullable=False),
        sa.Column("actor", sa.String(length=120), nullable=False),
        sa.Column("request_id", sa.String(length=64), nullable=False),
        sa.Column("detail", sa.Text(), nullable=False),
    )
    op.create_index("ix_sec_events_at", "sec_events", ["at"], unique=False)
    op.create_index("ix_sec_events_kind", "sec_events", ["kind"], unique=False)
    op.create_index("ix_sec_events_fingerprint", "sec_events", ["fingerprint"], unique=False)
    op.create_table(
        "sec_evidence",
        sa.Column("id", sa.String(length=32), primary_key=True),
        sa.Column("incident_id", sa.String(length=32), nullable=False),
        sa.Column("at", sa.Float(), nullable=False),
        sa.Column("event_id", sa.String(length=32), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=False),
    )
    op.create_index("ix_sec_evidence_incident_id", "sec_evidence", ["incident_id"], unique=False)
    op.create_table(
        "sec_idempotency",
        sa.Column("id", sa.String(length=64), primary_key=True),
        sa.Column("principal", sa.String(length=120), nullable=False),
        sa.Column("method", sa.String(length=8), nullable=False),
        sa.Column("path", sa.String(length=400), nullable=False),
        sa.Column("body_hash", sa.String(length=64), nullable=False),
        sa.Column("status_code", sa.Integer(), nullable=False),
        sa.Column("response", sa.Text(), nullable=False),
        sa.Column("created_at", sa.Float(), nullable=False),
    )
    op.create_index(
        "ix_sec_idempotency_created_at", "sec_idempotency", ["created_at"], unique=False
    )
    op.create_table(
        "sec_incidents",
        sa.Column("id", sa.String(length=32), primary_key=True),
        sa.Column("fingerprint", sa.String(length=64), nullable=False),
        sa.Column("kind", sa.String(length=64), nullable=False),
        sa.Column("severity", sa.String(length=16), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("title", sa.String(length=300), nullable=False),
        sa.Column("first_at", sa.Float(), nullable=False),
        sa.Column("last_at", sa.Float(), nullable=False),
        sa.Column("count", sa.Integer(), nullable=False),
        sa.Column("acked_by", sa.String(length=120), nullable=False),
        sa.Column("acked_at", sa.Float(), nullable=True),
        sa.Column("escalated_at", sa.Float(), nullable=True),
        sa.Column("resolved_by", sa.String(length=120), nullable=False),
        sa.Column("resolved_at", sa.Float(), nullable=True),
        sa.Column("resolution", sa.Text(), nullable=False),
    )
    op.create_index("ix_sec_incidents_fingerprint", "sec_incidents", ["fingerprint"], unique=False)
    op.create_index("ix_sec_incidents_status", "sec_incidents", ["status"], unique=False)
    op.create_table(
        "sec_mt5_keys",
        sa.Column("id", sa.String(length=32), primary_key=True),
        sa.Column("terminal_id", sa.String(length=64), nullable=False),
        sa.Column("secret_enc", sa.Text(), nullable=False),
        sa.Column("created_by", sa.String(length=120), nullable=False),
        sa.Column("created_at", sa.Float(), nullable=False),
        sa.Column("expires_at", sa.Float(), nullable=False),
        sa.Column("revoked_at", sa.Float(), nullable=True),
        sa.Column("revoked_reason", sa.String(length=200), nullable=False),
        sa.Column("last_used_at", sa.Float(), nullable=True),
    )
    op.create_index("ix_sec_mt5_keys_terminal_id", "sec_mt5_keys", ["terminal_id"], unique=False)
    op.create_table(
        "sec_nonces",
        sa.Column("id", sa.String(length=64), primary_key=True),
        sa.Column("kid", sa.String(length=32), nullable=False),
        sa.Column("at", sa.Float(), nullable=False),
    )
    op.create_index("ix_sec_nonces_at", "sec_nonces", ["at"], unique=False)
    op.create_table(
        "sec_recovery_codes",
        sa.Column("id", sa.String(length=32), primary_key=True),
        sa.Column("user_id", sa.String(length=32), nullable=False),
        sa.Column("code_hash", sa.String(length=64), nullable=False),
        sa.Column("created_at", sa.Float(), nullable=False),
        sa.Column("used_at", sa.Float(), nullable=True),
    )
    op.create_index(
        "ix_sec_recovery_codes_user_id", "sec_recovery_codes", ["user_id"], unique=False
    )
    op.create_table(
        "sec_recovery_runs",
        sa.Column("id", sa.String(length=32), primary_key=True),
        sa.Column("action", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("attempt", sa.Integer(), nullable=False),
        sa.Column("actor", sa.String(length=120), nullable=False),
        sa.Column("started_at", sa.Float(), nullable=False),
        sa.Column("finished_at", sa.Float(), nullable=True),
        sa.Column("detail", sa.Text(), nullable=False),
    )
    op.create_index("ix_sec_recovery_runs_action", "sec_recovery_runs", ["action"], unique=False)
    op.create_index(
        "ix_sec_recovery_runs_started_at", "sec_recovery_runs", ["started_at"], unique=False
    )
    op.create_table(
        "sec_service_tokens",
        sa.Column("id", sa.String(length=32), primary_key=True),
        sa.Column("name", sa.String(length=80), nullable=False),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("permissions", sa.Text(), nullable=False),
        sa.Column("created_by", sa.String(length=80), nullable=False),
        sa.Column("created_at", sa.Float(), nullable=False),
        sa.Column("expires_at", sa.Float(), nullable=False),
        sa.Column("revoked_at", sa.Float(), nullable=True),
        sa.Column("last_used_at", sa.Float(), nullable=True),
        sa.UniqueConstraint("token_hash"),
    )
    op.create_index(
        "ix_sec_service_tokens_token_hash", "sec_service_tokens", ["token_hash"], unique=True
    )
    op.create_table(
        "sec_sessions",
        sa.Column("id", sa.String(length=32), primary_key=True),
        sa.Column("user_id", sa.String(length=32), nullable=False),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("device", sa.String(length=120), nullable=False),
        sa.Column("client", sa.String(length=64), nullable=False),
        sa.Column("mfa", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.Float(), nullable=False),
        sa.Column("last_seen_at", sa.Float(), nullable=False),
        sa.Column("expires_at", sa.Float(), nullable=False),
        sa.Column("revoked_at", sa.Float(), nullable=True),
        sa.Column("revoked_reason", sa.String(length=200), nullable=False),
        sa.UniqueConstraint("token_hash"),
    )
    op.create_index("ix_sec_sessions_user_id", "sec_sessions", ["user_id"], unique=False)
    op.create_index("ix_sec_sessions_token_hash", "sec_sessions", ["token_hash"], unique=True)
    op.create_table(
        "sec_users",
        sa.Column("id", sa.String(length=32), primary_key=True),
        sa.Column("username", sa.String(length=64), nullable=False),
        sa.Column("display_name", sa.String(length=120), nullable=False),
        sa.Column("role", sa.String(length=24), nullable=False),
        sa.Column("password_hash", sa.Text(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("failed_logins", sa.Integer(), nullable=False),
        sa.Column("locked_until", sa.Float(), nullable=True),
        sa.Column("mfa_secret_enc", sa.Text(), nullable=True),
        sa.Column("mfa_enabled", sa.Boolean(), nullable=False),
        sa.Column("mfa_last_step", sa.Integer(), nullable=False),
        sa.Column("created_by", sa.String(length=80), nullable=False),
        sa.Column("created_at", sa.Float(), nullable=False),
        sa.Column("updated_at", sa.Float(), nullable=False),
        sa.UniqueConstraint("username"),
    )
    op.create_index("ix_sec_users_username", "sec_users", ["username"], unique=True)
    if op.get_bind().dialect.name == "postgresql":
        op.execute(
            """
            CREATE OR REPLACE FUNCTION thanos_refuse_change() RETURNS trigger AS $$
            BEGIN
                RAISE EXCEPTION '% is append-only', TG_TABLE_NAME;
            END;
            $$ LANGUAGE plpgsql
            """
        )
        for name in APPEND_ONLY:
            op.execute(
                f"CREATE TRIGGER {name}_append_only BEFORE UPDATE OR DELETE ON {name} "
                "FOR EACH ROW EXECUTE FUNCTION thanos_refuse_change()"
            )


def downgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        for name in APPEND_ONLY:
            op.execute(f"DROP TRIGGER IF EXISTS {name}_append_only ON {name}")
        op.execute("DROP FUNCTION IF EXISTS thanos_refuse_change()")
    for name in TABLES:
        op.drop_table(name)

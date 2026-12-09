"""Trading: strategy packages, eligibility, holdout reservations, risk
profiles, paper accounts, trade lifecycle events, kill switches, symbol
specifications, the MT5 bridge and the hash-chained trading journal

Revision ID: 0008_trading
Revises: 0007_amqi
Create Date: 2026-12-09

Generated from research/trading/store.py (TradingBase metadata). Every
table except trading_paper_accounts and trading_mt5_terminals is
append-only (the ORM refuses updates and deletes). Experiments stay in the
Phase 08 research_experiments registry and failures in Phase 08 negative
knowledge. Nothing here stores a broker credential.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0008_trading"
down_revision: str | None = "0007_amqi"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLES = (
    "trading_trade_events",
    "trading_symbol_specs",
    "trading_risk_profiles",
    "trading_paper_accounts",
    "trading_packages",
    "trading_mt5_terminals",
    "trading_mt5_messages",
    "trading_kill_switch",
    "trading_journal",
    "trading_holdout_reservations",
    "trading_holdout_access",
    "trading_eligibility",
)


def upgrade() -> None:
    op.create_table(
        "trading_eligibility",
        sa.Column("id", sa.String(length=32), primary_key=True),
        sa.Column("version", sa.String(length=64), nullable=False),
        sa.Column("state", sa.String(length=48), nullable=False),
        sa.Column("evidence", sa.String(length=None), nullable=False),
        sa.Column("experiment_id", sa.String(length=32), nullable=True),
        sa.Column("actor", sa.String(length=80), nullable=False),
        sa.Column("created_at", sa.Float(), nullable=False),
    )
    op.create_index(
        "ix_trading_eligibility_created_at", "trading_eligibility", ["created_at"], unique=False
    )
    op.create_index(
        "ix_trading_eligibility_version", "trading_eligibility", ["version"], unique=False
    )
    op.create_table(
        "trading_holdout_access",
        sa.Column("id", sa.String(length=32), primary_key=True),
        sa.Column("reservation_id", sa.String(length=32), nullable=False),
        sa.Column("version", sa.String(length=64), nullable=False),
        sa.Column("strategy_id", sa.String(length=40), nullable=False),
        sa.Column("purpose", sa.String(length=80), nullable=False),
        sa.Column("outcome", sa.String(length=24), nullable=False),
        sa.Column("detail", sa.String(length=None), nullable=False),
        sa.Column("created_at", sa.Float(), nullable=False),
    )
    op.create_index(
        "ix_trading_holdout_access_reservation_id",
        "trading_holdout_access",
        ["reservation_id"],
        unique=False,
    )
    op.create_index(
        "ix_trading_holdout_access_strategy_id",
        "trading_holdout_access",
        ["strategy_id"],
        unique=False,
    )
    op.create_table(
        "trading_holdout_reservations",
        sa.Column("id", sa.String(length=32), primary_key=True),
        sa.Column("dataset", sa.String(length=160), nullable=False),
        sa.Column("dataset_hash", sa.String(length=64), nullable=False),
        sa.Column("start_index", sa.Integer(), nullable=False),
        sa.Column("end_index", sa.Integer(), nullable=False),
        sa.Column("start_time", sa.Integer(), nullable=False),
        sa.Column("end_time", sa.Integer(), nullable=False),
        sa.Column("budget", sa.Integer(), nullable=False),
        sa.Column("actor", sa.String(length=80), nullable=False),
        sa.Column("created_at", sa.Float(), nullable=False),
    )
    op.create_index(
        "ix_trading_holdout_reservations_dataset",
        "trading_holdout_reservations",
        ["dataset"],
        unique=False,
    )
    op.create_table(
        "trading_journal",
        sa.Column("seq", sa.Integer(), primary_key=True),
        sa.Column("kind", sa.String(length=48), nullable=False),
        sa.Column("subject", sa.String(length=80), nullable=False),
        sa.Column("payload", sa.String(length=None), nullable=False),
        sa.Column("actor", sa.String(length=80), nullable=False),
        sa.Column("prev_hash", sa.String(length=64), nullable=False),
        sa.Column("entry_hash", sa.String(length=64), nullable=False),
        sa.Column("created_at", sa.Float(), nullable=False),
    )
    op.create_index("ix_trading_journal_kind", "trading_journal", ["kind"], unique=False)
    op.create_index("ix_trading_journal_subject", "trading_journal", ["subject"], unique=False)
    op.create_table(
        "trading_kill_switch",
        sa.Column("id", sa.String(length=32), primary_key=True),
        sa.Column("scope", sa.String(length=16), nullable=False),
        sa.Column("target", sa.String(length=64), nullable=False),
        sa.Column("engaged", sa.Boolean(), nullable=False),
        sa.Column("reason", sa.String(length=None), nullable=False),
        sa.Column("actor", sa.String(length=80), nullable=False),
        sa.Column("created_at", sa.Float(), nullable=False),
    )
    op.create_index(
        "ix_trading_kill_switch_created_at", "trading_kill_switch", ["created_at"], unique=False
    )
    op.create_table(
        "trading_mt5_messages",
        sa.Column("id", sa.String(length=32), primary_key=True),
        sa.Column("terminal_id", sa.String(length=64), nullable=False),
        sa.Column("session_id", sa.String(length=64), nullable=False),
        sa.Column("message_id", sa.String(length=64), nullable=False, unique=True),
        sa.Column("seq", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(length=32), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("reason", sa.String(length=None), nullable=False),
        sa.Column("source_time", sa.Float(), nullable=True),
        sa.Column("payload_hash", sa.String(length=64), nullable=False),
        sa.Column("received_at", sa.Float(), nullable=False),
    )
    op.create_index(
        "ix_trading_mt5_messages_received_at", "trading_mt5_messages", ["received_at"], unique=False
    )
    op.create_index(
        "ix_trading_mt5_messages_terminal_id", "trading_mt5_messages", ["terminal_id"], unique=False
    )
    op.create_table(
        "trading_mt5_terminals",
        sa.Column("terminal_id", sa.String(length=64), primary_key=True),
        sa.Column("paired", sa.Boolean(), nullable=False),
        sa.Column("paired_by", sa.String(length=80), nullable=True),
        sa.Column("session_id", sa.String(length=64), nullable=True),
        sa.Column("last_seq", sa.Integer(), nullable=False),
        sa.Column("last_message_at", sa.Float(), nullable=True),
        sa.Column("clock_offset_ms", sa.Float(), nullable=True),
        sa.Column("protocol", sa.String(length=16), nullable=False),
        sa.Column("state", sa.String(length=None), nullable=False),
        sa.Column("row_version", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.Float(), nullable=False),
    )
    op.create_table(
        "trading_packages",
        sa.Column("version", sa.String(length=64), primary_key=True),
        sa.Column("strategy_id", sa.String(length=40), nullable=False),
        sa.Column("research_version_id", sa.String(length=64), nullable=False),
        sa.Column("parent_version", sa.String(length=64), nullable=True),
        sa.Column("name", sa.String(length=80), nullable=False),
        sa.Column("body", sa.String(length=None), nullable=False),
        sa.Column("created_by", sa.String(length=80), nullable=False),
        sa.Column("created_at", sa.Float(), nullable=False),
    )
    op.create_index(
        "ix_trading_packages_created_at", "trading_packages", ["created_at"], unique=False
    )
    op.create_index(
        "ix_trading_packages_strategy_id", "trading_packages", ["strategy_id"], unique=False
    )
    op.create_table(
        "trading_paper_accounts",
        sa.Column("account_id", sa.String(length=32), primary_key=True),
        sa.Column("name", sa.String(length=80), nullable=False),
        sa.Column("package_version", sa.String(length=64), nullable=False),
        sa.Column("risk_profile", sa.String(length=48), nullable=False),
        sa.Column("feed", sa.String(length=None), nullable=False),
        sa.Column("symbol_spec", sa.String(length=None), nullable=False),
        sa.Column("seed", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("state", sa.String(length=None), nullable=False),
        sa.Column("pause_requested", sa.Boolean(), nullable=False),
        sa.Column("stop_requested", sa.Boolean(), nullable=False),
        sa.Column("workflow_run_id", sa.String(length=40), nullable=True),
        sa.Column("row_version", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.Float(), nullable=False),
        sa.Column("updated_at", sa.Float(), nullable=False),
    )
    op.create_index(
        "ix_trading_paper_accounts_package_version",
        "trading_paper_accounts",
        ["package_version"],
        unique=False,
    )
    op.create_index(
        "ix_trading_paper_accounts_status", "trading_paper_accounts", ["status"], unique=False
    )
    op.create_table(
        "trading_risk_profiles",
        sa.Column("id", sa.String(length=48), primary_key=True),
        sa.Column("profile_id", sa.String(length=40), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("body", sa.String(length=None), nullable=False),
        sa.Column("body_hash", sa.String(length=64), nullable=False),
        sa.Column("reason", sa.String(length=None), nullable=False),
        sa.Column("actor", sa.String(length=80), nullable=False),
        sa.Column("created_at", sa.Float(), nullable=False),
        sa.UniqueConstraint(
            "profile_id", "version", name="uq_trading_risk_profiles_profile_id_version"
        ),
    )
    op.create_index(
        "ix_trading_risk_profiles_profile_id", "trading_risk_profiles", ["profile_id"], unique=False
    )
    op.create_table(
        "trading_symbol_specs",
        sa.Column("id", sa.String(length=32), primary_key=True),
        sa.Column("symbol", sa.String(length=32), nullable=False),
        sa.Column("body", sa.String(length=None), nullable=False),
        sa.Column("body_hash", sa.String(length=64), nullable=False),
        sa.Column("reason", sa.String(length=None), nullable=False),
        sa.Column("actor", sa.String(length=80), nullable=False),
        sa.Column("created_at", sa.Float(), nullable=False),
    )
    op.create_index(
        "ix_trading_symbol_specs_created_at", "trading_symbol_specs", ["created_at"], unique=False
    )
    op.create_index(
        "ix_trading_symbol_specs_symbol", "trading_symbol_specs", ["symbol"], unique=False
    )
    op.create_table(
        "trading_trade_events",
        sa.Column("id", sa.String(length=32), primary_key=True),
        sa.Column("account_id", sa.String(length=32), nullable=False),
        sa.Column("trade_id", sa.String(length=64), nullable=False),
        sa.Column("seq", sa.Integer(), nullable=False),
        sa.Column("state", sa.String(length=32), nullable=False),
        sa.Column("payload", sa.String(length=None), nullable=False),
        sa.Column("created_at", sa.Float(), nullable=False),
        sa.UniqueConstraint("trade_id", "seq", name="uq_trading_trade_events_trade_id_seq"),
    )
    op.create_index(
        "ix_trading_trade_events_account_id", "trading_trade_events", ["account_id"], unique=False
    )
    op.create_index(
        "ix_trading_trade_events_trade_id", "trading_trade_events", ["trade_id"], unique=False
    )


def downgrade() -> None:
    for name in TABLES:
        op.drop_table(name)

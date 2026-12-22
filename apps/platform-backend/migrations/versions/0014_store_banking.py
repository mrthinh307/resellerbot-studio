"""Create store bank settings, wallet topups, and bank events tables."""

import sqlalchemy as sa
from alembic import op

revision = "0014_store_banking"
down_revision = "0013_store_orders"
branch_labels = None
depends_on = None

_PK_BIGINT = sa.BigInteger().with_variant(sa.Integer(), "sqlite")


def upgrade() -> None:
    op.create_table(
        "bot_bank_settings",
        sa.Column("bot_id", sa.Integer(), nullable=False),
        sa.Column("provider", sa.String(length=16), nullable=False, server_default="sepay"),
        sa.Column("environment", sa.String(length=16), nullable=False, server_default="test"),
        sa.Column("bank_code", sa.String(length=32), nullable=False, server_default=""),
        sa.Column("account_number", sa.String(length=64), nullable=False, server_default=""),
        sa.Column("account_name", sa.String(length=120), nullable=False, server_default=""),
        sa.Column("normalized_account", sa.String(length=96), nullable=True),
        sa.Column("webhook_secret_encrypted", sa.Text(), nullable=True),
        sa.Column("is_enabled", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.current_timestamp(),
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.current_timestamp(),
        ),
        sa.CheckConstraint(
            "environment IN ('test','live')",
            name="ck_bot_bank_settings_environment",
        ),
        sa.ForeignKeyConstraint(
            ["bot_id"],
            ["bots.id"],
            name="fk_bot_bank_settings_bot_id",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("bot_id", name="pk_bot_bank_settings"),
        sa.UniqueConstraint(
            "environment",
            "normalized_account",
            name="uq_bot_bank_settings_env_account",
        ),
    )

    op.create_table(
        "wallet_topups",
        sa.Column("id", _PK_BIGINT, primary_key=True, autoincrement=True),
        sa.Column("bot_id", sa.Integer(), nullable=False),
        sa.Column("telegram_user_id", sa.BigInteger(), nullable=False),
        sa.Column("request_key", sa.String(length=128), nullable=False),
        sa.Column("full_code", sa.String(length=32), nullable=False),
        sa.Column("expected_vnd", sa.BigInteger(), nullable=False),
        sa.Column("environment", sa.String(length=16), nullable=False),
        sa.Column("bank_code", sa.String(length=32), nullable=False),
        sa.Column("account_number", sa.String(length=64), nullable=False),
        sa.Column("account_name", sa.String(length=120), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("paid_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.current_timestamp(),
        ),
        sa.CheckConstraint("expected_vnd > 0", name="ck_wallet_topups_expected_positive"),
        sa.CheckConstraint(
            "environment IN ('test','live')",
            name="ck_wallet_topups_environment",
        ),
        sa.CheckConstraint(
            "status IN ('pending','paid','expired','cancelled')",
            name="ck_wallet_topups_status",
        ),
        sa.ForeignKeyConstraint(
            ["bot_id", "telegram_user_id"],
            ["bot_wallets.bot_id", "bot_wallets.telegram_user_id"],
            name="fk_wallet_topups_wallet",
            ondelete="RESTRICT",
        ),
        sa.UniqueConstraint("bot_id", "request_key", name="uq_wallet_topups_bot_request_key"),
        sa.UniqueConstraint("bot_id", "full_code", name="uq_wallet_topups_bot_full_code"),
        sa.UniqueConstraint("bot_id", "id", name="uq_wallet_topups_bot_id"),
    )

    op.create_table(
        "bank_events",
        sa.Column("id", _PK_BIGINT, primary_key=True, autoincrement=True),
        sa.Column("bot_id", sa.Integer(), nullable=False),
        sa.Column("provider", sa.String(length=16), nullable=False),
        sa.Column("environment", sa.String(length=16), nullable=False),
        sa.Column("provider_transaction_id", sa.String(length=128), nullable=False),
        sa.Column("payload_hash", sa.String(length=64), nullable=False),
        sa.Column("amount_vnd", sa.BigInteger(), nullable=False),
        sa.Column("account_number", sa.String(length=64), nullable=False, server_default=""),
        sa.Column("bank_code", sa.String(length=32), nullable=False, server_default=""),
        sa.Column("detected_code", sa.String(length=64), nullable=True),
        sa.Column("transferred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("reason_code", sa.String(length=64), nullable=False, server_default=""),
        sa.Column("matched_topup_id", _PK_BIGINT, nullable=True),
        sa.Column("matched_user_id", sa.BigInteger(), nullable=True),
        sa.Column("wallet_transaction_id", _PK_BIGINT, nullable=True),
        sa.Column("resolved_by_user_id", sa.Integer(), nullable=True),
        sa.Column("resolution_reason", sa.String(length=255), nullable=False, server_default=""),
        sa.Column("raw_summary_encrypted", sa.Text(), nullable=True),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.current_timestamp(),
        ),
        sa.CheckConstraint("amount_vnd > 0", name="ck_bank_events_amount_positive"),
        sa.CheckConstraint(
            "status IN ('credited','needs_review','rejected','anomaly')",
            name="ck_bank_events_status",
        ),
        sa.ForeignKeyConstraint(
            ["bot_id"],
            ["bots.id"],
            name="fk_bank_events_bot_id",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["bot_id", "matched_topup_id"],
            ["wallet_topups.bot_id", "wallet_topups.id"],
            name="fk_bank_events_bot_topup",
            ondelete="RESTRICT",
        ),
        sa.UniqueConstraint(
            "bot_id",
            "provider",
            "environment",
            "provider_transaction_id",
            name="uq_bank_events_bot_provider_tx",
        ),
        sa.UniqueConstraint("bot_id", "id", name="uq_bank_events_bot_id"),
    )
    op.create_index(
        "ix_bank_events_bot_status_created",
        "bank_events",
        ["bot_id", "status", "created_at", "id"],
    )
    op.create_index(
        "uq_bank_events_credited_topup",
        "bank_events",
        ["bot_id", "matched_topup_id"],
        unique=True,
        postgresql_where=sa.text("status = 'credited' AND matched_topup_id IS NOT NULL"),
        sqlite_where=sa.text("status = 'credited' AND matched_topup_id IS NOT NULL"),
    )


def downgrade() -> None:
    op.drop_index("uq_bank_events_credited_topup", table_name="bank_events")
    op.drop_index("ix_bank_events_bot_status_created", table_name="bank_events")
    op.drop_table("bank_events")
    op.drop_table("wallet_topups")
    op.drop_table("bot_bank_settings")

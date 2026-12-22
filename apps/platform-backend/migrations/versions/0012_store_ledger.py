"""Create store wallet ledger and audit tables with append-only triggers."""

import sqlalchemy as sa
from alembic import op

revision = "0012_store_ledger"
down_revision = "0011_category_grid_settings"
branch_labels = None
depends_on = None

_PK_BIGINT = sa.BigInteger().with_variant(sa.Integer(), "sqlite")


def _create_immutable_triggers(table: str) -> None:
    dialect = op.get_bind().dialect.name
    if dialect == "postgresql":
        op.execute(
            f"""
            CREATE TRIGGER trg_{table}_no_update
            BEFORE UPDATE ON {table}
            FOR EACH ROW
            EXECUTE FUNCTION prevent_store_ledger_mutation()
            """
        )
        op.execute(
            f"""
            CREATE TRIGGER trg_{table}_no_delete
            BEFORE DELETE ON {table}
            FOR EACH ROW
            EXECUTE FUNCTION prevent_store_ledger_mutation()
            """
        )
    elif dialect == "sqlite":
        op.execute(
            f"""
            CREATE TRIGGER trg_{table}_no_update
            BEFORE UPDATE ON {table}
            BEGIN
                SELECT RAISE(ABORT, '{table} is append-only');
            END
            """
        )
        op.execute(
            f"""
            CREATE TRIGGER trg_{table}_no_delete
            BEFORE DELETE ON {table}
            BEGIN
                SELECT RAISE(ABORT, '{table} is append-only');
            END
            """
        )


def _drop_immutable_triggers(table: str) -> None:
    dialect = op.get_bind().dialect.name
    if dialect == "postgresql":
        op.execute(f"DROP TRIGGER IF EXISTS trg_{table}_no_update ON {table}")
        op.execute(f"DROP TRIGGER IF EXISTS trg_{table}_no_delete ON {table}")
    elif dialect == "sqlite":
        op.execute(f"DROP TRIGGER IF EXISTS trg_{table}_no_update")
        op.execute(f"DROP TRIGGER IF EXISTS trg_{table}_no_delete")


def upgrade() -> None:
    op.create_table(
        "bot_wallets",
        sa.Column("bot_id", sa.Integer(), nullable=False),
        sa.Column("telegram_user_id", sa.BigInteger(), nullable=False),
        sa.Column("balance_vnd", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("deposit_code", sa.String(length=16), nullable=False),
        sa.Column("last_entry_seq", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.current_timestamp(),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.current_timestamp(),
        ),
        sa.CheckConstraint("balance_vnd >= 0", name="ck_bot_wallets_balance_nonnegative"),
        sa.CheckConstraint("last_entry_seq >= 0", name="ck_bot_wallets_last_seq_nonnegative"),
        sa.ForeignKeyConstraint(
            ["bot_id"],
            ["bots.id"],
            name="fk_bot_wallets_bot_id",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("bot_id", "telegram_user_id", name="pk_bot_wallets"),
        sa.UniqueConstraint("bot_id", "deposit_code", name="uq_bot_wallets_bot_deposit_code"),
    )

    op.create_table(
        "wallet_transactions",
        sa.Column("id", _PK_BIGINT, primary_key=True, autoincrement=True),
        sa.Column("bot_id", sa.Integer(), nullable=False),
        sa.Column("telegram_user_id", sa.BigInteger(), nullable=False),
        sa.Column("seq", sa.BigInteger(), nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("delta_vnd", sa.BigInteger(), nullable=False),
        sa.Column("balance_after_vnd", sa.BigInteger(), nullable=False),
        sa.Column("idempotency_key", sa.String(length=128), nullable=False),
        sa.Column("request_fingerprint", sa.String(length=64), nullable=False),
        sa.Column("ref_type", sa.String(length=32), nullable=False),
        sa.Column("ref_id", sa.String(length=128), nullable=False),
        sa.Column("actor_kind", sa.String(length=16), nullable=False),
        sa.Column("actor_id", sa.String(length=64), nullable=True),
        sa.Column("reason", sa.String(length=255), nullable=False, server_default=""),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.current_timestamp(),
        ),
        sa.CheckConstraint("seq > 0", name="ck_wallet_transactions_seq_positive"),
        sa.CheckConstraint(
            "kind IN ('deposit','purchase','refund','adjustment')",
            name="ck_wallet_transactions_kind",
        ),
        sa.CheckConstraint("delta_vnd <> 0", name="ck_wallet_transactions_delta_nonzero"),
        sa.CheckConstraint(
            "balance_after_vnd >= 0",
            name="ck_wallet_transactions_balance_after_nonnegative",
        ),
        sa.CheckConstraint(
            "(kind IN ('deposit','refund') AND delta_vnd > 0) "
            "OR (kind = 'purchase' AND delta_vnd < 0) "
            "OR (kind = 'adjustment')",
            name="ck_wallet_transactions_delta_sign",
        ),
        sa.ForeignKeyConstraint(
            ["bot_id", "telegram_user_id"],
            ["bot_wallets.bot_id", "bot_wallets.telegram_user_id"],
            name="fk_wallet_transactions_wallet",
            ondelete="RESTRICT",
        ),
        sa.UniqueConstraint("bot_id", "idempotency_key", name="uq_wallet_transactions_bot_idem"),
        sa.UniqueConstraint(
            "bot_id",
            "telegram_user_id",
            "seq",
            name="uq_wallet_transactions_bot_user_seq",
        ),
        sa.UniqueConstraint(
            "bot_id",
            "kind",
            "ref_type",
            "ref_id",
            name="uq_wallet_transactions_bot_kind_ref",
        ),
    )

    op.create_table(
        "store_audit_events",
        sa.Column("id", _PK_BIGINT, primary_key=True, autoincrement=True),
        sa.Column("bot_id", sa.Integer(), nullable=False),
        sa.Column("actor_kind", sa.String(length=16), nullable=False),
        sa.Column("actor_id", sa.String(length=64), nullable=True),
        sa.Column("action", sa.String(length=48), nullable=False),
        sa.Column("entity_type", sa.String(length=32), nullable=False),
        sa.Column("entity_id", sa.String(length=128), nullable=False),
        sa.Column("reason_code", sa.String(length=64), nullable=False, server_default=""),
        sa.Column("delta_vnd", sa.BigInteger(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.current_timestamp(),
        ),
        sa.ForeignKeyConstraint(
            ["bot_id"],
            ["bots.id"],
            name="fk_store_audit_events_bot_id",
            ondelete="RESTRICT",
        ),
    )
    op.create_index(
        "ix_store_audit_events_bot_created",
        "store_audit_events",
        ["bot_id", "created_at", "id"],
    )

    if op.get_bind().dialect.name == "postgresql":
        op.execute(
            """
            CREATE OR REPLACE FUNCTION prevent_store_ledger_mutation()
            RETURNS trigger AS $$
            BEGIN
                RAISE EXCEPTION '% is append-only', TG_TABLE_NAME;
            END;
            $$ LANGUAGE plpgsql
            """
        )

    _create_immutable_triggers("wallet_transactions")
    _create_immutable_triggers("store_audit_events")


def downgrade() -> None:
    _drop_immutable_triggers("store_audit_events")
    _drop_immutable_triggers("wallet_transactions")
    if op.get_bind().dialect.name == "postgresql":
        op.execute("DROP FUNCTION IF EXISTS prevent_store_ledger_mutation()")

    op.drop_index("ix_store_audit_events_bot_created", table_name="store_audit_events")
    op.drop_table("store_audit_events")
    op.drop_table("wallet_transactions")
    op.drop_table("bot_wallets")

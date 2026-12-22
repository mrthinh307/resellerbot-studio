"""Create store checkout, orders, inventory, supplier purchases, and job tables."""

import sqlalchemy as sa
from alembic import op

revision = "0013_store_orders"
down_revision = "0012_store_ledger"
branch_labels = None
depends_on = None

_PK_BIGINT = sa.BigInteger().with_variant(sa.Integer(), "sqlite")


def upgrade() -> None:
    with op.batch_alter_table("supplier_sources") as batch_op:
        batch_op.create_unique_constraint("uq_supplier_sources_bot_id", ["bot_id", "id"])

    with op.batch_alter_table("catalog_products") as batch_op:
        batch_op.add_column(
            sa.Column(
                "fulfillment_mode",
                sa.String(length=16),
                nullable=False,
                server_default="unconfigured",
            )
        )
        batch_op.add_column(sa.Column("unit_cost_vnd", sa.BigInteger(), nullable=True))
        batch_op.create_check_constraint(
            "ck_catalog_products_fulfillment_mode",
            "fulfillment_mode IN ('supplier','inventory','manual','unconfigured')",
        )
        batch_op.create_check_constraint(
            "ck_catalog_products_unit_cost_nonnegative",
            "unit_cost_vnd IS NULL OR unit_cost_vnd >= 0",
        )
        batch_op.create_unique_constraint("uq_catalog_products_bot_id", ["bot_id", "id"])

    op.execute(
        """
        UPDATE catalog_products
        SET fulfillment_mode = 'supplier'
        WHERE source_id IS NOT NULL
          AND EXISTS (
              SELECT 1
              FROM supplier_sources
              WHERE supplier_sources.id = catalog_products.source_id
                AND supplier_sources.bot_id = catalog_products.bot_id
          )
        """
    )

    op.create_table(
        "checkout_sessions",
        sa.Column("id", _PK_BIGINT, primary_key=True, autoincrement=True),
        sa.Column("bot_id", sa.Integer(), nullable=False),
        sa.Column("confirmation_id", sa.String(length=64), nullable=False),
        sa.Column("telegram_user_id", sa.BigInteger(), nullable=False),
        sa.Column("chat_id", sa.BigInteger(), nullable=False),
        sa.Column("prompt_message_id", sa.BigInteger(), nullable=True),
        sa.Column("step", sa.String(length=32), nullable=False),
        sa.Column("product_id_snapshot", sa.BigInteger(), nullable=False),
        sa.Column("product_name_vi", sa.String(length=120), nullable=False),
        sa.Column("product_name_en", sa.String(length=120), nullable=False),
        sa.Column("quantity", sa.Integer(), nullable=False),
        sa.Column("variant_json", sa.JSON(), nullable=True),
        sa.Column("requirements_json", sa.JSON(), nullable=True),
        sa.Column("answers_encrypted", sa.Text(), nullable=True),
        sa.Column("unit_price_vnd", sa.BigInteger(), nullable=False),
        sa.Column("total_vnd", sa.BigInteger(), nullable=False),
        sa.Column("base_currency", sa.String(length=24), nullable=False),
        sa.Column("exchange_rate", sa.BigInteger(), nullable=False),
        sa.Column("display_currency", sa.String(length=8), nullable=False),
        sa.Column("display_amount", sa.String(length=32), nullable=False),
        sa.Column("quote_version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("language", sa.String(length=2), nullable=False),
        sa.Column(
            "payment_channel",
            sa.String(length=24),
            nullable=False,
            server_default="wallet_vnd",
        ),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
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
        sa.CheckConstraint(
            "quantity BETWEEN 1 AND 100",
            name="ck_checkout_sessions_quantity_range",
        ),
        sa.CheckConstraint(
            "unit_price_vnd > 0",
            name="ck_checkout_sessions_unit_price_positive",
        ),
        sa.CheckConstraint("total_vnd > 0", name="ck_checkout_sessions_total_positive"),
        sa.CheckConstraint(
            "exchange_rate > 0",
            name="ck_checkout_sessions_exchange_rate_positive",
        ),
        sa.CheckConstraint(
            "status IN ('draft','confirmed','cancelled','expired')",
            name="ck_checkout_sessions_status",
        ),
        sa.ForeignKeyConstraint(
            ["bot_id"],
            ["bots.id"],
            name="fk_checkout_sessions_bot_id",
            ondelete="RESTRICT",
        ),
        sa.UniqueConstraint(
            "bot_id",
            "confirmation_id",
            name="uq_checkout_sessions_bot_confirmation",
        ),
        sa.UniqueConstraint("bot_id", "id", name="uq_checkout_sessions_bot_id"),
    )
    op.create_index(
        "ix_checkout_sessions_bot_user_status",
        "checkout_sessions",
        ["bot_id", "telegram_user_id", "status"],
    )

    op.create_table(
        "orders",
        sa.Column("id", _PK_BIGINT, primary_key=True, autoincrement=True),
        sa.Column("bot_id", sa.Integer(), nullable=False),
        sa.Column("order_code", sa.String(length=32), nullable=False),
        sa.Column("confirmation_id", sa.String(length=64), nullable=False),
        sa.Column("telegram_user_id", sa.BigInteger(), nullable=False),
        sa.Column("product_id_snapshot", sa.BigInteger(), nullable=False),
        sa.Column("product_name_vi", sa.String(length=120), nullable=False),
        sa.Column("product_name_en", sa.String(length=120), nullable=False),
        sa.Column("fulfillment_mode", sa.String(length=16), nullable=False),
        sa.Column("source_origin", sa.String(length=16), nullable=False),
        sa.Column("source_provider", sa.String(length=32), nullable=True),
        sa.Column("source_id_snapshot", sa.BigInteger(), nullable=True),
        sa.Column("source_id", sa.Integer(), nullable=True),
        sa.Column("external_product_id", sa.String(length=120), nullable=True),
        sa.Column("quantity", sa.Integer(), nullable=False),
        sa.Column("unit_price_vnd", sa.BigInteger(), nullable=False),
        sa.Column("total_vnd", sa.BigInteger(), nullable=False),
        sa.Column("expected_cost_vnd", sa.BigInteger(), nullable=True),
        sa.Column("actual_cost_vnd", sa.BigInteger(), nullable=True),
        sa.Column("recovered_cost_vnd", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("profit_vnd", sa.BigInteger(), nullable=True),
        sa.Column("exchange_rate", sa.BigInteger(), nullable=False),
        sa.Column("base_currency", sa.String(length=24), nullable=False),
        sa.Column("display_currency", sa.String(length=8), nullable=False),
        sa.Column("display_amount", sa.String(length=32), nullable=False),
        sa.Column(
            "payment_channel",
            sa.String(length=24),
            nullable=False,
            server_default="wallet_vnd",
        ),
        sa.Column("locale", sa.String(length=2), nullable=False),
        sa.Column("requirements_snapshot", sa.JSON(), nullable=True),
        sa.Column("answers_encrypted", sa.Text(), nullable=True),
        sa.Column("delivery_encrypted", sa.Text(), nullable=True),
        sa.Column(
            "delivery_status",
            sa.String(length=24),
            nullable=False,
            server_default="pending",
        ),
        sa.Column("delivery_parts_sent", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("delivery_parts_total", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("was_completed", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column(
            "needs_reconciliation",
            sa.Boolean(),
            nullable=False,
            server_default=sa.false(),
        ),
        sa.Column("error_code", sa.String(length=64), nullable=True),
        sa.Column("evidence_code", sa.String(length=128), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("paid_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("failed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("refunded_at", sa.DateTime(timezone=True), nullable=True),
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
        sa.CheckConstraint(
            "fulfillment_mode IN ('supplier','inventory','manual')",
            name="ck_orders_fulfillment_mode",
        ),
        sa.CheckConstraint(
            "source_origin IN ('supplier','own')",
            name="ck_orders_source_origin",
        ),
        sa.CheckConstraint("quantity BETWEEN 1 AND 100", name="ck_orders_quantity_range"),
        sa.CheckConstraint("unit_price_vnd > 0", name="ck_orders_unit_price_positive"),
        sa.CheckConstraint("total_vnd > 0", name="ck_orders_total_positive"),
        sa.CheckConstraint(
            "expected_cost_vnd IS NULL OR expected_cost_vnd >= 0",
            name="ck_orders_expected_cost_nonnegative",
        ),
        sa.CheckConstraint(
            "actual_cost_vnd IS NULL OR actual_cost_vnd >= 0",
            name="ck_orders_actual_cost_nonnegative",
        ),
        sa.CheckConstraint(
            "recovered_cost_vnd >= 0",
            name="ck_orders_recovered_cost_nonnegative",
        ),
        sa.CheckConstraint("exchange_rate > 0", name="ck_orders_exchange_rate_positive"),
        sa.CheckConstraint(
            "delivery_status IN ('pending','sending','sent','failed','cancelled')",
            name="ck_orders_delivery_status",
        ),
        sa.CheckConstraint(
            "status IN ('pending','processing','completed','failed','refunded')",
            name="ck_orders_status",
        ),
        sa.ForeignKeyConstraint(
            ["bot_id"],
            ["bots.id"],
            name="fk_orders_bot_id",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["bot_id", "telegram_user_id"],
            ["bot_wallets.bot_id", "bot_wallets.telegram_user_id"],
            name="fk_orders_wallet",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["bot_id", "source_id"],
            ["supplier_sources.bot_id", "supplier_sources.id"],
            name="fk_orders_bot_source",
            ondelete="RESTRICT",
        ),
        sa.UniqueConstraint("bot_id", "order_code", name="uq_orders_bot_order_code"),
        sa.UniqueConstraint("bot_id", "confirmation_id", name="uq_orders_bot_confirmation"),
        sa.UniqueConstraint("bot_id", "id", name="uq_orders_bot_id"),
    )
    op.create_index(
        "ix_orders_bot_user_created",
        "orders",
        ["bot_id", "telegram_user_id", "created_at", "id"],
    )
    op.create_index(
        "ix_orders_bot_status_created",
        "orders",
        ["bot_id", "status", "created_at", "id"],
    )
    op.create_index(
        "ix_orders_bot_origin_completed",
        "orders",
        ["bot_id", "source_origin", "completed_at", "id"],
    )
    op.create_index("ix_orders_bot_refunded", "orders", ["bot_id", "refunded_at", "id"])

    op.create_table(
        "inventory_items",
        sa.Column("id", _PK_BIGINT, primary_key=True, autoincrement=True),
        sa.Column("bot_id", sa.Integer(), nullable=False),
        sa.Column("product_id", sa.Integer(), nullable=False),
        sa.Column("batch_key", sa.String(length=64), nullable=False),
        sa.Column("payload_encrypted", sa.Text(), nullable=False),
        sa.Column("payload_hmac", sa.String(length=64), nullable=False),
        sa.Column("unit_cost_vnd", sa.BigInteger(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("order_id", _PK_BIGINT, nullable=True),
        sa.Column("reserved_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("sold_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.current_timestamp(),
        ),
        sa.CheckConstraint(
            "unit_cost_vnd >= 0",
            name="ck_inventory_items_unit_cost_nonnegative",
        ),
        sa.CheckConstraint(
            "status IN ('available','reserved','sold')",
            name="ck_inventory_items_status",
        ),
        sa.CheckConstraint(
            "(status = 'available' AND order_id IS NULL) "
            "OR (status = 'reserved' AND order_id IS NOT NULL) "
            "OR (status = 'sold' AND order_id IS NOT NULL)",
            name="ck_inventory_items_status_order",
        ),
        sa.ForeignKeyConstraint(
            ["bot_id", "product_id"],
            ["catalog_products.bot_id", "catalog_products.id"],
            name="fk_inventory_items_bot_product",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["bot_id", "order_id"],
            ["orders.bot_id", "orders.id"],
            name="fk_inventory_items_bot_order",
            ondelete="RESTRICT",
        ),
        sa.UniqueConstraint(
            "bot_id",
            "product_id",
            "payload_hmac",
            name="uq_inventory_items_bot_product_hmac",
        ),
    )
    op.create_index(
        "ix_inventory_items_bot_product_status",
        "inventory_items",
        ["bot_id", "product_id", "status", "id"],
    )

    op.create_table(
        "supplier_purchases",
        sa.Column("id", _PK_BIGINT, primary_key=True, autoincrement=True),
        sa.Column("bot_id", sa.Integer(), nullable=False),
        sa.Column("order_id", _PK_BIGINT, nullable=False),
        sa.Column("source_id", sa.Integer(), nullable=False),
        sa.Column("provider_type", sa.String(length=32), nullable=False),
        sa.Column("external_idempotency_key", sa.String(length=128), nullable=False),
        sa.Column("source_config_version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("request_fingerprint", sa.String(length=64), nullable=False),
        sa.Column("external_order_code", sa.String(length=128), nullable=True),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("actual_cost_amount", sa.String(length=32), nullable=True),
        sa.Column("actual_cost_currency", sa.String(length=16), nullable=True),
        sa.Column("actual_cost_vnd", sa.BigInteger(), nullable=True),
        sa.Column("last_error_code", sa.String(length=64), nullable=True),
        sa.Column("next_reconcile_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("called_at", sa.DateTime(timezone=True), nullable=True),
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
            "status IN ('pending','calling','accepted','fulfilled','rejected','unknown')",
            name="ck_supplier_purchases_status",
        ),
        sa.ForeignKeyConstraint(
            ["bot_id", "order_id"],
            ["orders.bot_id", "orders.id"],
            name="fk_supplier_purchases_bot_order",
            ondelete="RESTRICT",
        ),
        sa.UniqueConstraint("bot_id", "order_id", name="uq_supplier_purchases_bot_order"),
        sa.UniqueConstraint(
            "bot_id",
            "external_idempotency_key",
            name="uq_supplier_purchases_bot_ext_idem",
        ),
    )

    op.create_table(
        "store_jobs",
        sa.Column("id", _PK_BIGINT, primary_key=True, autoincrement=True),
        sa.Column("bot_id", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(length=32), nullable=False),
        sa.Column("ref_id", sa.String(length=128), nullable=False),
        sa.Column("dedup_key", sa.String(length=128), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("max_attempts", sa.Integer(), nullable=False, server_default="5"),
        sa.Column(
            "available_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.current_timestamp(),
        ),
        sa.Column("leased_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("lease_version", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("last_error_code", sa.String(length=64), nullable=True),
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
        sa.CheckConstraint(
            "status IN ('pending','running','completed','failed','cancelled','needs_attention')",
            name="ck_store_jobs_status",
        ),
        sa.ForeignKeyConstraint(
            ["bot_id"],
            ["bots.id"],
            name="fk_store_jobs_bot_id",
            ondelete="RESTRICT",
        ),
        sa.UniqueConstraint("bot_id", "dedup_key", name="uq_store_jobs_bot_dedup"),
    )
    op.create_index(
        "ix_store_jobs_bot_status_available",
        "store_jobs",
        ["bot_id", "status", "available_at", "id"],
    )


def downgrade() -> None:
    op.drop_index("ix_store_jobs_bot_status_available", table_name="store_jobs")
    op.drop_table("store_jobs")

    op.drop_table("supplier_purchases")

    op.drop_index("ix_inventory_items_bot_product_status", table_name="inventory_items")
    op.drop_table("inventory_items")

    op.drop_index("ix_orders_bot_refunded", table_name="orders")
    op.drop_index("ix_orders_bot_origin_completed", table_name="orders")
    op.drop_index("ix_orders_bot_status_created", table_name="orders")
    op.drop_index("ix_orders_bot_user_created", table_name="orders")
    op.drop_table("orders")

    op.drop_index("ix_checkout_sessions_bot_user_status", table_name="checkout_sessions")
    op.drop_table("checkout_sessions")

    with op.batch_alter_table("catalog_products") as batch_op:
        batch_op.drop_constraint("uq_catalog_products_bot_id", type_="unique")
        batch_op.drop_constraint("ck_catalog_products_unit_cost_nonnegative", type_="check")
        batch_op.drop_constraint("ck_catalog_products_fulfillment_mode", type_="check")
        batch_op.drop_column("unit_cost_vnd")
        batch_op.drop_column("fulfillment_mode")

    with op.batch_alter_table("supplier_sources") as batch_op:
        batch_op.drop_constraint("uq_supplier_sources_bot_id", type_="unique")

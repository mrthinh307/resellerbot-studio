"""Add supplier sync fields to catalog_products."""

import sqlalchemy as sa
from alembic import op

revision = "0007_supplier_catalog_sync"
down_revision = "0006_supplier_sources"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("catalog_products") as batch_op:
        batch_op.add_column(sa.Column("source_id", sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column("external_product_id", sa.String(length=120), nullable=True))
        batch_op.add_column(sa.Column("external_product_type", sa.String(length=32), nullable=True))
        batch_op.add_column(sa.Column("purchase_requirements", sa.JSON(), nullable=True))
        batch_op.add_column(sa.Column("source_price_vnd", sa.BigInteger(), nullable=True))
        batch_op.add_column(sa.Column("stock_quantity", sa.Integer(), nullable=True))
        batch_op.add_column(
            sa.Column(
                "pricing_mode",
                sa.String(length=16),
                nullable=False,
                server_default="manual",
            )
        )
        batch_op.add_column(sa.Column("last_synced_at", sa.DateTime(timezone=True), nullable=True))
        batch_op.create_foreign_key(
            "fk_catalog_products_source_id",
            "supplier_sources",
            ["source_id"],
            ["id"],
            ondelete="SET NULL",
        )
        batch_op.create_check_constraint(
            "ck_catalog_products_pricing_mode",
            "pricing_mode IN ('manual', 'markup')",
        )
        batch_op.create_check_constraint(
            "ck_catalog_products_stock_nonnegative",
            "stock_quantity IS NULL OR stock_quantity >= 0",
        )
        batch_op.create_check_constraint(
            "ck_catalog_products_source_price_positive",
            "source_price_vnd IS NULL OR source_price_vnd > 0",
        )
        batch_op.create_unique_constraint(
            "uq_catalog_products_bot_source_external",
            ["bot_id", "source_id", "external_product_id"],
        )

    op.create_index("ix_catalog_products_source_id", "catalog_products", ["source_id"])


def downgrade() -> None:
    op.drop_index("ix_catalog_products_source_id", table_name="catalog_products")
    with op.batch_alter_table("catalog_products") as batch_op:
        batch_op.drop_constraint("uq_catalog_products_bot_source_external", type_="unique")
        batch_op.drop_constraint("ck_catalog_products_source_price_positive", type_="check")
        batch_op.drop_constraint("ck_catalog_products_stock_nonnegative", type_="check")
        batch_op.drop_constraint("ck_catalog_products_pricing_mode", type_="check")
        batch_op.drop_constraint("fk_catalog_products_source_id", type_="foreignkey")
        batch_op.drop_column("last_synced_at")
        batch_op.drop_column("pricing_mode")
        batch_op.drop_column("stock_quantity")
        batch_op.drop_column("source_price_vnd")
        batch_op.drop_column("purchase_requirements")
        batch_op.drop_column("external_product_type")
        batch_op.drop_column("external_product_id")
        batch_op.drop_column("source_id")

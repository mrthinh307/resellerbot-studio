"""Create product catalog tables."""

import sqlalchemy as sa
from alembic import op

revision = "0002_catalog"
down_revision = "0001_user_preferences"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "catalog_categories",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("name_vi", sa.String(120), nullable=False),
        sa.Column("name_en", sa.String(120), nullable=False),
        sa.Column("sort_order", sa.Integer(), server_default="0", nullable=False),
        sa.Column("is_visible", sa.Boolean(), server_default=sa.false(), nullable=False),
    )
    op.create_index(
        "ix_catalog_categories_listing", "catalog_categories", ["is_visible", "sort_order", "id"]
    )
    op.create_table(
        "catalog_products",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "category_id", sa.Integer(), sa.ForeignKey("catalog_categories.id"), nullable=False
        ),
        sa.Column("name_vi", sa.String(120), nullable=False),
        sa.Column("name_en", sa.String(120), nullable=False),
        sa.Column("description_vi", sa.Text(), server_default="", nullable=False),
        sa.Column("description_en", sa.Text(), server_default="", nullable=False),
        sa.Column("price_vnd", sa.BigInteger(), nullable=False),
        sa.Column("sort_order", sa.Integer(), server_default="0", nullable=False),
        sa.Column("is_visible", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.CheckConstraint("price_vnd > 0", name="ck_catalog_products_price_positive"),
    )
    op.create_index(
        "ix_catalog_products_listing",
        "catalog_products",
        ["category_id", "is_visible", "sort_order", "id"],
    )


def downgrade() -> None:
    op.drop_index("ix_catalog_products_listing", table_name="catalog_products")
    op.drop_table("catalog_products")
    op.drop_index("ix_catalog_categories_listing", table_name="catalog_categories")
    op.drop_table("catalog_categories")

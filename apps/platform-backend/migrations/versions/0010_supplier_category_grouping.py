"""Add category_rules to supplier_sources and category_locked to catalog_products."""

import sqlalchemy as sa
from alembic import op

revision = "0010_supplier_category_grouping"
down_revision = "0009_auto_sync_catalog"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("supplier_sources") as batch_op:
        batch_op.add_column(sa.Column("category_rules", sa.JSON(), nullable=True))

    with op.batch_alter_table("catalog_products") as batch_op:
        batch_op.add_column(
            sa.Column(
                "category_locked",
                sa.Boolean(),
                nullable=False,
                server_default=sa.false(),
            )
        )


def downgrade() -> None:
    with op.batch_alter_table("catalog_products") as batch_op:
        batch_op.drop_column("category_locked")

    with op.batch_alter_table("supplier_sources") as batch_op:
        batch_op.drop_column("category_rules")

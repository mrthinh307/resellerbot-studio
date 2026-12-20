"""Add per-bot category grid dimensions."""

import sqlalchemy as sa
from alembic import op

revision = "0011_category_grid_settings"
down_revision = "0010_supplier_category_grouping"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("bot_settings") as batch_op:
        batch_op.add_column(
            sa.Column("catalog_category_rows", sa.Integer(), nullable=False, server_default="4")
        )
        batch_op.add_column(
            sa.Column("catalog_category_columns", sa.Integer(), nullable=False, server_default="2")
        )


def downgrade() -> None:
    with op.batch_alter_table("bot_settings") as batch_op:
        batch_op.drop_column("catalog_category_columns")
        batch_op.drop_column("catalog_category_rows")

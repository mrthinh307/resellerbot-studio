"""Add per-bot Telegram visibility control for out-of-stock products."""

import sqlalchemy as sa
from alembic import op

revision = "0016_out_of_stock_visibility"
down_revision = "0015_category_colors"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "bot_settings",
        sa.Column(
            "show_out_of_stock_products",
            sa.Boolean(),
            nullable=False,
            server_default=sa.true(),
        ),
    )


def downgrade() -> None:
    with op.batch_alter_table("bot_settings") as batch:
        batch.drop_column("show_out_of_stock_products")

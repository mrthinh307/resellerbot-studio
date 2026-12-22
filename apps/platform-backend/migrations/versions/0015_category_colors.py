"""Store per-bot Telegram category colors."""

import sqlalchemy as sa
from alembic import op

revision = "0015_category_colors"
down_revision = "0014_store_banking"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("bot_settings", sa.Column("category_colors", sa.JSON(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("bot_settings") as batch:
        batch.drop_column("category_colors")

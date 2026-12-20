"""Add auto_sync_catalog toggle to bot_settings."""

import sqlalchemy as sa
from alembic import op

revision = "0009_auto_sync_catalog"
down_revision = "0008_bot_menu_builder"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("bot_settings") as batch_op:
        batch_op.add_column(
            sa.Column(
                "auto_sync_catalog",
                sa.Boolean(),
                nullable=False,
                server_default=sa.true(),
            )
        )


def downgrade() -> None:
    with op.batch_alter_table("bot_settings") as batch_op:
        batch_op.drop_column("auto_sync_catalog")

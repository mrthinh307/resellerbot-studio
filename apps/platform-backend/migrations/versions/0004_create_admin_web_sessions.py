"""Create owner sessions for Admin Web."""

import sqlalchemy as sa
from alembic import op

revision = "0004_admin_web_sessions"
down_revision = "0003_catalog_admin_audit"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "admin_web_sessions",
        sa.Column("token_hash", sa.String(64), primary_key=True),
        sa.Column("owner_telegram_id", sa.BigInteger(), nullable=False),
        sa.Column("expires_at", sa.BigInteger(), nullable=False),
    )
    op.create_index("ix_admin_web_sessions_expires_at", "admin_web_sessions", ["expires_at"])


def downgrade() -> None:
    op.drop_index("ix_admin_web_sessions_expires_at", table_name="admin_web_sessions")
    op.drop_table("admin_web_sessions")

"""Create supplier_sources table for per-bot external supplier integrations."""

import sqlalchemy as sa
from alembic import op

revision = "0006_supplier_sources"
down_revision = "0005_multi_tenant_foundation"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "supplier_sources",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "bot_id",
            sa.Integer(),
            sa.ForeignKey("bots.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column(
            "provider_type", sa.String(length=32), server_default="canboso_v2", nullable=False
        ),
        sa.Column("api_url", sa.String(length=500), nullable=False),
        sa.Column("api_key_encrypted", sa.Text(), nullable=False),
        sa.Column("status", sa.String(length=16), server_default="connected", nullable=False),
        sa.Column("balance_vnd", sa.BigInteger(), server_default="0", nullable=False),
        sa.Column("catalog_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("last_synced_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.current_timestamp(),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.current_timestamp(),
            nullable=False,
        ),
    )
    op.create_index("ix_supplier_sources_bot_id", "supplier_sources", ["bot_id"])


def downgrade() -> None:
    op.drop_index("ix_supplier_sources_bot_id", table_name="supplier_sources")
    op.drop_table("supplier_sources")

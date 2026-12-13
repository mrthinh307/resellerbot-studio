"""Create multi-tenant platform tables and scope existing data to Bot #1."""

import sqlalchemy as sa
from alembic import op

revision = "0005_multi_tenant_foundation"
down_revision = "0004_admin_web_sessions"
branch_labels = None
depends_on = None


def _seed_flagship_tenant_and_bot() -> None:
    tenants_table = sa.table(
        "tenants",
        sa.column("id", sa.Integer()),
        sa.column("slug", sa.String()),
        sa.column("name", sa.String()),
        sa.column("status", sa.String()),
        sa.column("max_bots", sa.Integer()),
    )
    bots_table = sa.table(
        "bots",
        sa.column("id", sa.Integer()),
        sa.column("tenant_id", sa.Integer()),
        sa.column("name", sa.String()),
        sa.column("slug", sa.String()),
        sa.column("status", sa.String()),
        sa.column("enabled_modules", sa.JSON()),
    )
    bot_settings_table = sa.table(
        "bot_settings",
        sa.column("bot_id", sa.Integer()),
        sa.column("shop_name", sa.String()),
        sa.column("tagline", sa.Text()),
        sa.column("telegram_support", sa.String()),
        sa.column("channel_link", sa.String()),
        sa.column("completion_templates", sa.JSON()),
    )

    op.bulk_insert(
        tenants_table,
        [
            {
                "id": 1,
                "slug": "supermax-store",
                "name": "SUPER MAX STORE",
                "status": "active",
                "max_bots": 10,
            }
        ],
    )
    op.bulk_insert(
        bots_table,
        [
            {
                "id": 1,
                "tenant_id": 1,
                "name": "SUPER MAX STORE",
                "slug": "supermax-store",
                "status": "active",
                "enabled_modules": ["store"],
            }
        ],
    )
    op.bulk_insert(
        bot_settings_table,
        [
            {
                "bot_id": 1,
                "shop_name": "SUPER MAX STORE",
                "tagline": "Premium digital accounts & instant activation",
                "telegram_support": "@josverstappen0203",
                "channel_link": "https://t.me/mmo_ai_free_today",
                "completion_templates": {},
            }
        ],
    )

    if op.get_bind().dialect.name == "postgresql":
        op.execute(
            "SELECT setval(pg_get_serial_sequence('tenants', 'id'), "
            "COALESCE((SELECT MAX(id) FROM tenants), 1))"
        )
        op.execute(
            "SELECT setval(pg_get_serial_sequence('bots', 'id'), "
            "COALESCE((SELECT MAX(id) FROM bots), 1))"
        )


def upgrade() -> None:
    op.create_table(
        "tenants",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("slug", sa.String(length=64), nullable=False, unique=True),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("status", sa.String(length=16), server_default="active", nullable=False),
        sa.Column("max_bots", sa.Integer(), server_default="1", nullable=False),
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

    op.create_table(
        "platform_users",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("email", sa.String(length=254), nullable=False, unique=True),
        sa.Column("password_hash", sa.String(length=255), nullable=False),
        sa.Column("display_name", sa.String(length=120), nullable=False),
        sa.Column("role", sa.String(length=24), nullable=False),
        sa.Column(
            "tenant_id",
            sa.Integer(),
            sa.ForeignKey("tenants.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("telegram_user_id", sa.BigInteger(), nullable=True),
        sa.Column("is_active", sa.Boolean(), server_default=sa.true(), nullable=False),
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
    op.create_index("ix_platform_users_tenant_id", "platform_users", ["tenant_id"])

    op.create_table(
        "bots",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "tenant_id",
            sa.Integer(),
            sa.ForeignKey("tenants.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("slug", sa.String(length=64), nullable=False),
        sa.Column("bot_token_encrypted", sa.Text(), nullable=True),
        sa.Column("telegram_bot_id", sa.BigInteger(), nullable=True, unique=True),
        sa.Column("telegram_username", sa.String(length=64), nullable=True),
        sa.Column("owner_telegram_id", sa.BigInteger(), nullable=True),
        sa.Column("status", sa.String(length=16), server_default="draft", nullable=False),
        sa.Column("webhook_secret", sa.String(length=64), nullable=True),
        sa.Column("enabled_modules", sa.JSON(), nullable=False),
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
        sa.UniqueConstraint("tenant_id", "slug", name="uq_bots_tenant_slug"),
    )
    op.create_index("ix_bots_tenant_id", "bots", ["tenant_id"])

    op.create_table(
        "bot_settings",
        sa.Column(
            "bot_id",
            sa.Integer(),
            sa.ForeignKey("bots.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("shop_name", sa.String(length=120), server_default="", nullable=False),
        sa.Column("tagline", sa.Text(), server_default="", nullable=False),
        sa.Column("banner_data_url", sa.Text(), nullable=True),
        sa.Column("banner_file_name", sa.String(length=255), nullable=True),
        sa.Column("telegram_support", sa.String(length=120), server_default="", nullable=False),
        sa.Column("zalo_support", sa.String(length=120), server_default="", nullable=False),
        sa.Column("custom_support_message", sa.Text(), server_default="", nullable=False),
        sa.Column("channel_link", sa.String(length=255), server_default="", nullable=False),
        sa.Column("topic_id", sa.String(length=32), server_default="", nullable=False),
        sa.Column("chat_id_or_username", sa.String(length=120), server_default="", nullable=False),
        sa.Column("markup_percent", sa.Integer(), nullable=True),
        sa.Column(
            "base_currency", sa.String(length=24), server_default="locale_default", nullable=False
        ),
        sa.Column(
            "sync_source_notifications", sa.Boolean(), server_default=sa.true(), nullable=False
        ),
        sa.Column("require_channel_join", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("restock_notifications", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("broadcast_mirroring", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("owner_order_alerts", sa.Boolean(), server_default=sa.true(), nullable=False),
        sa.Column("show_api_key_button", sa.Boolean(), server_default=sa.true(), nullable=False),
        sa.Column("completion_templates", sa.JSON(), nullable=False),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.current_timestamp(),
            nullable=False,
        ),
    )

    _seed_flagship_tenant_and_bot()

    bind = op.get_bind()
    dialect_name = bind.dialect.name

    # Scope catalog_categories to bot_id
    op.drop_index("ix_catalog_categories_listing", table_name="catalog_categories")
    if dialect_name == "sqlite":
        with op.batch_alter_table("catalog_categories", recreate="always") as batch_op:
            batch_op.add_column(
                sa.Column("bot_id", sa.Integer(), server_default="1", nullable=False)
            )
            batch_op.create_foreign_key(
                "fk_catalog_categories_bot_id", "bots", ["bot_id"], ["id"], ondelete="CASCADE"
            )
        with op.batch_alter_table("catalog_categories", recreate="always") as batch_op:
            batch_op.alter_column(
                "bot_id",
                existing_type=sa.Integer(),
                existing_nullable=False,
                existing_server_default="1",
                server_default=None,
            )
    else:
        op.add_column(
            "catalog_categories",
            sa.Column("bot_id", sa.Integer(), server_default="1", nullable=False),
        )
        op.create_foreign_key(
            "fk_catalog_categories_bot_id",
            "catalog_categories",
            "bots",
            ["bot_id"],
            ["id"],
            ondelete="CASCADE",
        )
        op.alter_column("catalog_categories", "bot_id", server_default=None)
    op.create_index(
        "ix_catalog_categories_listing",
        "catalog_categories",
        ["bot_id", "is_visible", "sort_order", "id"],
    )

    # Scope catalog_products to bot_id
    op.drop_index("ix_catalog_products_listing", table_name="catalog_products")
    if dialect_name == "sqlite":
        with op.batch_alter_table("catalog_products", recreate="always") as batch_op:
            batch_op.add_column(
                sa.Column("bot_id", sa.Integer(), server_default="1", nullable=False)
            )
            batch_op.create_foreign_key(
                "fk_catalog_products_bot_id", "bots", ["bot_id"], ["id"], ondelete="CASCADE"
            )
        with op.batch_alter_table("catalog_products", recreate="always") as batch_op:
            batch_op.alter_column(
                "bot_id",
                existing_type=sa.Integer(),
                existing_nullable=False,
                existing_server_default="1",
                server_default=None,
            )
    else:
        op.add_column(
            "catalog_products",
            sa.Column("bot_id", sa.Integer(), server_default="1", nullable=False),
        )
        op.create_foreign_key(
            "fk_catalog_products_bot_id",
            "catalog_products",
            "bots",
            ["bot_id"],
            ["id"],
            ondelete="CASCADE",
        )
        op.alter_column("catalog_products", "bot_id", server_default=None)
    op.create_index(
        "ix_catalog_products_listing",
        "catalog_products",
        ["bot_id", "category_id", "is_visible", "sort_order", "id"],
    )

    # Scope catalog_admin_audit to bot_id and optional actor_user_id
    if dialect_name == "sqlite":
        with op.batch_alter_table("catalog_admin_audit", recreate="always") as batch_op:
            batch_op.add_column(
                sa.Column("bot_id", sa.Integer(), server_default="1", nullable=False)
            )
            batch_op.add_column(sa.Column("actor_user_id", sa.Integer(), nullable=True))
            batch_op.alter_column("actor_telegram_id", existing_type=sa.BigInteger(), nullable=True)
            batch_op.create_foreign_key(
                "fk_catalog_admin_audit_bot_id", "bots", ["bot_id"], ["id"], ondelete="CASCADE"
            )
            batch_op.create_foreign_key(
                "fk_catalog_admin_audit_actor_user_id",
                "platform_users",
                ["actor_user_id"],
                ["id"],
                ondelete="SET NULL",
            )
        with op.batch_alter_table("catalog_admin_audit", recreate="always") as batch_op:
            batch_op.alter_column(
                "bot_id",
                existing_type=sa.Integer(),
                existing_nullable=False,
                existing_server_default="1",
                server_default=None,
            )
    else:
        op.add_column(
            "catalog_admin_audit",
            sa.Column("bot_id", sa.Integer(), server_default="1", nullable=False),
        )
        op.add_column(
            "catalog_admin_audit", sa.Column("actor_user_id", sa.Integer(), nullable=True)
        )
        op.alter_column(
            "catalog_admin_audit",
            "actor_telegram_id",
            existing_type=sa.BigInteger(),
            nullable=True,
        )
        op.create_foreign_key(
            "fk_catalog_admin_audit_bot_id",
            "catalog_admin_audit",
            "bots",
            ["bot_id"],
            ["id"],
            ondelete="CASCADE",
        )
        op.create_foreign_key(
            "fk_catalog_admin_audit_actor_user_id",
            "catalog_admin_audit",
            "platform_users",
            ["actor_user_id"],
            ["id"],
            ondelete="SET NULL",
        )
        op.alter_column("catalog_admin_audit", "bot_id", server_default=None)
    op.create_index("ix_catalog_admin_audit_bot_id", "catalog_admin_audit", ["bot_id"])

    # Scope user_preferences to composite primary key (bot_id, telegram_user_id)
    if dialect_name == "sqlite":
        with op.batch_alter_table("user_preferences", recreate="always") as batch_op:
            batch_op.add_column(
                sa.Column(
                    "bot_id", sa.Integer(), server_default="1", nullable=False, primary_key=True
                )
            )
            batch_op.create_primary_key("pk_user_preferences", ["bot_id", "telegram_user_id"])
            batch_op.create_foreign_key(
                "fk_user_preferences_bot_id", "bots", ["bot_id"], ["id"], ondelete="CASCADE"
            )
        with op.batch_alter_table("user_preferences", recreate="always") as batch_op:
            batch_op.alter_column(
                "bot_id",
                existing_type=sa.Integer(),
                existing_nullable=False,
                existing_server_default="1",
                server_default=None,
            )
    else:
        inspector = sa.inspect(bind)
        pk_name = inspector.get_pk_constraint("user_preferences").get("name")
        op.add_column(
            "user_preferences",
            sa.Column("bot_id", sa.Integer(), server_default="1", nullable=False),
        )
        if pk_name:
            op.drop_constraint(pk_name, "user_preferences", type_="primary")
        op.create_primary_key(
            "pk_user_preferences", "user_preferences", ["bot_id", "telegram_user_id"]
        )
        op.create_foreign_key(
            "fk_user_preferences_bot_id",
            "user_preferences",
            "bots",
            ["bot_id"],
            ["id"],
            ondelete="CASCADE",
        )
        op.alter_column("user_preferences", "bot_id", server_default=None)

    # Recreate admin_web_sessions linked to platform_users and active_bot_id
    op.drop_index("ix_admin_web_sessions_expires_at", table_name="admin_web_sessions")
    op.drop_table("admin_web_sessions")
    op.create_table(
        "admin_web_sessions",
        sa.Column("token_hash", sa.String(length=64), primary_key=True),
        sa.Column(
            "user_id",
            sa.Integer(),
            sa.ForeignKey("platform_users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "active_bot_id",
            sa.Integer(),
            sa.ForeignKey("bots.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("expires_at", sa.BigInteger(), nullable=False),
    )
    op.create_index("ix_admin_web_sessions_expires_at", "admin_web_sessions", ["expires_at"])
    op.create_index("ix_admin_web_sessions_user_id", "admin_web_sessions", ["user_id"])


def downgrade() -> None:
    bind = op.get_bind()
    dialect_name = bind.dialect.name

    op.drop_index("ix_admin_web_sessions_user_id", table_name="admin_web_sessions")
    op.drop_index("ix_admin_web_sessions_expires_at", table_name="admin_web_sessions")
    op.drop_table("admin_web_sessions")
    op.create_table(
        "admin_web_sessions",
        sa.Column("token_hash", sa.String(length=64), primary_key=True),
        sa.Column("owner_telegram_id", sa.BigInteger(), nullable=False),
        sa.Column("expires_at", sa.BigInteger(), nullable=False),
    )
    op.create_index("ix_admin_web_sessions_expires_at", "admin_web_sessions", ["expires_at"])

    op.execute(sa.text("DELETE FROM user_preferences WHERE bot_id <> 1"))
    if dialect_name == "sqlite":
        with op.batch_alter_table("user_preferences", recreate="always") as batch_op:
            batch_op.drop_constraint("fk_user_preferences_bot_id", type_="foreignkey")
            batch_op.drop_column("bot_id")
            batch_op.create_primary_key("pk_user_preferences", ["telegram_user_id"])
    else:
        op.drop_constraint("fk_user_preferences_bot_id", "user_preferences", type_="foreignkey")
        op.drop_constraint("pk_user_preferences", "user_preferences", type_="primary")
        op.drop_column("user_preferences", "bot_id")
        op.create_primary_key("user_preferences_pkey", "user_preferences", ["telegram_user_id"])

    op.drop_index("ix_catalog_admin_audit_bot_id", table_name="catalog_admin_audit")
    op.execute(sa.text("DELETE FROM catalog_admin_audit WHERE bot_id <> 1"))
    op.execute(
        sa.text(
            "UPDATE catalog_admin_audit SET actor_telegram_id = 0 WHERE actor_telegram_id IS NULL"
        )
    )
    if dialect_name == "sqlite":
        with op.batch_alter_table("catalog_admin_audit", recreate="always") as batch_op:
            batch_op.drop_constraint("fk_catalog_admin_audit_actor_user_id", type_="foreignkey")
            batch_op.drop_constraint("fk_catalog_admin_audit_bot_id", type_="foreignkey")
            batch_op.alter_column(
                "actor_telegram_id", existing_type=sa.BigInteger(), nullable=False
            )
            batch_op.drop_column("actor_user_id")
            batch_op.drop_column("bot_id")
    else:
        op.drop_constraint(
            "fk_catalog_admin_audit_actor_user_id", "catalog_admin_audit", type_="foreignkey"
        )
        op.drop_constraint(
            "fk_catalog_admin_audit_bot_id", "catalog_admin_audit", type_="foreignkey"
        )
        op.alter_column(
            "catalog_admin_audit",
            "actor_telegram_id",
            existing_type=sa.BigInteger(),
            nullable=False,
        )
        op.drop_column("catalog_admin_audit", "actor_user_id")
        op.drop_column("catalog_admin_audit", "bot_id")

    op.drop_index("ix_catalog_products_listing", table_name="catalog_products")
    op.execute(sa.text("DELETE FROM catalog_products WHERE bot_id <> 1"))
    if dialect_name == "sqlite":
        with op.batch_alter_table("catalog_products", recreate="always") as batch_op:
            batch_op.drop_constraint("fk_catalog_products_bot_id", type_="foreignkey")
            batch_op.drop_column("bot_id")
    else:
        op.drop_constraint("fk_catalog_products_bot_id", "catalog_products", type_="foreignkey")
        op.drop_column("catalog_products", "bot_id")
    op.create_index(
        "ix_catalog_products_listing",
        "catalog_products",
        ["category_id", "is_visible", "sort_order", "id"],
    )

    op.drop_index("ix_catalog_categories_listing", table_name="catalog_categories")
    op.execute(sa.text("DELETE FROM catalog_categories WHERE bot_id <> 1"))
    if dialect_name == "sqlite":
        with op.batch_alter_table("catalog_categories", recreate="always") as batch_op:
            batch_op.drop_constraint("fk_catalog_categories_bot_id", type_="foreignkey")
            batch_op.drop_column("bot_id")
    else:
        op.drop_constraint("fk_catalog_categories_bot_id", "catalog_categories", type_="foreignkey")
        op.drop_column("catalog_categories", "bot_id")
    op.create_index(
        "ix_catalog_categories_listing", "catalog_categories", ["is_visible", "sort_order", "id"]
    )

    op.drop_table("bot_settings")
    op.drop_index("ix_bots_tenant_id", table_name="bots")
    op.drop_table("bots")
    op.drop_index("ix_platform_users_tenant_id", table_name="platform_users")
    op.drop_table("platform_users")
    op.drop_table("tenants")

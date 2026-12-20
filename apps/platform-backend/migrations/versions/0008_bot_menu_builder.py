"""Freeze existing bots' menu layout. Version zero uses legacy visibility rules."""

import sqlalchemy as sa
from alembic import op

revision = "0008_bot_menu_builder"
down_revision = "0007_supplier_catalog_sync"
branch_labels = None
depends_on = None


def _legacy_menu():
    def rows(layout):
        return [
            [
                {
                    "id": key,
                    "label": {"vi": vi, "en": en},
                    "visible": True,
                    "action": {"type": action},
                }
                for key, action, vi, en in row
            ]
            for row in layout
        ]

    quick = [
        [
            ["q_shop", "store.catalog", "🛒 Sản phẩm", "🛒 Products"],
            ["q_support", "core.support", "💬 Hỗ trợ", "💬 Support"],
        ],
        [
            ["q_wallet", "store.wallet", "💰 Ví", "💰 Wallet"],
            ["q_api", "store.api", "🔗 API", "🔗 API"],
        ],
        [["q_warranty", "store.warranty", "🎫 Bảo hành", "🎫 Warranty"]],
    ]
    inline = [
        [["i_shop", "store.catalog", "🛒 Mua hàng", "🛒 Shop"]],
        [
            ["i_profile", "core.profile", "👤 Hồ sơ", "👤 Profile"],
            ["i_wallet", "store.wallet", "💰 Ví", "💰 Wallet"],
        ],
        [
            ["i_orders", "store.orders", "🗂 Lịch sử mua", "🗂 Purchase History"],
            ["i_warranty", "store.warranty", "🎫 Bảo hành", "🎫 Warranty"],
        ],
        [
            ["i_support", "core.support", "💬 Hỗ trợ", "💬 Support"],
            ["i_api", "store.api", "🔗 Liên kết API", "🔗 API Access"],
        ],
        [
            ["i_language", "core.language", "🌍 Ngôn ngữ", "🌍 Language"],
            ["i_channel", "core.channel", "📣 Kênh Telegram", "📣 Our Channel"],
        ],
    ]
    commands = [
        ["start", "Bắt đầu và mở bàn phím chọn nhanh", "Start and show quick actions"],
        ["menu", "Mở menu chính", "Open the main menu"],
        ["products", "Xem sản phẩm", "Browse products"],
        ["wallet", "Mở ví", "Open wallet"],
        ["support", "Liên hệ hỗ trợ", "Contact support"],
        ["api", "Xem mục liên kết API", "Open API access"],
        ["warranty", "Mở hỗ trợ bảo hành", "Get warranty support"],
        ["language", "Đổi ngôn ngữ", "Change language"],
    ]
    return {
        "schema_version": 1,
        "template_id": "full_store",
        "welcome": {"mode": "default", "vi": "", "en": ""},
        "quick_menu": {"enabled": True, "rows": rows(quick)},
        "inline_menu": {"enabled": True, "rows": rows(inline), "show_after_welcome": False},
        "commands": [
            {"name": name, "enabled": True, "description": {"vi": vi, "en": en}}
            for name, vi, en in commands
        ],
    }


def upgrade() -> None:
    if op.get_bind().dialect.name == "sqlite":
        # Published shortcuts and previous versions retain deleted category IDs.
        # Never reassign one of those IDs to a new category.
        with op.batch_alter_table(
            "catalog_categories", recreate="always", table_kwargs={"sqlite_autoincrement": True}
        ):
            pass
    menus = op.create_table(
        "bot_menus",
        sa.Column(
            "bot_id", sa.Integer(), sa.ForeignKey("bots.id", ondelete="CASCADE"), primary_key=True
        ),
        sa.Column("draft_config", sa.JSON(none_as_null=True)),
        sa.Column("published_config", sa.JSON(), nullable=False),
        sa.Column("previous_config", sa.JSON(none_as_null=True)),
        sa.Column("revision", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("published_version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("commands_synced_version", sa.Integer()),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.current_timestamp(),
            nullable=False,
        ),
        sa.Column("published_at", sa.DateTime(timezone=True)),
    )
    op.add_column("user_preferences", sa.Column("last_menu_version", sa.Integer()))
    bots = sa.table("bots", sa.column("id", sa.Integer()))
    op.execute(
        menus.insert().from_select(
            ["bot_id", "published_config", "published_version"],
            sa.select(bots.c.id, sa.literal(_legacy_menu(), type_=sa.JSON()), sa.literal(0)),
        )
    )


def downgrade() -> None:
    with op.batch_alter_table("user_preferences") as batch:
        batch.drop_column("last_menu_version")
    op.drop_table("bot_menus")
    if op.get_bind().dialect.name == "sqlite":
        with op.batch_alter_table("catalog_categories", recreate="always"):
            pass

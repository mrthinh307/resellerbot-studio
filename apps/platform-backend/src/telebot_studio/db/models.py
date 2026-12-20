from datetime import datetime

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    false,
    func,
    true,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class Tenant(Base):
    __tablename__ = "tenants"

    id: Mapped[int] = mapped_column(primary_key=True)
    slug: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, server_default="active")
    max_bots: Mapped[int] = mapped_column(Integer, nullable=False, server_default="1")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.current_timestamp()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.current_timestamp(),
        onupdate=func.current_timestamp(),
    )


class PlatformUser(Base):
    __tablename__ = "platform_users"

    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(254), unique=True, nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    display_name: Mapped[str] = mapped_column(String(120), nullable=False)
    role: Mapped[str] = mapped_column(String(24), nullable=False)
    tenant_id: Mapped[int | None] = mapped_column(
        ForeignKey("tenants.id", ondelete="SET NULL"), nullable=True, index=True
    )
    telegram_user_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=true())
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.current_timestamp()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.current_timestamp(),
        onupdate=func.current_timestamp(),
    )


class BotInstance(Base):
    __tablename__ = "bots"
    __table_args__ = (UniqueConstraint("tenant_id", "slug", name="uq_bots_tenant_slug"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(
        ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    slug: Mapped[str] = mapped_column(String(64), nullable=False)
    bot_token_encrypted: Mapped[str | None] = mapped_column(Text, nullable=True)
    telegram_bot_id: Mapped[int | None] = mapped_column(BigInteger, unique=True, nullable=True)
    telegram_username: Mapped[str | None] = mapped_column(String(64), nullable=True)
    owner_telegram_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False, server_default="draft")
    webhook_secret: Mapped[str | None] = mapped_column(String(64), nullable=True)
    enabled_modules: Mapped[list[str]] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.current_timestamp()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.current_timestamp(),
        onupdate=func.current_timestamp(),
    )


class BotSetting(Base):
    __tablename__ = "bot_settings"

    bot_id: Mapped[int] = mapped_column(ForeignKey("bots.id", ondelete="CASCADE"), primary_key=True)
    shop_name: Mapped[str] = mapped_column(String(120), nullable=False, server_default="")
    tagline: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    banner_data_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    banner_file_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    telegram_support: Mapped[str] = mapped_column(String(120), nullable=False, server_default="")
    zalo_support: Mapped[str] = mapped_column(String(120), nullable=False, server_default="")
    custom_support_message: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    channel_link: Mapped[str] = mapped_column(String(255), nullable=False, server_default="")
    topic_id: Mapped[str] = mapped_column(String(32), nullable=False, server_default="")
    chat_id_or_username: Mapped[str] = mapped_column(String(120), nullable=False, server_default="")
    markup_percent: Mapped[int | None] = mapped_column(Integer, nullable=True)
    base_currency: Mapped[str] = mapped_column(
        String(24), nullable=False, server_default="locale_default"
    )
    sync_source_notifications: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=true()
    )
    auto_sync_catalog: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=true())
    catalog_category_rows: Mapped[int] = mapped_column(Integer, nullable=False, server_default="4")
    catalog_category_columns: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default="2"
    )
    require_channel_join: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=false()
    )
    restock_notifications: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=false()
    )
    broadcast_mirroring: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=false()
    )
    owner_order_alerts: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=true())
    show_api_key_button: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=true()
    )
    completion_templates: Mapped[dict[str, dict[str, str]]] = mapped_column(JSON, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.current_timestamp(),
        onupdate=func.current_timestamp(),
    )


class BotMenu(Base):
    __tablename__ = "bot_menus"

    bot_id: Mapped[int] = mapped_column(ForeignKey("bots.id", ondelete="CASCADE"), primary_key=True)
    draft_config: Mapped[dict | None] = mapped_column(JSON(none_as_null=True))
    published_config: Mapped[dict] = mapped_column(JSON, nullable=False)
    previous_config: Mapped[dict | None] = mapped_column(JSON(none_as_null=True))
    revision: Mapped[int] = mapped_column(server_default="0")
    published_version: Mapped[int] = mapped_column(server_default="1")
    commands_synced_version: Mapped[int | None]
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.current_timestamp(),
        onupdate=func.current_timestamp(),
    )
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class UserPreference(Base):
    __tablename__ = "user_preferences"

    bot_id: Mapped[int] = mapped_column(ForeignKey("bots.id", ondelete="CASCADE"), primary_key=True)
    telegram_user_id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    language: Mapped[str] = mapped_column(String(2), nullable=False)
    last_menu_version: Mapped[int | None]
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.current_timestamp()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.current_timestamp(),
        onupdate=func.current_timestamp(),
    )


class CatalogCategory(Base):
    __tablename__ = "catalog_categories"
    __table_args__ = (
        Index("ix_catalog_categories_listing", "bot_id", "is_visible", "sort_order", "id"),
        {"sqlite_autoincrement": True},
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    bot_id: Mapped[int] = mapped_column(ForeignKey("bots.id", ondelete="CASCADE"), nullable=False)
    name_vi: Mapped[str] = mapped_column(String(120))
    name_en: Mapped[str] = mapped_column(String(120))
    sort_order: Mapped[int] = mapped_column(server_default="0")
    is_visible: Mapped[bool] = mapped_column(Boolean, server_default=false())


class CatalogProduct(Base):
    __tablename__ = "catalog_products"
    __table_args__ = (
        CheckConstraint("price_vnd > 0", name="ck_catalog_products_price_positive"),
        CheckConstraint(
            "pricing_mode IN ('manual', 'markup')",
            name="ck_catalog_products_pricing_mode",
        ),
        CheckConstraint(
            "stock_quantity IS NULL OR stock_quantity >= 0",
            name="ck_catalog_products_stock_nonnegative",
        ),
        CheckConstraint(
            "source_price_vnd IS NULL OR source_price_vnd > 0",
            name="ck_catalog_products_source_price_positive",
        ),
        UniqueConstraint(
            "bot_id",
            "source_id",
            "external_product_id",
            name="uq_catalog_products_bot_source_external",
        ),
        Index(
            "ix_catalog_products_listing",
            "bot_id",
            "category_id",
            "is_visible",
            "sort_order",
            "id",
        ),
        Index("ix_catalog_products_source_id", "source_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    bot_id: Mapped[int] = mapped_column(ForeignKey("bots.id", ondelete="CASCADE"), nullable=False)
    category_id: Mapped[int] = mapped_column(ForeignKey("catalog_categories.id"))
    source_id: Mapped[int | None] = mapped_column(
        ForeignKey("supplier_sources.id", ondelete="SET NULL"), nullable=True
    )
    external_product_id: Mapped[str | None] = mapped_column(String(120), nullable=True)
    external_product_type: Mapped[str | None] = mapped_column(String(32), nullable=True)
    purchase_requirements: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    name_vi: Mapped[str] = mapped_column(String(120))
    name_en: Mapped[str] = mapped_column(String(120))
    description_vi: Mapped[str] = mapped_column(Text, server_default="")
    description_en: Mapped[str] = mapped_column(Text, server_default="")
    price_vnd: Mapped[int] = mapped_column(BigInteger)
    source_price_vnd: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    stock_quantity: Mapped[int | None] = mapped_column(Integer, nullable=True)
    pricing_mode: Mapped[str] = mapped_column(
        String(16), nullable=False, default="manual", server_default="manual"
    )
    sort_order: Mapped[int] = mapped_column(server_default="0")
    is_visible: Mapped[bool] = mapped_column(Boolean, server_default=false())
    category_locked: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )
    last_synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class CatalogAdminAudit(Base):
    __tablename__ = "catalog_admin_audit"

    id: Mapped[int] = mapped_column(primary_key=True)
    bot_id: Mapped[int] = mapped_column(
        ForeignKey("bots.id", ondelete="CASCADE"), nullable=False, index=True
    )
    actor_telegram_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    actor_user_id: Mapped[int | None] = mapped_column(
        ForeignKey("platform_users.id", ondelete="SET NULL"), nullable=True
    )
    action: Mapped[str] = mapped_column(String(32))
    entity_type: Mapped[str] = mapped_column(String(32))
    entity_id: Mapped[int] = mapped_column(BigInteger)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.current_timestamp()
    )


class AdminWebSession(Base):
    __tablename__ = "admin_web_sessions"

    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("platform_users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    active_bot_id: Mapped[int | None] = mapped_column(
        ForeignKey("bots.id", ondelete="SET NULL"), nullable=True
    )
    expires_at: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)


class SupplierSource(Base):
    __tablename__ = "supplier_sources"

    id: Mapped[int] = mapped_column(primary_key=True)
    bot_id: Mapped[int] = mapped_column(
        ForeignKey("bots.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    provider_type: Mapped[str] = mapped_column(
        String(32), nullable=False, server_default="canboso_v2"
    )
    api_url: Mapped[str] = mapped_column(String(500), nullable=False)
    api_key_encrypted: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, server_default="connected")
    balance_vnd: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default="0")
    catalog_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    category_rules: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    last_synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.current_timestamp()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.current_timestamp(),
        onupdate=func.current_timestamp(),
    )

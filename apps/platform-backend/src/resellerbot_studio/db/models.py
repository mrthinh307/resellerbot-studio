from datetime import datetime

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    false,
    func,
    text,
    true,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

_PK_BIGINT = BigInteger().with_variant(Integer(), "sqlite")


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
    category_colors: Mapped[dict | None] = mapped_column(JSON(none_as_null=True))
    show_out_of_stock_products: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=true()
    )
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
        CheckConstraint("price_vnd >= 0", name="ck_catalog_products_price_positive"),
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
        CheckConstraint(
            "fulfillment_mode IN ('supplier','inventory','manual','unconfigured')",
            name="ck_catalog_products_fulfillment_mode",
        ),
        CheckConstraint(
            "unit_cost_vnd IS NULL OR unit_cost_vnd >= 0",
            name="ck_catalog_products_unit_cost_nonnegative",
        ),
        UniqueConstraint("bot_id", "id", name="uq_catalog_products_bot_id"),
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
    fulfillment_mode: Mapped[str] = mapped_column(
        String(16), nullable=False, default="unconfigured", server_default="unconfigured"
    )
    unit_cost_vnd: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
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
    __table_args__ = (UniqueConstraint("bot_id", "id", name="uq_supplier_sources_bot_id"),)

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


class BotWallet(Base):
    __tablename__ = "bot_wallets"
    __table_args__ = (
        CheckConstraint("balance_vnd >= 0", name="ck_bot_wallets_balance_nonnegative"),
        CheckConstraint("last_entry_seq >= 0", name="ck_bot_wallets_last_seq_nonnegative"),
        UniqueConstraint("bot_id", "deposit_code", name="uq_bot_wallets_bot_deposit_code"),
    )

    bot_id: Mapped[int] = mapped_column(
        ForeignKey("bots.id", ondelete="RESTRICT"), primary_key=True
    )
    telegram_user_id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    balance_vnd: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default="0")
    deposit_code: Mapped[str] = mapped_column(String(16), nullable=False)
    last_entry_seq: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default="0")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.current_timestamp()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.current_timestamp(),
        onupdate=func.current_timestamp(),
    )


class WalletTransaction(Base):
    __tablename__ = "wallet_transactions"
    __table_args__ = (
        CheckConstraint("seq > 0", name="ck_wallet_transactions_seq_positive"),
        CheckConstraint(
            "kind IN ('deposit','purchase','refund','adjustment')",
            name="ck_wallet_transactions_kind",
        ),
        CheckConstraint("delta_vnd <> 0", name="ck_wallet_transactions_delta_nonzero"),
        CheckConstraint(
            "balance_after_vnd >= 0",
            name="ck_wallet_transactions_balance_after_nonnegative",
        ),
        CheckConstraint(
            "(kind IN ('deposit','refund') AND delta_vnd > 0) "
            "OR (kind = 'purchase' AND delta_vnd < 0) "
            "OR (kind = 'adjustment')",
            name="ck_wallet_transactions_delta_sign",
        ),
        ForeignKeyConstraint(
            ["bot_id", "telegram_user_id"],
            ["bot_wallets.bot_id", "bot_wallets.telegram_user_id"],
            name="fk_wallet_transactions_wallet",
            ondelete="RESTRICT",
        ),
        UniqueConstraint("bot_id", "idempotency_key", name="uq_wallet_transactions_bot_idem"),
        UniqueConstraint(
            "bot_id", "telegram_user_id", "seq", name="uq_wallet_transactions_bot_user_seq"
        ),
        UniqueConstraint(
            "bot_id", "kind", "ref_type", "ref_id", name="uq_wallet_transactions_bot_kind_ref"
        ),
    )

    id: Mapped[int] = mapped_column(_PK_BIGINT, primary_key=True, autoincrement=True)
    bot_id: Mapped[int] = mapped_column(Integer, nullable=False)
    telegram_user_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    seq: Mapped[int] = mapped_column(BigInteger, nullable=False)
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    delta_vnd: Mapped[int] = mapped_column(BigInteger, nullable=False)
    balance_after_vnd: Mapped[int] = mapped_column(BigInteger, nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    request_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    ref_type: Mapped[str] = mapped_column(String(32), nullable=False)
    ref_id: Mapped[str] = mapped_column(String(128), nullable=False)
    actor_kind: Mapped[str] = mapped_column(String(16), nullable=False)
    actor_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    reason: Mapped[str] = mapped_column(String(255), nullable=False, server_default="")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.current_timestamp()
    )


class StoreAuditEvent(Base):
    __tablename__ = "store_audit_events"
    __table_args__ = (Index("ix_store_audit_events_bot_created", "bot_id", "created_at", "id"),)

    id: Mapped[int] = mapped_column(_PK_BIGINT, primary_key=True, autoincrement=True)
    bot_id: Mapped[int] = mapped_column(ForeignKey("bots.id", ondelete="RESTRICT"), nullable=False)
    actor_kind: Mapped[str] = mapped_column(String(16), nullable=False)
    actor_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    action: Mapped[str] = mapped_column(String(48), nullable=False)
    entity_type: Mapped[str] = mapped_column(String(32), nullable=False)
    entity_id: Mapped[str] = mapped_column(String(128), nullable=False)
    reason_code: Mapped[str] = mapped_column(String(64), nullable=False, server_default="")
    delta_vnd: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.current_timestamp()
    )


class CheckoutSession(Base):
    __tablename__ = "checkout_sessions"
    __table_args__ = (
        CheckConstraint("quantity BETWEEN 1 AND 100", name="ck_checkout_sessions_quantity_range"),
        CheckConstraint("unit_price_vnd >= 0", name="ck_checkout_sessions_unit_price_positive"),
        CheckConstraint("total_vnd >= 0", name="ck_checkout_sessions_total_positive"),
        CheckConstraint("exchange_rate > 0", name="ck_checkout_sessions_exchange_rate_positive"),
        CheckConstraint(
            "status IN ('draft','confirmed','cancelled','expired')",
            name="ck_checkout_sessions_status",
        ),
        UniqueConstraint("bot_id", "confirmation_id", name="uq_checkout_sessions_bot_confirmation"),
        UniqueConstraint("bot_id", "id", name="uq_checkout_sessions_bot_id"),
        Index("ix_checkout_sessions_bot_user_status", "bot_id", "telegram_user_id", "status"),
    )

    id: Mapped[int] = mapped_column(_PK_BIGINT, primary_key=True, autoincrement=True)
    bot_id: Mapped[int] = mapped_column(ForeignKey("bots.id", ondelete="RESTRICT"), nullable=False)
    confirmation_id: Mapped[str] = mapped_column(String(64), nullable=False)
    telegram_user_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    chat_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    prompt_message_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    step: Mapped[str] = mapped_column(String(32), nullable=False)
    product_id_snapshot: Mapped[int] = mapped_column(BigInteger, nullable=False)
    product_name_vi: Mapped[str] = mapped_column(String(120), nullable=False)
    product_name_en: Mapped[str] = mapped_column(String(120), nullable=False)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    variant_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    requirements_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    answers_encrypted: Mapped[str | None] = mapped_column(Text, nullable=True)
    unit_price_vnd: Mapped[int] = mapped_column(BigInteger, nullable=False)
    total_vnd: Mapped[int] = mapped_column(BigInteger, nullable=False)
    base_currency: Mapped[str] = mapped_column(String(24), nullable=False)
    exchange_rate: Mapped[int] = mapped_column(BigInteger, nullable=False)
    display_currency: Mapped[str] = mapped_column(String(8), nullable=False)
    display_amount: Mapped[str] = mapped_column(String(32), nullable=False)
    quote_version: Mapped[int] = mapped_column(Integer, nullable=False, server_default="1")
    language: Mapped[str] = mapped_column(String(2), nullable=False)
    payment_channel: Mapped[str] = mapped_column(
        String(24), nullable=False, server_default="wallet_vnd"
    )
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.current_timestamp()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.current_timestamp(),
        onupdate=func.current_timestamp(),
    )


class Order(Base):
    __tablename__ = "orders"
    __table_args__ = (
        CheckConstraint(
            "fulfillment_mode IN ('supplier','inventory','manual')",
            name="ck_orders_fulfillment_mode",
        ),
        CheckConstraint("source_origin IN ('supplier','own')", name="ck_orders_source_origin"),
        CheckConstraint("quantity BETWEEN 1 AND 100", name="ck_orders_quantity_range"),
        CheckConstraint("unit_price_vnd >= 0", name="ck_orders_unit_price_positive"),
        CheckConstraint("total_vnd >= 0", name="ck_orders_total_positive"),
        CheckConstraint(
            "expected_cost_vnd IS NULL OR expected_cost_vnd >= 0",
            name="ck_orders_expected_cost_nonnegative",
        ),
        CheckConstraint(
            "actual_cost_vnd IS NULL OR actual_cost_vnd >= 0",
            name="ck_orders_actual_cost_nonnegative",
        ),
        CheckConstraint("recovered_cost_vnd >= 0", name="ck_orders_recovered_cost_nonnegative"),
        CheckConstraint("exchange_rate > 0", name="ck_orders_exchange_rate_positive"),
        CheckConstraint(
            "delivery_status IN ('pending','sending','sent','failed','cancelled')",
            name="ck_orders_delivery_status",
        ),
        CheckConstraint(
            "status IN ('pending','processing','completed','failed','refunded')",
            name="ck_orders_status",
        ),
        ForeignKeyConstraint(
            ["bot_id", "telegram_user_id"],
            ["bot_wallets.bot_id", "bot_wallets.telegram_user_id"],
            name="fk_orders_wallet",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["bot_id", "source_id"],
            ["supplier_sources.bot_id", "supplier_sources.id"],
            name="fk_orders_bot_source",
            ondelete="RESTRICT",
        ),
        UniqueConstraint("bot_id", "order_code", name="uq_orders_bot_order_code"),
        UniqueConstraint("bot_id", "confirmation_id", name="uq_orders_bot_confirmation"),
        UniqueConstraint("bot_id", "id", name="uq_orders_bot_id"),
        Index("ix_orders_bot_user_created", "bot_id", "telegram_user_id", "created_at", "id"),
        Index("ix_orders_bot_status_created", "bot_id", "status", "created_at", "id"),
        Index("ix_orders_bot_origin_completed", "bot_id", "source_origin", "completed_at", "id"),
        Index("ix_orders_bot_refunded", "bot_id", "refunded_at", "id"),
    )

    id: Mapped[int] = mapped_column(_PK_BIGINT, primary_key=True, autoincrement=True)
    bot_id: Mapped[int] = mapped_column(ForeignKey("bots.id", ondelete="RESTRICT"), nullable=False)
    order_code: Mapped[str] = mapped_column(String(32), nullable=False)
    confirmation_id: Mapped[str] = mapped_column(String(64), nullable=False)
    telegram_user_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    product_id_snapshot: Mapped[int] = mapped_column(BigInteger, nullable=False)
    product_name_vi: Mapped[str] = mapped_column(String(120), nullable=False)
    product_name_en: Mapped[str] = mapped_column(String(120), nullable=False)
    fulfillment_mode: Mapped[str] = mapped_column(String(16), nullable=False)
    source_origin: Mapped[str] = mapped_column(String(16), nullable=False)
    source_provider: Mapped[str | None] = mapped_column(String(32), nullable=True)
    source_id_snapshot: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    source_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    external_product_id: Mapped[str | None] = mapped_column(String(120), nullable=True)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    unit_price_vnd: Mapped[int] = mapped_column(BigInteger, nullable=False)
    total_vnd: Mapped[int] = mapped_column(BigInteger, nullable=False)
    expected_cost_vnd: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    actual_cost_vnd: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    recovered_cost_vnd: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default="0")
    profit_vnd: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    exchange_rate: Mapped[int] = mapped_column(BigInteger, nullable=False)
    base_currency: Mapped[str] = mapped_column(String(24), nullable=False)
    display_currency: Mapped[str] = mapped_column(String(8), nullable=False)
    display_amount: Mapped[str] = mapped_column(String(32), nullable=False)
    payment_channel: Mapped[str] = mapped_column(
        String(24), nullable=False, server_default="wallet_vnd"
    )
    locale: Mapped[str] = mapped_column(String(2), nullable=False)
    requirements_snapshot: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    answers_encrypted: Mapped[str | None] = mapped_column(Text, nullable=True)
    delivery_encrypted: Mapped[str | None] = mapped_column(Text, nullable=True)
    delivery_status: Mapped[str] = mapped_column(
        String(24), nullable=False, server_default="pending"
    )
    delivery_parts_sent: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    delivery_parts_total: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    was_completed: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=false())
    needs_reconciliation: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=false()
    )
    error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    evidence_code: Mapped[str | None] = mapped_column(String(128), nullable=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False, server_default="1")
    paid_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    failed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    refunded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.current_timestamp()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.current_timestamp(),
        onupdate=func.current_timestamp(),
    )


class InventoryItem(Base):
    __tablename__ = "inventory_items"
    __table_args__ = (
        CheckConstraint("unit_cost_vnd >= 0", name="ck_inventory_items_unit_cost_nonnegative"),
        CheckConstraint(
            "status IN ('available','reserved','sold')",
            name="ck_inventory_items_status",
        ),
        CheckConstraint(
            "(status = 'available' AND order_id IS NULL) "
            "OR (status = 'reserved' AND order_id IS NOT NULL) "
            "OR (status = 'sold' AND order_id IS NOT NULL)",
            name="ck_inventory_items_status_order",
        ),
        ForeignKeyConstraint(
            ["bot_id", "product_id"],
            ["catalog_products.bot_id", "catalog_products.id"],
            name="fk_inventory_items_bot_product",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["bot_id", "order_id"],
            ["orders.bot_id", "orders.id"],
            name="fk_inventory_items_bot_order",
            ondelete="RESTRICT",
        ),
        UniqueConstraint(
            "bot_id", "product_id", "payload_hmac", name="uq_inventory_items_bot_product_hmac"
        ),
        Index("ix_inventory_items_bot_product_status", "bot_id", "product_id", "status", "id"),
    )

    id: Mapped[int] = mapped_column(_PK_BIGINT, primary_key=True, autoincrement=True)
    bot_id: Mapped[int] = mapped_column(Integer, nullable=False)
    product_id: Mapped[int] = mapped_column(Integer, nullable=False)
    batch_key: Mapped[str] = mapped_column(String(64), nullable=False)
    payload_encrypted: Mapped[str] = mapped_column(Text, nullable=False)
    payload_hmac: Mapped[str] = mapped_column(String(64), nullable=False)
    unit_cost_vnd: Mapped[int] = mapped_column(BigInteger, nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    order_id: Mapped[int | None] = mapped_column(_PK_BIGINT, nullable=True)
    reserved_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    sold_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.current_timestamp()
    )


class SupplierPurchase(Base):
    __tablename__ = "supplier_purchases"
    __table_args__ = (
        CheckConstraint(
            "status IN ('pending','calling','accepted','fulfilled','rejected','unknown')",
            name="ck_supplier_purchases_status",
        ),
        ForeignKeyConstraint(
            ["bot_id", "order_id"],
            ["orders.bot_id", "orders.id"],
            name="fk_supplier_purchases_bot_order",
            ondelete="RESTRICT",
        ),
        UniqueConstraint("bot_id", "order_id", name="uq_supplier_purchases_bot_order"),
        UniqueConstraint(
            "bot_id", "external_idempotency_key", name="uq_supplier_purchases_bot_ext_idem"
        ),
    )

    id: Mapped[int] = mapped_column(_PK_BIGINT, primary_key=True, autoincrement=True)
    bot_id: Mapped[int] = mapped_column(Integer, nullable=False)
    order_id: Mapped[int] = mapped_column(_PK_BIGINT, nullable=False)
    source_id: Mapped[int] = mapped_column(Integer, nullable=False)
    provider_type: Mapped[str] = mapped_column(String(32), nullable=False)
    external_idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    source_config_version: Mapped[int] = mapped_column(Integer, nullable=False, server_default="1")
    request_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    external_order_code: Mapped[str | None] = mapped_column(String(128), nullable=True)
    status: Mapped[str] = mapped_column(String(24), nullable=False)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    actual_cost_amount: Mapped[str | None] = mapped_column(String(32), nullable=True)
    actual_cost_currency: Mapped[str | None] = mapped_column(String(16), nullable=True)
    actual_cost_vnd: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    last_error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    next_reconcile_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    called_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.current_timestamp(),
        onupdate=func.current_timestamp(),
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.current_timestamp()
    )


class StoreJob(Base):
    __tablename__ = "store_jobs"
    __table_args__ = (
        CheckConstraint(
            "status IN ('pending','running','completed','failed','cancelled','needs_attention')",
            name="ck_store_jobs_status",
        ),
        UniqueConstraint("bot_id", "dedup_key", name="uq_store_jobs_bot_dedup"),
        Index("ix_store_jobs_bot_status_available", "bot_id", "status", "available_at", "id"),
    )

    id: Mapped[int] = mapped_column(_PK_BIGINT, primary_key=True, autoincrement=True)
    bot_id: Mapped[int] = mapped_column(ForeignKey("bots.id", ondelete="RESTRICT"), nullable=False)
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    ref_id: Mapped[str] = mapped_column(String(128), nullable=False)
    dedup_key: Mapped[str] = mapped_column(String(128), nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    max_attempts: Mapped[int] = mapped_column(Integer, nullable=False, server_default="5")
    available_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.current_timestamp()
    )
    leased_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    lease_version: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    last_error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.current_timestamp()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.current_timestamp(),
        onupdate=func.current_timestamp(),
    )


class BotBankSetting(Base):
    __tablename__ = "bot_bank_settings"
    __table_args__ = (
        CheckConstraint("environment IN ('test','live')", name="ck_bot_bank_settings_environment"),
        UniqueConstraint(
            "environment", "normalized_account", name="uq_bot_bank_settings_env_account"
        ),
    )

    bot_id: Mapped[int] = mapped_column(
        ForeignKey("bots.id", ondelete="RESTRICT"), primary_key=True
    )
    provider: Mapped[str] = mapped_column(String(16), nullable=False, server_default="sepay")
    environment: Mapped[str] = mapped_column(String(16), nullable=False, server_default="test")
    bank_code: Mapped[str] = mapped_column(String(32), nullable=False, server_default="")
    account_number: Mapped[str] = mapped_column(String(64), nullable=False, server_default="")
    account_name: Mapped[str] = mapped_column(String(120), nullable=False, server_default="")
    normalized_account: Mapped[str | None] = mapped_column(String(96), nullable=True)
    webhook_secret_encrypted: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=false())
    version: Mapped[int] = mapped_column(Integer, nullable=False, server_default="1")
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.current_timestamp(),
        onupdate=func.current_timestamp(),
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.current_timestamp()
    )


class WalletTopup(Base):
    __tablename__ = "wallet_topups"
    __table_args__ = (
        CheckConstraint("expected_vnd > 0", name="ck_wallet_topups_expected_positive"),
        CheckConstraint("environment IN ('test','live')", name="ck_wallet_topups_environment"),
        CheckConstraint(
            "status IN ('pending','paid','expired','cancelled')",
            name="ck_wallet_topups_status",
        ),
        ForeignKeyConstraint(
            ["bot_id", "telegram_user_id"],
            ["bot_wallets.bot_id", "bot_wallets.telegram_user_id"],
            name="fk_wallet_topups_wallet",
            ondelete="RESTRICT",
        ),
        UniqueConstraint("bot_id", "request_key", name="uq_wallet_topups_bot_request_key"),
        UniqueConstraint("bot_id", "full_code", name="uq_wallet_topups_bot_full_code"),
        UniqueConstraint("bot_id", "id", name="uq_wallet_topups_bot_id"),
    )

    id: Mapped[int] = mapped_column(_PK_BIGINT, primary_key=True, autoincrement=True)
    bot_id: Mapped[int] = mapped_column(Integer, nullable=False)
    telegram_user_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    request_key: Mapped[str] = mapped_column(String(128), nullable=False)
    full_code: Mapped[str] = mapped_column(String(32), nullable=False)
    expected_vnd: Mapped[int] = mapped_column(BigInteger, nullable=False)
    environment: Mapped[str] = mapped_column(String(16), nullable=False)
    bank_code: Mapped[str] = mapped_column(String(32), nullable=False)
    account_number: Mapped[str] = mapped_column(String(64), nullable=False)
    account_name: Mapped[str] = mapped_column(String(120), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    paid_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.current_timestamp()
    )


class BankEvent(Base):
    __tablename__ = "bank_events"
    __table_args__ = (
        CheckConstraint("amount_vnd > 0", name="ck_bank_events_amount_positive"),
        CheckConstraint(
            "status IN ('credited','needs_review','rejected','anomaly')",
            name="ck_bank_events_status",
        ),
        ForeignKeyConstraint(
            ["bot_id", "matched_topup_id"],
            ["wallet_topups.bot_id", "wallet_topups.id"],
            name="fk_bank_events_bot_topup",
            ondelete="RESTRICT",
        ),
        UniqueConstraint(
            "bot_id",
            "provider",
            "environment",
            "provider_transaction_id",
            name="uq_bank_events_bot_provider_tx",
        ),
        UniqueConstraint("bot_id", "id", name="uq_bank_events_bot_id"),
        Index("ix_bank_events_bot_status_created", "bot_id", "status", "created_at", "id"),
        Index(
            "uq_bank_events_credited_topup",
            "bot_id",
            "matched_topup_id",
            unique=True,
            postgresql_where=text("status = 'credited' AND matched_topup_id IS NOT NULL"),
            sqlite_where=text("status = 'credited' AND matched_topup_id IS NOT NULL"),
        ),
    )

    id: Mapped[int] = mapped_column(_PK_BIGINT, primary_key=True, autoincrement=True)
    bot_id: Mapped[int] = mapped_column(ForeignKey("bots.id", ondelete="RESTRICT"), nullable=False)
    provider: Mapped[str] = mapped_column(String(16), nullable=False)
    environment: Mapped[str] = mapped_column(String(16), nullable=False)
    provider_transaction_id: Mapped[str] = mapped_column(String(128), nullable=False)
    payload_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    amount_vnd: Mapped[int] = mapped_column(BigInteger, nullable=False)
    account_number: Mapped[str] = mapped_column(String(64), nullable=False, server_default="")
    bank_code: Mapped[str] = mapped_column(String(32), nullable=False, server_default="")
    detected_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    transferred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False)
    reason_code: Mapped[str] = mapped_column(String(64), nullable=False, server_default="")
    matched_topup_id: Mapped[int | None] = mapped_column(_PK_BIGINT, nullable=True)
    matched_user_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    wallet_transaction_id: Mapped[int | None] = mapped_column(_PK_BIGINT, nullable=True)
    resolved_by_user_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    resolution_reason: Mapped[str] = mapped_column(String(255), nullable=False, server_default="")
    raw_summary_encrypted: Mapped[str | None] = mapped_column(Text, nullable=True)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.current_timestamp()
    )

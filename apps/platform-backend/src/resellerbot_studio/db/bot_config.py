from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum
from secrets import token_urlsafe

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from resellerbot_studio.db.models import (
    BotInstance,
    BotMenu,
    BotSetting,
    CatalogCategory,
    CatalogProduct,
    Order,
    SupplierPurchase,
    SupplierSource,
)
from resellerbot_studio.menu.schemas import CategoryColors

DEFAULT_COMPLETION_TEMPLATES: dict[str, dict[str, str]] = {
    "email": {
        "vi": (
            "🎉 Đơn hàng {order_code} tại {shop} đã kích hoạt thành công!\n\n"
            "Sản phẩm: {product}\nEmail kích hoạt: {email}\n"
            "Cảm ơn bạn đã tin tưởng và ủng hộ!"
        ),
        "en": (
            "🎉 Order {order_code} at {shop} has been activated!\n\n"
            "Product: {product}\nActivation email: {email}\n"
            "Thank you for shopping with us!"
        ),
    },
    "phone": {
        "vi": (
            "🎉 Đơn hàng {order_code} tại {shop} đã kích hoạt thành công!\n\n"
            "Sản phẩm: {product}\nSố điện thoại: {phone}\n"
            "Cảm ơn bạn đã tin tưởng và ủng hộ!"
        ),
        "en": (
            "🎉 Order {order_code} at {shop} has been activated!\n\n"
            "Product: {product}\nPhone number: {phone}\n"
            "Thank you for shopping with us!"
        ),
    },
    "custom": {
        "vi": (
            "🎉 Đơn hàng {order_code} tại {shop} đã hoàn tất!\n\n"
            "Sản phẩm: {product}\nThông tin kích hoạt: {target}\n"
            "Cảm ơn bạn đã tin tưởng và ủng hộ!"
        ),
        "en": (
            "🎉 Order {order_code} at {shop} is complete!\n\n"
            "Product: {product}\nActivation target: {target}\n"
            "Thank you for shopping with us!"
        ),
    },
}

_TEMPLATE_KEYS = ("email", "phone", "custom")
_TEMPLATE_LANGS = ("vi", "en")


def normalize_completion_templates(raw: dict | None) -> dict[str, dict[str, str]]:
    """Return all template keys and locales filled with neutral defaults when omitted or blank."""
    normalized: dict[str, dict[str, str]] = {}
    for key in _TEMPLATE_KEYS:
        raw_entry = raw.get(key) if isinstance(raw, dict) else None
        entry: dict[str, str] = {}
        for lang in _TEMPLATE_LANGS:
            candidate = raw_entry.get(lang) if isinstance(raw_entry, dict) else None
            if isinstance(candidate, str) and candidate.strip():
                entry[lang] = candidate.strip()
            else:
                entry[lang] = DEFAULT_COMPLETION_TEMPLATES[key][lang]
        normalized[key] = entry
    return normalized


class BotActivateStatus(StrEnum):
    NOT_FOUND = "not_found"
    SETUP_INCOMPLETE = "setup_incomplete"
    ACTIVATED = "activated"


class SupplierSourceResultStatus(StrEnum):
    OK = "ok"
    BOT_NOT_FOUND = "bot_not_found"
    SOURCE_NOT_FOUND = "source_not_found"
    SOURCE_IN_USE = "source_in_use"


@dataclass(frozen=True)
class BotSetupStep:
    key: str
    required: bool
    completed: bool


@dataclass(frozen=True)
class BotSetupProgress:
    steps: list[BotSetupStep]
    completed_steps: int
    total_steps: int
    required_completed: int
    required_total: int
    can_activate: bool
    is_active: bool


@dataclass(frozen=True)
class BotSettingsState:
    shop_name: str
    tagline: str
    banner_data_url: str | None
    banner_file_name: str | None
    telegram_support: str
    zalo_support: str
    custom_support_message: str
    channel_link: str
    topic_id: str
    chat_id_or_username: str
    markup_percent: int | None
    base_currency: str
    sync_source_notifications: bool
    auto_sync_catalog: bool
    catalog_category_rows: int
    catalog_category_columns: int
    category_colors: CategoryColors | None
    show_out_of_stock_products: bool | None
    require_channel_join: bool
    restock_notifications: bool
    broadcast_mirroring: bool
    owner_order_alerts: bool
    show_api_key_button: bool
    completion_templates: dict[str, dict[str, str]]


@dataclass(frozen=True)
class BotConfigSnapshot:
    bot: BotInstance
    settings: BotSettingsState
    sources: list[SupplierSource]
    setup: BotSetupProgress


@dataclass(frozen=True)
class ActiveRuntimeBot:
    bot_id: int
    tenant_id: int
    slug: str
    name: str
    status: str
    bot_token_encrypted: str
    webhook_secret: str | None
    show_api_key_button: bool
    enabled_modules: tuple[str, ...]
    telegram_username: str | None
    telegram_bot_id: int | None
    menu_version: int | None
    commands_synced_version: int | None
    published_config: dict | None

    @property
    def commands_pending(self) -> bool:
        return self.menu_version != self.commands_synced_version


def _default_settings_state(shop_name: str) -> BotSettingsState:
    return BotSettingsState(
        shop_name=shop_name,
        tagline="",
        banner_data_url=None,
        banner_file_name=None,
        telegram_support="",
        zalo_support="",
        custom_support_message="",
        channel_link="",
        topic_id="",
        chat_id_or_username="",
        markup_percent=None,
        base_currency="locale_default",
        sync_source_notifications=True,
        auto_sync_catalog=True,
        catalog_category_rows=4,
        catalog_category_columns=2,
        category_colors=CategoryColors(),
        show_out_of_stock_products=True,
        require_channel_join=False,
        restock_notifications=False,
        broadcast_mirroring=False,
        owner_order_alerts=True,
        show_api_key_button=True,
        completion_templates=normalize_completion_templates(None),
    )


def _settings_state(bot: BotInstance, setting: BotSetting | None) -> BotSettingsState:
    if setting is None:
        return _default_settings_state(bot.name)
    return BotSettingsState(
        shop_name=setting.shop_name,
        tagline=setting.tagline,
        banner_data_url=setting.banner_data_url,
        banner_file_name=setting.banner_file_name,
        telegram_support=setting.telegram_support,
        zalo_support=setting.zalo_support,
        custom_support_message=setting.custom_support_message,
        channel_link=setting.channel_link,
        topic_id=setting.topic_id,
        chat_id_or_username=setting.chat_id_or_username,
        markup_percent=setting.markup_percent,
        base_currency=setting.base_currency,
        sync_source_notifications=setting.sync_source_notifications,
        auto_sync_catalog=setting.auto_sync_catalog,
        catalog_category_rows=setting.catalog_category_rows,
        catalog_category_columns=setting.catalog_category_columns,
        category_colors=CategoryColors.model_validate(setting.category_colors or {}),
        show_out_of_stock_products=setting.show_out_of_stock_products,
        require_channel_join=setting.require_channel_join,
        restock_notifications=setting.restock_notifications,
        broadcast_mirroring=setting.broadcast_mirroring,
        owner_order_alerts=setting.owner_order_alerts,
        show_api_key_button=setting.show_api_key_button,
        completion_templates=normalize_completion_templates(setting.completion_templates),
    )


async def _upsert_bot_setting(
    session: AsyncSession, bot_id: int, state: BotSettingsState, *, token_changed: bool = False
) -> None:
    setting = await session.get(BotSetting, bot_id)
    previous_show_api = setting is None or setting.show_api_key_button
    if token_changed or previous_show_api != state.show_api_key_button:
        await session.execute(
            update(BotMenu).where(BotMenu.bot_id == bot_id).values(commands_synced_version=None)
        )
    if setting is None:
        setting = BotSetting(bot_id=bot_id)
        session.add(setting)
    setting.shop_name = state.shop_name
    setting.tagline = state.tagline
    setting.banner_data_url = state.banner_data_url
    setting.banner_file_name = state.banner_file_name
    setting.telegram_support = state.telegram_support
    setting.zalo_support = state.zalo_support
    setting.custom_support_message = state.custom_support_message
    setting.channel_link = state.channel_link
    setting.topic_id = state.topic_id
    setting.chat_id_or_username = state.chat_id_or_username
    setting.markup_percent = state.markup_percent
    setting.base_currency = state.base_currency
    setting.sync_source_notifications = state.sync_source_notifications
    setting.auto_sync_catalog = state.auto_sync_catalog
    setting.catalog_category_rows = state.catalog_category_rows
    setting.catalog_category_columns = state.catalog_category_columns
    if state.category_colors is not None:
        setting.category_colors = state.category_colors.model_dump()
    if state.show_out_of_stock_products is not None:
        setting.show_out_of_stock_products = state.show_out_of_stock_products
    setting.require_channel_join = state.require_channel_join
    setting.restock_notifications = state.restock_notifications
    setting.broadcast_mirroring = state.broadcast_mirroring
    setting.owner_order_alerts = state.owner_order_alerts
    setting.show_api_key_button = state.show_api_key_button
    setting.completion_templates = state.completion_templates


def _is_token_ready(bot: BotInstance) -> bool:
    return bool(bot.bot_token_encrypted) and bot.telegram_bot_id is not None


def _is_branding_ready(settings: BotSettingsState) -> bool:
    return bool(settings.shop_name.strip()) and bool(
        settings.telegram_support.strip() or settings.channel_link.strip()
    )


def _compute_setup_progress(
    bot: BotInstance,
    settings: BotSettingsState,
    source_count: int,
    visible_category_count: int,
    visible_product_count: int,
) -> BotSetupProgress:
    step_token = BotSetupStep(
        key="bot_token",
        required=True,
        completed=_is_token_ready(bot),
    )
    step_branding = BotSetupStep(
        key="shop_branding",
        required=True,
        completed=_is_branding_ready(settings),
    )
    step_pricing = BotSetupStep(
        key="pricing_or_source",
        required=False,
        completed=settings.markup_percent is not None or source_count > 0,
    )
    step_catalog = BotSetupStep(
        key="catalog",
        required=False,
        completed=visible_category_count > 0 and visible_product_count > 0,
    )
    step_activate = BotSetupStep(
        key="activate",
        required=True,
        completed=bot.status == "active",
    )
    steps = [step_token, step_branding, step_pricing, step_catalog, step_activate]
    return BotSetupProgress(
        steps=steps,
        completed_steps=sum(1 for step in steps if step.completed),
        total_steps=len(steps),
        required_completed=sum(1 for step in steps if step.required and step.completed),
        required_total=sum(1 for step in steps if step.required),
        can_activate=step_token.completed and step_branding.completed,
        is_active=bot.status == "active",
    )


def _runtime_bot_from_row(
    bot: BotInstance,
    setting: BotSetting | None,
    menu_version: int | None = None,
    synced_version: int | None = None,
    published_config: dict | None = None,
) -> ActiveRuntimeBot:
    return ActiveRuntimeBot(
        bot_id=bot.id,
        tenant_id=bot.tenant_id,
        slug=bot.slug,
        name=bot.name,
        status=bot.status,
        bot_token_encrypted=bot.bot_token_encrypted or "",
        webhook_secret=bot.webhook_secret,
        show_api_key_button=True if setting is None else bool(setting.show_api_key_button),
        enabled_modules=tuple(str(module) for module in (bot.enabled_modules or ())),
        telegram_username=bot.telegram_username,
        telegram_bot_id=bot.telegram_bot_id,
        menu_version=menu_version,
        commands_synced_version=synced_version,
        published_config=published_config,
    )


def _bot_filters(bot_id: int, tenant_id: int | None) -> list:
    filters = [BotInstance.id == bot_id]
    if tenant_id is not None:
        filters.append(BotInstance.tenant_id == tenant_id)
    return filters


async def _lock_bot(
    session: AsyncSession, bot_id: int, *, tenant_id: int | None = None
) -> BotInstance | None:
    filters = _bot_filters(bot_id, tenant_id)
    if session.bind is not None and session.bind.dialect.name == "sqlite":
        # Acquire SQLite's write lock upfront so concurrent readers cannot cause SQLITE_BUSY on upgrade.
        await session.execute(update(BotInstance).where(*filters).values(status=BotInstance.status))
    return await session.scalar(select(BotInstance).where(*filters).with_for_update())


class BotConfigRepository:
    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._sessions = session_factory

    async def get_bot_config(
        self, bot_id: int, *, tenant_id: int | None = None
    ) -> BotConfigSnapshot | None:
        filters = _bot_filters(bot_id, tenant_id)
        async with self._sessions() as session:
            bot = await session.scalar(select(BotInstance).where(*filters))
            if bot is None:
                return None
            setting = await session.get(BotSetting, bot_id)
            sources = list(
                (
                    await session.scalars(
                        select(SupplierSource)
                        .where(SupplierSource.bot_id == bot_id)
                        .order_by(SupplierSource.id)
                    )
                ).all()
            )
            visible_category_count = (
                await session.scalar(
                    select(func.count(CatalogCategory.id)).where(
                        CatalogCategory.bot_id == bot_id, CatalogCategory.is_visible
                    )
                )
                or 0
            )
            visible_product_count = (
                await session.scalar(
                    select(func.count(CatalogProduct.id)).where(
                        CatalogProduct.bot_id == bot_id, CatalogProduct.is_visible
                    )
                )
                or 0
            )
            settings_state = _settings_state(bot, setting)
            setup = _compute_setup_progress(
                bot,
                settings_state,
                len(sources),
                int(visible_category_count),
                int(visible_product_count),
            )
            return BotConfigSnapshot(
                bot=bot,
                settings=settings_state,
                sources=sources,
                setup=setup,
            )

    async def get_setup_progress_map(
        self, bots: Sequence[BotInstance]
    ) -> dict[int, BotSetupProgress]:
        if not bots:
            return {}
        bot_ids = [bot.id for bot in bots]
        async with self._sessions() as session:
            settings_rows = (
                await session.scalars(select(BotSetting).where(BotSetting.bot_id.in_(bot_ids)))
            ).all()
            settings_by_bot_id = {row.bot_id: row for row in settings_rows}

            source_rows = (
                await session.execute(
                    select(SupplierSource.bot_id, func.count(SupplierSource.id))
                    .where(SupplierSource.bot_id.in_(bot_ids))
                    .group_by(SupplierSource.bot_id)
                )
            ).all()
            source_counts = {bot_id: int(count) for bot_id, count in source_rows}

            category_rows = (
                await session.execute(
                    select(CatalogCategory.bot_id, func.count(CatalogCategory.id))
                    .where(CatalogCategory.bot_id.in_(bot_ids), CatalogCategory.is_visible)
                    .group_by(CatalogCategory.bot_id)
                )
            ).all()
            category_counts = {bot_id: int(count) for bot_id, count in category_rows}

            product_rows = (
                await session.execute(
                    select(CatalogProduct.bot_id, func.count(CatalogProduct.id))
                    .where(CatalogProduct.bot_id.in_(bot_ids), CatalogProduct.is_visible)
                    .group_by(CatalogProduct.bot_id)
                )
            ).all()
            product_counts = {bot_id: int(count) for bot_id, count in product_rows}

        return {
            bot.id: _compute_setup_progress(
                bot,
                _settings_state(bot, settings_by_bot_id.get(bot.id)),
                source_counts.get(bot.id, 0),
                category_counts.get(bot.id, 0),
                product_counts.get(bot.id, 0),
            )
            for bot in bots
        }

    async def save_bot_config(
        self,
        bot_id: int,
        *,
        tenant_id: int | None = None,
        owner_telegram_id: int | None,
        bot_token_encrypted: str | None = None,
        update_token: bool = False,
        shop_name: str,
        tagline: str,
        banner_data_url: str | None,
        banner_file_name: str | None,
        telegram_support: str,
        zalo_support: str,
        custom_support_message: str,
        channel_link: str,
        topic_id: str,
        chat_id_or_username: str,
        markup_percent: int | None,
        base_currency: str,
        sync_source_notifications: bool,
        require_channel_join: bool,
        restock_notifications: bool,
        broadcast_mirroring: bool,
        owner_order_alerts: bool,
        show_api_key_button: bool,
        completion_templates: dict | None,
        auto_sync_catalog: bool = True,
        catalog_category_rows: int = 4,
        catalog_category_columns: int = 2,
        category_colors: CategoryColors | None = None,
        show_out_of_stock_products: bool | None = None,
    ) -> BotConfigSnapshot | None:
        state = BotSettingsState(
            shop_name=shop_name,
            tagline=tagline,
            banner_data_url=banner_data_url,
            banner_file_name=banner_file_name if banner_data_url is not None else None,
            telegram_support=telegram_support,
            zalo_support=zalo_support,
            custom_support_message=custom_support_message,
            channel_link=channel_link,
            topic_id=topic_id,
            chat_id_or_username=chat_id_or_username,
            markup_percent=markup_percent,
            base_currency=base_currency,
            sync_source_notifications=sync_source_notifications,
            auto_sync_catalog=auto_sync_catalog,
            catalog_category_rows=catalog_category_rows,
            catalog_category_columns=catalog_category_columns,
            category_colors=category_colors,
            show_out_of_stock_products=show_out_of_stock_products,
            require_channel_join=require_channel_join,
            restock_notifications=restock_notifications,
            broadcast_mirroring=broadcast_mirroring,
            owner_order_alerts=owner_order_alerts,
            show_api_key_button=show_api_key_button,
            completion_templates=normalize_completion_templates(completion_templates),
        )
        async with self._sessions.begin() as session:
            bot = await _lock_bot(session, bot_id, tenant_id=tenant_id)
            if bot is None:
                return None

            bot.owner_telegram_id = owner_telegram_id
            if update_token:
                bot.bot_token_encrypted = bot_token_encrypted
                bot.telegram_bot_id = None
                bot.telegram_username = None
                bot.webhook_secret = token_urlsafe(32)

            previous_setting = await session.get(BotSetting, bot_id)
            previous_markup = (
                previous_setting.markup_percent if previous_setting is not None else None
            )
            await _upsert_bot_setting(session, bot_id, state, token_changed=update_token)
            if state.markup_percent != previous_markup:
                # Supplier sync also imports this repository's locking helpers.
                from resellerbot_studio.suppliers.pricing import calculate_reseller_price_vnd

                markup_products = (
                    await session.scalars(
                        select(CatalogProduct).where(
                            CatalogProduct.bot_id == bot_id,
                            CatalogProduct.pricing_mode == "markup",
                            CatalogProduct.source_price_vnd.is_not(None),
                        )
                    )
                ).all()
                for product in markup_products:
                    if product.source_price_vnd is not None:
                        product.price_vnd = calculate_reseller_price_vnd(
                            product.source_price_vnd, state.markup_percent
                        )

        return await self.get_bot_config(bot_id, tenant_id=tenant_id)

    async def reset_bot_settings(
        self, bot_id: int, *, tenant_id: int | None = None
    ) -> BotConfigSnapshot | None:
        async with self._sessions.begin() as session:
            bot = await _lock_bot(session, bot_id, tenant_id=tenant_id)
            if bot is None:
                return None

            await _upsert_bot_setting(session, bot_id, _default_settings_state(bot.name))

        return await self.get_bot_config(bot_id, tenant_id=tenant_id)

    async def _get_supplier_source(self, bot_id: int, source_id: int) -> SupplierSource | None:
        async with self._sessions() as session:
            return await session.scalar(
                select(SupplierSource).where(
                    SupplierSource.id == source_id, SupplierSource.bot_id == bot_id
                )
            )

    async def create_supplier_source(
        self,
        bot_id: int,
        *,
        tenant_id: int | None = None,
        name: str,
        provider_type: str,
        api_url: str,
        api_key_encrypted: str,
        status: str = "connected",
        balance_vnd: int = 0,
    ) -> SupplierSource | None:
        async with self._sessions.begin() as session:
            bot = await _lock_bot(session, bot_id, tenant_id=tenant_id)
            if bot is None:
                return None
            source = SupplierSource(
                bot_id=bot_id,
                name=name,
                provider_type=provider_type,
                api_url=api_url,
                api_key_encrypted=api_key_encrypted,
                status=status,
                balance_vnd=balance_vnd,
            )
            session.add(source)
            await session.flush()
            source_id = source.id

        return await self._get_supplier_source(bot_id, source_id)

    async def update_supplier_source(
        self,
        bot_id: int,
        source_id: int,
        *,
        tenant_id: int | None = None,
        name: str,
        provider_type: str,
        api_url: str,
        api_key_encrypted: str | None = None,
        status: str,
    ) -> tuple[SupplierSourceResultStatus, SupplierSource | None]:
        async with self._sessions.begin() as session:
            bot = await _lock_bot(session, bot_id, tenant_id=tenant_id)
            if bot is None:
                return SupplierSourceResultStatus.BOT_NOT_FOUND, None
            source = await session.scalar(
                select(SupplierSource).where(
                    SupplierSource.id == source_id, SupplierSource.bot_id == bot_id
                )
            )
            if source is None:
                return SupplierSourceResultStatus.SOURCE_NOT_FOUND, None

            source.name = name
            source.provider_type = provider_type
            source.api_url = api_url
            source.status = status
            if api_key_encrypted is not None:
                source.api_key_encrypted = api_key_encrypted

        updated = await self._get_supplier_source(bot_id, source_id)
        if updated is None:
            return SupplierSourceResultStatus.SOURCE_NOT_FOUND, None
        return SupplierSourceResultStatus.OK, updated

    async def delete_supplier_source(
        self,
        bot_id: int,
        source_id: int,
        *,
        tenant_id: int | None = None,
    ) -> SupplierSourceResultStatus:
        try:
            async with self._sessions.begin() as session:
                bot = await _lock_bot(session, bot_id, tenant_id=tenant_id)
                if bot is None:
                    return SupplierSourceResultStatus.BOT_NOT_FOUND
                source = await session.scalar(
                    select(SupplierSource).where(
                        SupplierSource.id == source_id, SupplierSource.bot_id == bot_id
                    )
                )
                if source is None:
                    return SupplierSourceResultStatus.SOURCE_NOT_FOUND
                has_order = await session.scalar(
                    select(Order.id)
                    .where(Order.bot_id == bot_id, Order.source_id == source_id)
                    .limit(1)
                )
                has_purchase = await session.scalar(
                    select(SupplierPurchase.id)
                    .where(
                        SupplierPurchase.bot_id == bot_id,
                        SupplierPurchase.source_id == source_id,
                    )
                    .limit(1)
                )
                if has_order is not None or has_purchase is not None:
                    return SupplierSourceResultStatus.SOURCE_IN_USE
                await session.delete(source)
        except IntegrityError:
            return SupplierSourceResultStatus.SOURCE_IN_USE

        return SupplierSourceResultStatus.OK

    async def activate_bot(
        self, bot_id: int, *, tenant_id: int | None = None
    ) -> tuple[BotActivateStatus, BotConfigSnapshot | None]:
        async with self._sessions.begin() as session:
            bot = await _lock_bot(session, bot_id, tenant_id=tenant_id)
            if bot is None:
                return BotActivateStatus.NOT_FOUND, None

            setting = await session.get(BotSetting, bot_id)
            settings_state = _settings_state(bot, setting)
            if not (_is_token_ready(bot) and _is_branding_ready(settings_state)):
                return BotActivateStatus.SETUP_INCOMPLETE, None

            if not bot.webhook_secret:
                bot.webhook_secret = token_urlsafe(32)
            bot.status = "active"

        return BotActivateStatus.ACTIVATED, await self.get_bot_config(bot_id, tenant_id=tenant_id)

    async def ensure_webhook_secret(
        self, bot_id: int, *, tenant_id: int | None = None
    ) -> str | None:
        async with self._sessions.begin() as session:
            bot = await _lock_bot(session, bot_id, tenant_id=tenant_id)
            if bot is None:
                return None
            if not bot.webhook_secret:
                bot.webhook_secret = token_urlsafe(32)
            secret = bot.webhook_secret
        return secret

    async def list_active_runtime_bots(
        self, *, bot_id: int | None = None
    ) -> list[ActiveRuntimeBot]:
        stmt = (
            select(
                BotInstance, BotSetting, BotMenu.published_version, BotMenu.commands_synced_version
            )
            .outerjoin(BotSetting, BotSetting.bot_id == BotInstance.id)
            .outerjoin(BotMenu, BotMenu.bot_id == BotInstance.id)
            .where(
                BotInstance.status == "active",
                BotInstance.bot_token_encrypted.is_not(None),
            )
            .order_by(BotInstance.id)
        )
        if bot_id is not None:
            stmt = stmt.where(BotInstance.id == bot_id)
        async with self._sessions() as session:
            rows = (await session.execute(stmt)).all()
            return [_runtime_bot_from_row(*row) for row in rows if row[0].bot_token_encrypted]

    async def get_runtime_bot(
        self, bot_id: int, *, tenant_id: int | None = None, for_sync: bool = False
    ) -> ActiveRuntimeBot | None:
        stmt = (
            select(BotInstance, BotSetting)
            .outerjoin(BotSetting, BotSetting.bot_id == BotInstance.id)
            .where(*_bot_filters(bot_id, tenant_id))
        )
        if for_sync:
            stmt = stmt.outerjoin(BotMenu, BotMenu.bot_id == BotInstance.id).add_columns(
                BotMenu.published_version, BotMenu.commands_synced_version, BotMenu.published_config
            )
        async with self._sessions() as session:
            row = (await session.execute(stmt)).first()
            if row is None or (not for_sync and not row[0].bot_token_encrypted):
                return None
            return _runtime_bot_from_row(*row)

    async def list_pending_command_bots(self) -> list[tuple[int, int]]:
        stmt = (
            select(BotInstance.id, BotInstance.tenant_id)
            .join(BotMenu, BotMenu.bot_id == BotInstance.id)
            .where(
                BotInstance.status == "active",
                BotInstance.bot_token_encrypted.is_not(None),
                BotMenu.commands_synced_version.is_distinct_from(BotMenu.published_version),
            )
        )
        async with self._sessions() as session:
            return [(bot_id, tenant_id) for bot_id, tenant_id in await session.execute(stmt)]

    async def record_command_sync(self, target: ActiveRuntimeBot, *, success: bool) -> bool:
        if target.menu_version is None:
            return success
        async with self._sessions.begin() as session:
            bot = await _lock_bot(session, target.bot_id, tenant_id=target.tenant_id)
            if bot is None:
                return False
            menu = await session.get(BotMenu, target.bot_id, with_for_update=True)
            if menu is None:
                return False
            setting = await session.get(BotSetting, target.bot_id)
            current = (
                success
                and bot.status == "active"
                and bot.bot_token_encrypted == target.bot_token_encrypted
                and menu.published_version == target.menu_version
                and ("store" in (bot.enabled_modules or ())) == ("store" in target.enabled_modules)
                and (setting is None or setting.show_api_key_button) == target.show_api_key_button
            )
            if current:
                menu.commands_synced_version = target.menu_version
            elif menu.commands_synced_version == menu.published_version:
                # An older writer may have overwritten a newer worker's Telegram calls.
                menu.commands_synced_version = None
            return current

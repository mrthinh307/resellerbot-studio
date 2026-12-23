import html
import logging
import re
import unicodedata
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TYPE_CHECKING

from sqlalchemy import or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from resellerbot_studio.bot.keyboards import product_buy_keyboard
from resellerbot_studio.bot.localization import CATALOG_TEXT, catalog_price
from resellerbot_studio.config import load_usd_to_vnd_rate
from resellerbot_studio.db.bot_config import SupplierSourceResultStatus, _bot_filters, _lock_bot
from resellerbot_studio.db.models import (
    BotInstance,
    BotSetting,
    CatalogAdminAudit,
    CatalogCategory,
    CatalogProduct,
    SupplierSource,
    UserPreference,
)
from resellerbot_studio.security.secrets import SecretCipher
from resellerbot_studio.store.checkout import PURCHASE_SUPPORTED_PROVIDERS
from resellerbot_studio.suppliers.base import (
    ExternalSupplierProduct,
    SupplierAuthError,
    SupplierBalance,
    SupplierError,
)
from resellerbot_studio.suppliers.grouping import (
    CategoryGroupingConfig,
    CategoryGroupingRule,
    dump_grouping_config,
    match_grouping_rule,
    normalize_grouping_config,
    parse_grouping_config,
)
from resellerbot_studio.suppliers.pricing import calculate_reseller_price_vnd
from resellerbot_studio.suppliers.registry import (
    SupplierAdapterFactory,
    default_supplier_adapter_factory,
    detect_supplier_provider,
)

if TYPE_CHECKING:
    from resellerbot_studio.bot.runtime import BotRuntimeManager

logger = logging.getLogger(__name__)
_NUMERIC_CHAT_ID_RE = re.compile(r"^-?\d+$")
_SAMPLE_PRODUCT_LIMIT = 5


@dataclass(frozen=True)
class RestockEvent:
    product_id: int
    name_vi: str
    name_en: str
    category_name_vi: str
    category_name_en: str
    price_vnd: int
    previous_stock: int | None
    new_stock: int | None
    is_new: bool


@dataclass(frozen=True)
class SupplierSyncResult:
    source: SupplierSource
    created: int
    updated: int
    out_of_stock: int
    total_remote: int
    balance_vnd: int
    restock_events: list[RestockEvent]
    notifications_sent: int


@dataclass(frozen=True)
class GroupingBucketSummary:
    category_name_vi: str
    category_name_en: str
    matched_count: int
    is_fallback: bool
    sample_products: list[str]


@dataclass(frozen=True)
class GroupingPreviewResult:
    total_products: int
    locked_count: int
    unmatched_count: int
    buckets: list[GroupingBucketSummary]


@dataclass(frozen=True)
class GroupingApplyResult:
    source: SupplierSource
    moved_count: int
    locked_count: int
    categories_created: int
    buckets: list[GroupingBucketSummary]


def _resolve_notification_target(
    chat_id_or_username: str, topic_id: str, owner_telegram_id: int | None
) -> tuple[int | str, int | None] | None:
    raw_chat = chat_id_or_username.strip()
    if raw_chat:
        chat_id: int | str = int(raw_chat) if _NUMERIC_CHAT_ID_RE.fullmatch(raw_chat) else raw_chat
        raw_topic = topic_id.strip()
        thread_id = (
            int(raw_topic)
            if raw_topic and raw_topic.isascii() and raw_topic.isdecimal() and int(raw_topic) > 0
            else None
        )
        return chat_id, thread_id
    if owner_telegram_id is not None:
        return owner_telegram_id, None
    return None


def _format_restock_message(
    event: RestockEvent,
    *,
    language: str,
    base_currency: str,
    rate: int,
) -> str:
    labels = CATALOG_TEXT[language]
    product_name = " ".join((event.name_vi if language == "vi" else event.name_en).split())
    category_name = event.category_name_vi if language == "vi" else event.category_name_en
    icon = category_name.partition(" ")[0]
    if not (
        icon
        and unicodedata.category(icon[0]) == "So"
        and not any(character.isalnum() for character in icon)
    ):
        icon = ""
    elif not product_name.startswith(icon):
        product_name = f"{icon} {product_name}"

    if event.new_stock is None:
        added_stock = labels["unlimited"]
        current_stock = labels["unlimited"]
    else:
        added_count = (
            event.new_stock
            if event.previous_stock is None
            else max(0, event.new_stock - event.previous_stock)
        )
        added_stock = f"{added_count:,}".replace(",", ".")
        current_stock = f"{event.new_stock:,}".replace(",", ".")

    price = catalog_price(language, event.price_vnd, base_currency=base_currency, rate=rate)
    return (
        f"📦 <b>{html.escape(product_name[:120])}</b>\n"
        f"➕ {labels['added']}: {added_stock}\n"
        f"🔎 {labels['current_stock']}: {current_stock}\n"
        f"💰 {labels['price']}: {html.escape(price)}"
    )


async def _get_or_create_category(
    session: AsyncSession,
    bot_id: int,
    name_vi: str,
    name_en: str,
    cache: dict[tuple[str, str], CatalogCategory],
) -> tuple[CatalogCategory, bool]:
    key = (name_vi, name_en)
    cached = cache.get(key)
    if cached is not None:
        return cached, False

    category = await session.scalar(
        select(CatalogCategory)
        .where(
            CatalogCategory.bot_id == bot_id,
            or_(
                CatalogCategory.name_vi == name_vi,
                CatalogCategory.name_en == name_en,
            ),
        )
        .order_by(CatalogCategory.is_visible.desc(), CatalogCategory.id)
    )
    created = False
    if category is None:
        category = CatalogCategory(
            bot_id=bot_id,
            name_vi=name_vi,
            name_en=name_en,
            is_visible=True,
        )
        session.add(category)
        await session.flush()
        created = True
    cache[key] = category
    return category, created


def _resolve_remote_category_names(
    remote: ExternalSupplierProduct,
    grouping_config: CategoryGroupingConfig | None,
    default_fallback_vi: str,
    default_fallback_en: str,
) -> tuple[str, str]:
    # Tier 1: native supplier category
    if remote.category_name and remote.category_name.strip():
        native = remote.category_name.strip()[:120]
        return native, native
    # Tier 2: configured grouping rules
    if grouping_config is not None:
        matched = match_grouping_rule(remote.name, remote.product_type, grouping_config.rules)
        if matched is not None:
            return matched.category_name_vi[:120], matched.category_name_en[:120]
        return (
            grouping_config.fallback_category_vi[:120],
            grouping_config.fallback_category_en[:120],
        )
    # Tier 3: source fallback
    return default_fallback_vi[:120], default_fallback_en[:120]


def _match_product_rule(
    product: CatalogProduct, rules: tuple[CategoryGroupingRule, ...]
) -> CategoryGroupingRule | None:
    matched = match_grouping_rule(product.name_vi, product.external_product_type, rules)
    if matched is None and product.name_en and product.name_en != product.name_vi:
        matched = match_grouping_rule(product.name_en, product.external_product_type, rules)
    return matched


def _build_ordered_buckets(
    config: CategoryGroupingConfig,
    bucket_names: dict[tuple[str, str, bool], list[str]],
) -> list[GroupingBucketSummary]:
    ordered: list[GroupingBucketSummary] = []
    seen_keys: set[tuple[str, str, bool]] = set()
    for rule in config.rules:
        key = (rule.category_name_vi, rule.category_name_en, False)
        if key in seen_keys:
            continue
        names = bucket_names.get(key)
        if not names:
            continue
        seen_keys.add(key)
        ordered.append(
            GroupingBucketSummary(
                category_name_vi=rule.category_name_vi,
                category_name_en=rule.category_name_en,
                matched_count=len(names),
                is_fallback=False,
                sample_products=names[:_SAMPLE_PRODUCT_LIMIT],
            )
        )
    fb_key = (config.fallback_category_vi, config.fallback_category_en, True)
    fb_names = bucket_names.get(fb_key)
    if fb_names:
        ordered.append(
            GroupingBucketSummary(
                category_name_vi=config.fallback_category_vi,
                category_name_en=config.fallback_category_en,
                matched_count=len(fb_names),
                is_fallback=True,
                sample_products=fb_names[:_SAMPLE_PRODUCT_LIMIT],
            )
        )
    return ordered


async def ensure_detached_products_unconfigured(session: AsyncSession, bot_id: int) -> int:
    """Ensure any supplier product whose source was detached becomes unconfigured, never inventory."""
    result = await session.execute(
        update(CatalogProduct)
        .where(
            CatalogProduct.bot_id == bot_id,
            CatalogProduct.source_id.is_(None),
            CatalogProduct.fulfillment_mode == "supplier",
        )
        .values(fulfillment_mode="unconfigured")
        .execution_options(synchronize_session=False)
    )
    return int(result.rowcount or 0)


class SupplierSyncService:
    """Orchestrates supplier connection tests, catalog sync, grouping, and restock alerts."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        cipher: SecretCipher,
        *,
        adapter_factory: SupplierAdapterFactory = default_supplier_adapter_factory,
    ) -> None:
        self._sessions = session_factory
        self._cipher = cipher
        self._adapter_factory = adapter_factory

    async def detect_provider(self, api_url: str, api_key: str) -> tuple[str, SupplierBalance]:
        return await detect_supplier_provider(
            api_url,
            api_key,
            adapter_factory=self._adapter_factory,
        )

    async def _get_source(self, bot_id: int, source_id: int) -> SupplierSource | None:
        async with self._sessions() as session:
            return await session.scalar(
                select(SupplierSource).where(
                    SupplierSource.id == source_id, SupplierSource.bot_id == bot_id
                )
            )

    async def _mark_source_error(
        self, bot_id: int, source_id: int, *, tenant_id: int | None
    ) -> None:
        async with self._sessions.begin() as session:
            bot = await _lock_bot(session, bot_id, tenant_id=tenant_id)
            if bot is None:
                return
            source = await session.scalar(
                select(SupplierSource).where(
                    SupplierSource.id == source_id, SupplierSource.bot_id == bot_id
                )
            )
            if source is not None:
                source.status = "error"

    async def test_source(
        self, bot_id: int, source_id: int, *, tenant_id: int | None = None
    ) -> tuple[SupplierSourceResultStatus, SupplierSource | None]:
        async with self._sessions() as session:
            bot = await session.scalar(select(BotInstance).where(*_bot_filters(bot_id, tenant_id)))
            if bot is None:
                return SupplierSourceResultStatus.BOT_NOT_FOUND, None
            source = await session.scalar(
                select(SupplierSource).where(
                    SupplierSource.id == source_id, SupplierSource.bot_id == bot_id
                )
            )
            if source is None:
                return SupplierSourceResultStatus.SOURCE_NOT_FOUND, None
            provider_type = source.provider_type
            api_url = source.api_url
            encrypted_key = source.api_key_encrypted

        try:
            api_key = self._cipher.decrypt(encrypted_key)
        except ValueError:
            await self._mark_source_error(bot_id, source_id, tenant_id=tenant_id)
            raise SupplierAuthError("Stored supplier API key could not be decrypted.") from None

        resolved_provider = provider_type
        try:
            if provider_type == "auto":
                resolved_provider, balance = await self.detect_provider(api_url, api_key)
            else:
                adapter = self._adapter_factory(provider_type, api_url, api_key)
                balance = await adapter.test_connection()
        except SupplierAuthError:
            await self._mark_source_error(bot_id, source_id, tenant_id=tenant_id)
            raise
        except SupplierError as exc:
            if exc.code == "supplier_autodetect_failed":
                await self._mark_source_error(bot_id, source_id, tenant_id=tenant_id)
            raise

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
            source.provider_type = resolved_provider
            source.balance_vnd = balance.balance_vnd
            source.status = "connected"

        updated = await self._get_source(bot_id, source_id)
        if updated is None:
            return SupplierSourceResultStatus.SOURCE_NOT_FOUND, None
        return SupplierSourceResultStatus.OK, updated

    async def sync_source(
        self,
        bot_id: int,
        source_id: int,
        *,
        tenant_id: int | None = None,
        actor_user_id: int | None = None,
        notify_restock: bool = True,
        bot_runtime: "BotRuntimeManager | None" = None,
    ) -> tuple[SupplierSourceResultStatus, SupplierSyncResult | None]:
        async with self._sessions() as session:
            bot = await session.scalar(select(BotInstance).where(*_bot_filters(bot_id, tenant_id)))
            if bot is None:
                return SupplierSourceResultStatus.BOT_NOT_FOUND, None
            source = await session.scalar(
                select(SupplierSource).where(
                    SupplierSource.id == source_id, SupplierSource.bot_id == bot_id
                )
            )
            if source is None:
                return SupplierSourceResultStatus.SOURCE_NOT_FOUND, None
            provider_type = source.provider_type
            api_url = source.api_url
            encrypted_key = source.api_key_encrypted

        try:
            api_key = self._cipher.decrypt(encrypted_key)
        except ValueError:
            await self._mark_source_error(bot_id, source_id, tenant_id=tenant_id)
            raise SupplierAuthError("Stored supplier API key could not be decrypted.") from None

        resolved_provider = provider_type
        try:
            if provider_type == "auto":
                resolved_provider, balance = await self.detect_provider(api_url, api_key)
                adapter = self._adapter_factory(resolved_provider, api_url, api_key)
            else:
                adapter = self._adapter_factory(provider_type, api_url, api_key)
                balance = await adapter.fetch_balance()
            remote_products = await adapter.list_products()
        except SupplierAuthError:
            await self._mark_source_error(bot_id, source_id, tenant_id=tenant_id)
            raise
        except SupplierError as exc:
            if exc.code == "supplier_autodetect_failed":
                await self._mark_source_error(bot_id, source_id, tenant_id=tenant_id)
            raise

        created = 0
        updated = 0
        out_of_stock = 0
        restock_events: list[RestockEvent] = []
        now = datetime.now(UTC)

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

            setting = await session.get(BotSetting, bot_id)
            markup_percent = setting.markup_percent if setting is not None else None
            restock_enabled = bool(setting.restock_notifications) if setting is not None else False
            base_currency = setting.base_currency if setting is not None else "locale_default"
            chat_target = setting.chat_id_or_username if setting is not None else ""
            topic_id = setting.topic_id if setting is not None else ""
            bot_status = bot.status
            bot_token_encrypted = bot.bot_token_encrypted
            owner_telegram_id = bot.owner_telegram_id
            store_enabled = "store" in (bot.enabled_modules or [])

            grouping_config = parse_grouping_config(source.category_rules)
            default_fallback = source.name.strip()[:120] or "Supplier"
            category_cache: dict[tuple[str, str], CatalogCategory] = {}

            await ensure_detached_products_unconfigured(session, bot_id)

            existing_products = list(
                (
                    await session.scalars(
                        select(CatalogProduct).where(
                            CatalogProduct.bot_id == bot_id,
                            CatalogProduct.source_id == source_id,
                        )
                    )
                ).all()
            )
            by_external_id = {
                item.external_product_id: item
                for item in existing_products
                if item.external_product_id
            }

            seen_external_ids: set[str] = set()
            for remote in remote_products:
                if remote.external_id in seen_external_ids:
                    continue
                seen_external_ids.add(remote.external_id)

                target_vi, target_en = _resolve_remote_category_names(
                    remote, grouping_config, default_fallback, default_fallback
                )
                target_category, _ = await _get_or_create_category(
                    session, bot_id, target_vi, target_en, category_cache
                )

                computed_price = calculate_reseller_price_vnd(
                    remote.source_price_vnd, markup_percent
                )
                existing = by_external_id.get(remote.external_id)
                if existing is not None:
                    previous_stock = existing.stock_quantity
                    if not existing.category_locked:
                        existing.category_id = target_category.id
                    existing.external_product_type = remote.product_type[:32]
                    existing.purchase_requirements = remote.purchase_requirements
                    existing.source_price_vnd = remote.source_price_vnd
                    existing.stock_quantity = remote.stock_quantity
                    existing.fulfillment_mode = "supplier"
                    existing.last_synced_at = now
                    if existing.pricing_mode == "markup":
                        existing.price_vnd = computed_price
                    updated += 1
                    if remote.stock_quantity == 0:
                        out_of_stock += 1

                    if previous_stock == 0 and (
                        remote.stock_quantity is None or remote.stock_quantity > 0
                    ):
                        event_category = target_category
                        if existing.category_locked:
                            event_category = (
                                await session.get(CatalogCategory, existing.category_id)
                                or target_category
                            )
                        restock_events.append(
                            RestockEvent(
                                product_id=existing.id,
                                name_vi=existing.name_vi,
                                name_en=existing.name_en,
                                category_name_vi=event_category.name_vi,
                                category_name_en=event_category.name_en,
                                price_vnd=existing.price_vnd,
                                previous_stock=previous_stock,
                                new_stock=remote.stock_quantity,
                                is_new=False,
                            )
                        )
                else:
                    product = CatalogProduct(
                        bot_id=bot_id,
                        category_id=target_category.id,
                        source_id=source_id,
                        external_product_id=remote.external_id[:120],
                        external_product_type=remote.product_type[:32],
                        purchase_requirements=remote.purchase_requirements,
                        name_vi=remote.name[:120],
                        name_en=remote.name[:120],
                        description_vi=remote.description[:3000],
                        description_en=remote.description[:3000],
                        price_vnd=computed_price,
                        source_price_vnd=remote.source_price_vnd,
                        stock_quantity=remote.stock_quantity,
                        pricing_mode="markup",
                        fulfillment_mode="supplier",
                        sort_order=max(0, int(remote.sort_order)),
                        is_visible=True,
                        category_locked=False,
                        last_synced_at=now,
                    )
                    session.add(product)
                    await session.flush()
                    created += 1
                    if remote.stock_quantity == 0:
                        out_of_stock += 1

                    if remote.stock_quantity is None or remote.stock_quantity > 0:
                        restock_events.append(
                            RestockEvent(
                                product_id=product.id,
                                name_vi=product.name_vi,
                                name_en=product.name_en,
                                category_name_vi=target_category.name_vi,
                                category_name_en=target_category.name_en,
                                price_vnd=product.price_vnd,
                                previous_stock=None,
                                new_stock=remote.stock_quantity,
                                is_new=True,
                            )
                        )

            for existing in existing_products:
                if existing.external_product_id not in seen_external_ids:
                    existing.stock_quantity = 0
                    existing.last_synced_at = now
                    out_of_stock += 1

            source.provider_type = resolved_provider
            source.balance_vnd = balance.balance_vnd
            source.catalog_count = len(seen_external_ids)
            source.last_synced_at = now
            source.status = "connected"

            session.add(
                CatalogAdminAudit(
                    bot_id=bot_id,
                    actor_user_id=actor_user_id,
                    action="sync",
                    entity_type="supplier_source",
                    entity_id=source.id,
                )
            )

        notifications_sent = 0
        if (
            notify_restock
            and restock_events
            and bot_runtime is not None
            and bot_status == "active"
            and bot_token_encrypted
            and restock_enabled
        ):
            target = _resolve_notification_target(chat_target, topic_id, owner_telegram_id)
            if target is not None:
                target_chat_id, thread_id = target
                language_user_id = (
                    target_chat_id
                    if isinstance(target_chat_id, int) and target_chat_id > 0
                    else owner_telegram_id
                )
                language = "vi"
                if language_user_id is not None:
                    async with self._sessions() as session:
                        preferred_language = await session.scalar(
                            select(UserPreference.language).where(
                                UserPreference.bot_id == bot_id,
                                UserPreference.telegram_user_id == language_user_id,
                            )
                        )
                    if preferred_language in CATALOG_TEXT:
                        language = preferred_language
                can_buy_from_notification = (
                    store_enabled
                    and resolved_provider in PURCHASE_SUPPORTED_PROVIDERS
                    and isinstance(target_chat_id, int)
                    and target_chat_id > 0
                    and thread_id is None
                )
                try:
                    bot_client = await bot_runtime.get_bot_client(bot_id, bot_token_encrypted)
                    rate = load_usd_to_vnd_rate()
                    for event in restock_events:
                        message_text = _format_restock_message(
                            event,
                            language=language,
                            base_currency=base_currency,
                            rate=rate,
                        )
                        reply_markup = (
                            product_buy_keyboard(language, event.product_id)
                            if can_buy_from_notification
                            else None
                        )
                        try:
                            await bot_client.send_message(
                                chat_id=target_chat_id,
                                text=message_text,
                                message_thread_id=thread_id,
                                parse_mode="HTML",
                                reply_markup=reply_markup,
                            )
                            notifications_sent += 1
                        except Exception as error:
                            logger.warning(
                                "Failed to deliver restock item for bot %s source %s (%s).",
                                bot_id,
                                source_id,
                                type(error).__name__,
                            )
                except Exception as error:
                    logger.warning(
                        "Failed to deliver restock notification for bot %s source %s (%s).",
                        bot_id,
                        source_id,
                        type(error).__name__,
                    )

        refreshed_source = await self._get_source(bot_id, source_id)
        if refreshed_source is None:
            return SupplierSourceResultStatus.SOURCE_NOT_FOUND, None

        return SupplierSourceResultStatus.OK, SupplierSyncResult(
            source=refreshed_source,
            created=created,
            updated=updated,
            out_of_stock=out_of_stock,
            total_remote=len(seen_external_ids),
            balance_vnd=balance.balance_vnd,
            restock_events=restock_events,
            notifications_sent=notifications_sent,
        )

    async def preview_grouping(
        self,
        bot_id: int,
        source_id: int,
        config: CategoryGroupingConfig,
        *,
        tenant_id: int | None = None,
    ) -> tuple[SupplierSourceResultStatus, GroupingPreviewResult | None]:
        normalized = normalize_grouping_config(config)
        async with self._sessions() as session:
            bot = await session.scalar(select(BotInstance).where(*_bot_filters(bot_id, tenant_id)))
            if bot is None:
                return SupplierSourceResultStatus.BOT_NOT_FOUND, None
            source = await session.scalar(
                select(SupplierSource).where(
                    SupplierSource.id == source_id, SupplierSource.bot_id == bot_id
                )
            )
            if source is None:
                return SupplierSourceResultStatus.SOURCE_NOT_FOUND, None
            products = list(
                (
                    await session.scalars(
                        select(CatalogProduct)
                        .where(
                            CatalogProduct.bot_id == bot_id,
                            CatalogProduct.source_id == source_id,
                        )
                        .order_by(CatalogProduct.sort_order, CatalogProduct.id)
                    )
                ).all()
            )

        locked_count = 0
        unmatched_count = 0
        bucket_names: dict[tuple[str, str, bool], list[str]] = {}
        for product in products:
            if product.category_locked:
                locked_count += 1
                continue
            rule = _match_product_rule(product, normalized.rules)
            if rule is not None:
                key = (rule.category_name_vi, rule.category_name_en, False)
            else:
                key = (normalized.fallback_category_vi, normalized.fallback_category_en, True)
                unmatched_count += 1
            bucket_names.setdefault(key, []).append(product.name_vi or product.name_en)

        return SupplierSourceResultStatus.OK, GroupingPreviewResult(
            total_products=len(products),
            locked_count=locked_count,
            unmatched_count=unmatched_count,
            buckets=_build_ordered_buckets(normalized, bucket_names),
        )

    async def apply_grouping(
        self,
        bot_id: int,
        source_id: int,
        config: CategoryGroupingConfig,
        *,
        tenant_id: int | None = None,
        actor_user_id: int | None = None,
    ) -> tuple[SupplierSourceResultStatus, GroupingApplyResult | None]:
        normalized = normalize_grouping_config(config)
        moved_count = 0
        locked_count = 0
        categories_created = 0
        bucket_names: dict[tuple[str, str, bool], list[str]] = {}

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

            source.category_rules = dump_grouping_config(normalized)

            products = list(
                (
                    await session.scalars(
                        select(CatalogProduct)
                        .where(
                            CatalogProduct.bot_id == bot_id,
                            CatalogProduct.source_id == source_id,
                        )
                        .order_by(CatalogProduct.sort_order, CatalogProduct.id)
                    )
                ).all()
            )

            category_cache: dict[tuple[str, str], CatalogCategory] = {}
            for product in products:
                if product.category_locked:
                    locked_count += 1
                    continue
                rule = _match_product_rule(product, normalized.rules)
                if rule is not None:
                    target_vi = rule.category_name_vi
                    target_en = rule.category_name_en
                    is_fallback = False
                else:
                    target_vi = normalized.fallback_category_vi
                    target_en = normalized.fallback_category_en
                    is_fallback = True

                target_category, created_cat = await _get_or_create_category(
                    session, bot_id, target_vi, target_en, category_cache
                )
                if created_cat:
                    categories_created += 1

                if product.category_id != target_category.id:
                    product.category_id = target_category.id
                    moved_count += 1

                bucket_names.setdefault((target_vi, target_en, is_fallback), []).append(
                    product.name_vi or product.name_en
                )

            session.add(
                CatalogAdminAudit(
                    bot_id=bot_id,
                    actor_user_id=actor_user_id,
                    action="group",
                    entity_type="supplier_source",
                    entity_id=source.id,
                )
            )

        refreshed_source = await self._get_source(bot_id, source_id)
        if refreshed_source is None:
            return SupplierSourceResultStatus.SOURCE_NOT_FOUND, None

        return SupplierSourceResultStatus.OK, GroupingApplyResult(
            source=refreshed_source,
            moved_count=moved_count,
            locked_count=locked_count,
            categories_created=categories_created,
            buckets=_build_ordered_buckets(normalized, bucket_names),
        )

    async def list_auto_sync_targets(self, *, bot_id: int | None = None) -> list[tuple[int, int]]:
        stmt = (
            select(SupplierSource.bot_id, SupplierSource.id)
            .join(BotInstance, BotInstance.id == SupplierSource.bot_id)
            .outerjoin(BotSetting, BotSetting.bot_id == BotInstance.id)
            .where(
                BotInstance.status == "active",
                SupplierSource.status == "connected",
                SupplierSource.provider_type.in_(("canboso_v2", "internal_source_v1")),
                or_(BotSetting.bot_id.is_(None), BotSetting.auto_sync_catalog.is_(True)),
            )
            .order_by(SupplierSource.bot_id, SupplierSource.id)
        )
        if bot_id is not None:
            stmt = stmt.where(BotInstance.id == bot_id)
        async with self._sessions() as session:
            rows = (await session.execute(stmt)).all()
            return [
                (int(target_bot_id), int(target_source_id))
                for target_bot_id, target_source_id in rows
            ]

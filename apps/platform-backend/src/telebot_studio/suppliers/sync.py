import logging
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TYPE_CHECKING

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from telebot_studio.db.bot_config import SupplierSourceResultStatus, _bot_filters, _lock_bot
from telebot_studio.db.models import (
    BotInstance,
    BotSetting,
    CatalogAdminAudit,
    CatalogCategory,
    CatalogProduct,
    SupplierSource,
)
from telebot_studio.security.secrets import SecretCipher
from telebot_studio.suppliers.base import SupplierAuthError
from telebot_studio.suppliers.pricing import calculate_reseller_price_vnd
from telebot_studio.suppliers.registry import (
    SupplierAdapterFactory,
    default_supplier_adapter_factory,
)

if TYPE_CHECKING:
    from telebot_studio.bot.runtime import BotRuntimeManager

logger = logging.getLogger(__name__)
_NUMERIC_CHAT_ID_RE = re.compile(r"^-?\d+$")
_MAX_NOTIFICATION_CHARS = 3800


@dataclass(frozen=True)
class RestockEvent:
    product_id: int
    name_vi: str
    name_en: str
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


def _format_restock_message(shop_name: str, source_name: str, events: list[RestockEvent]) -> str:
    header = f"🔔 {shop_name} — Cập nhật kho ({source_name})\n"
    lines: list[str] = []
    remaining = 0
    for index, event in enumerate(events):
        tag = "🆕 Mới" if event.is_new else "♻️ Nhập kho"
        stock_label = "Sẵn hàng" if event.new_stock is None else f"Còn {event.new_stock}"
        price_label = f"{event.price_vnd:,}".replace(",", ".") + " VND"
        line = f"• {tag}: {event.name_vi} — {price_label} ({stock_label})"
        candidate = header + "\n".join([*lines, line])
        if len(candidate) > _MAX_NOTIFICATION_CHARS - 40:
            remaining = len(events) - index
            break
        lines.append(line)

    body = header + "\n".join(lines)
    if remaining > 0:
        body = f"{body}\n... (+{remaining} sản phẩm khác)"
    return body[:_MAX_NOTIFICATION_CHARS]


class SupplierSyncService:
    """Orchestrates supplier connection tests, catalog sync, and restock notifications."""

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

        adapter = self._adapter_factory(provider_type, api_url, api_key)
        try:
            balance = await adapter.test_connection()
        except SupplierAuthError:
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

        adapter = self._adapter_factory(provider_type, api_url, api_key)
        try:
            balance = await adapter.fetch_balance()
            remote_products = await adapter.list_products()
        except SupplierAuthError:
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
            chat_target = setting.chat_id_or_username if setting is not None else ""
            topic_id = setting.topic_id if setting is not None else ""
            shop_name = (setting.shop_name.strip() if setting is not None else "") or bot.name
            source_name = source.name
            bot_status = bot.status
            bot_token_encrypted = bot.bot_token_encrypted
            owner_telegram_id = bot.owner_telegram_id

            category_name_target = source.name.strip()[:120] or "Supplier"
            category = await session.scalar(
                select(CatalogCategory)
                .where(
                    CatalogCategory.bot_id == bot_id,
                    or_(
                        CatalogCategory.name_vi == category_name_target,
                        CatalogCategory.name_en == category_name_target,
                    ),
                )
                .order_by(CatalogCategory.is_visible.desc(), CatalogCategory.id)
            )
            if category is None:
                category = CatalogCategory(
                    bot_id=bot_id,
                    name_vi=category_name_target,
                    name_en=category_name_target,
                    is_visible=True,
                )
                session.add(category)
                await session.flush()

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

                computed_price = calculate_reseller_price_vnd(
                    remote.source_price_vnd, markup_percent
                )
                existing = by_external_id.get(remote.external_id)
                if existing is not None:
                    previous_stock = existing.stock_quantity
                    existing.external_product_type = remote.product_type[:32]
                    existing.purchase_requirements = remote.purchase_requirements
                    existing.source_price_vnd = remote.source_price_vnd
                    existing.stock_quantity = remote.stock_quantity
                    existing.last_synced_at = now
                    if existing.pricing_mode == "markup":
                        existing.price_vnd = computed_price
                    updated += 1

                    if previous_stock == 0 and (
                        remote.stock_quantity is None or remote.stock_quantity > 0
                    ):
                        restock_events.append(
                            RestockEvent(
                                product_id=existing.id,
                                name_vi=existing.name_vi,
                                name_en=existing.name_en,
                                price_vnd=existing.price_vnd,
                                previous_stock=previous_stock,
                                new_stock=remote.stock_quantity,
                                is_new=False,
                            )
                        )
                else:
                    product = CatalogProduct(
                        bot_id=bot_id,
                        category_id=category.id,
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
                        is_visible=True,
                        last_synced_at=now,
                    )
                    session.add(product)
                    await session.flush()
                    created += 1

                    if remote.stock_quantity is None or remote.stock_quantity > 0:
                        restock_events.append(
                            RestockEvent(
                                product_id=product.id,
                                name_vi=product.name_vi,
                                name_en=product.name_en,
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
                message_text = _format_restock_message(shop_name, source_name, restock_events)
                try:
                    bot_client = await bot_runtime.get_bot_client(bot_id, bot_token_encrypted)
                    await bot_client.send_message(
                        chat_id=target_chat_id,
                        text=message_text,
                        message_thread_id=thread_id,
                    )
                    notifications_sent = 1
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

    async def list_auto_sync_targets(self, *, bot_id: int | None = None) -> list[tuple[int, int]]:
        stmt = (
            select(SupplierSource.bot_id, SupplierSource.id)
            .join(BotInstance, BotInstance.id == SupplierSource.bot_id)
            .where(
                BotInstance.status == "active",
                SupplierSource.status == "connected",
                SupplierSource.provider_type == "canboso_v2",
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

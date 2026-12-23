from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from resellerbot_studio.db.models import BotInstance, Order
from resellerbot_studio.security.secrets import SecretCipher
from resellerbot_studio.store.scope import StoreScope


@dataclass(frozen=True)
class CustomerOrderView:
    """Customer-safe order projection without cost, profit, supplier IDs, or secrets."""

    order_code: str
    product_name_vi: str
    product_name_en: str
    fulfillment_mode: str
    quantity: int
    unit_price_vnd: int
    total_vnd: int
    exchange_rate: int
    base_currency: str
    display_currency: str
    display_amount: str
    payment_channel: str
    locale: str
    status: str
    delivery_status: str
    created_at: datetime
    completed_at: datetime | None
    refunded_at: datetime | None


@dataclass(frozen=True)
class CustomerOrderDetailView(CustomerOrderView):
    """Customer-safe order detail; decrypts delivery only for the owner when completed."""

    delivery_text: str | None
    error_code: str | None


def _view_from_order(order: Order) -> CustomerOrderView:
    return CustomerOrderView(
        order_code=order.order_code,
        product_name_vi=order.product_name_vi,
        product_name_en=order.product_name_en,
        fulfillment_mode=order.fulfillment_mode,
        quantity=order.quantity,
        unit_price_vnd=order.unit_price_vnd,
        total_vnd=order.total_vnd,
        exchange_rate=order.exchange_rate,
        base_currency=order.base_currency,
        display_currency=order.display_currency,
        display_amount=order.display_amount,
        payment_channel=order.payment_channel,
        locale=order.locale,
        status=order.status,
        delivery_status=order.delivery_status,
        created_at=order.created_at,
        completed_at=order.completed_at,
        refunded_at=order.refunded_at,
    )


async def list_customer_orders(
    session_factory: async_sessionmaker[AsyncSession],
    scope: StoreScope,
    user_id: int,
    *,
    limit: int = 10,
    offset: int = 0,
) -> tuple[list[CustomerOrderView], int]:
    """List customer-safe order summaries scoped strictly to (tenant_id, bot_id, user_id)."""
    safe_limit = max(1, min(100, int(limit)))
    safe_offset = max(0, int(offset))

    async with session_factory() as session:
        bot = await session.scalar(
            select(BotInstance.id).where(
                BotInstance.id == scope.bot_id,
                BotInstance.tenant_id == scope.tenant_id,
            )
        )
        if bot is None:
            return [], 0

        filters = (
            Order.bot_id == scope.bot_id,
            Order.telegram_user_id == user_id,
        )
        total = int(await session.scalar(select(func.count(Order.id)).where(*filters)) or 0)
        rows = list(
            (
                await session.scalars(
                    select(Order)
                    .where(*filters)
                    .order_by(Order.created_at.desc(), Order.id.desc())
                    .limit(safe_limit)
                    .offset(safe_offset)
                )
            ).all()
        )
        return [_view_from_order(order) for order in rows], total


async def get_customer_order(
    session_factory: async_sessionmaker[AsyncSession],
    cipher: SecretCipher,
    scope: StoreScope,
    user_id: int,
    order_code: str,
) -> CustomerOrderDetailView | None:
    """Fetch a single customer order strictly matching (tenant_id, bot_id, user_id, order_code)."""
    clean_code = order_code.strip() if isinstance(order_code, str) else ""
    if not clean_code:
        return None

    async with session_factory() as session:
        bot = await session.scalar(
            select(BotInstance.id).where(
                BotInstance.id == scope.bot_id,
                BotInstance.tenant_id == scope.tenant_id,
            )
        )
        if bot is None:
            return None

        order = await session.scalar(
            select(Order).where(
                Order.bot_id == scope.bot_id,
                Order.telegram_user_id == user_id,
                Order.order_code == clean_code,
            )
        )
        if order is None:
            return None

        delivery_text: str | None = None
        if order.status == "completed" and order.delivery_encrypted:
            delivery_text = cipher.decrypt(order.delivery_encrypted)

        return CustomerOrderDetailView(
            order_code=order.order_code,
            product_name_vi=order.product_name_vi,
            product_name_en=order.product_name_en,
            fulfillment_mode=order.fulfillment_mode,
            quantity=order.quantity,
            unit_price_vnd=order.unit_price_vnd,
            total_vnd=order.total_vnd,
            exchange_rate=order.exchange_rate,
            base_currency=order.base_currency,
            display_currency=order.display_currency,
            display_amount=order.display_amount,
            payment_channel=order.payment_channel,
            locale=order.locale,
            status=order.status,
            delivery_status=order.delivery_status,
            created_at=order.created_at,
            completed_at=order.completed_at,
            refunded_at=order.refunded_at,
            delivery_text=delivery_text,
            error_code=order.error_code,
        )


__all__ = [
    "CustomerOrderDetailView",
    "CustomerOrderView",
    "get_customer_order",
    "list_customer_orders",
]

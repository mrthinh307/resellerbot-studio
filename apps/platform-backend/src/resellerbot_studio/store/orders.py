from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from resellerbot_studio.db.orders import (
    CustomerOrderDetailView,
    CustomerOrderView,
    get_customer_order,
    list_customer_orders,
)
from resellerbot_studio.security.secrets import SecretCipher
from resellerbot_studio.store.scope import StoreScope


class CustomerOrderService:
    """Facade for customer-safe order history and delivery retrieval."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        cipher: SecretCipher,
    ) -> None:
        self._sessions = session_factory
        self._cipher = cipher

    async def list_orders(
        self,
        scope: StoreScope,
        user_id: int,
        *,
        limit: int = 10,
        offset: int = 0,
    ) -> tuple[list[CustomerOrderView], int]:
        return await list_customer_orders(
            self._sessions, scope, user_id, limit=limit, offset=offset
        )

    async def get_order(
        self,
        scope: StoreScope,
        user_id: int,
        order_code: str,
    ) -> CustomerOrderDetailView | None:
        return await get_customer_order(self._sessions, self._cipher, scope, user_id, order_code)


__all__ = [
    "CustomerOrderDetailView",
    "CustomerOrderService",
    "CustomerOrderView",
]

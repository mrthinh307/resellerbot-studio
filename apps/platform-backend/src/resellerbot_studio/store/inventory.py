from collections.abc import Sequence

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from resellerbot_studio.db.inventory import (
    MAX_BATCH_BYTES,
    MAX_IMPORT_LINES,
    MAX_LINE_BYTES,
    ImportResult,
    InventoryBatchSummary,
    InventoryError,
    InventoryInsufficientError,
    InventoryModeError,
    InventorySummaryRow,
    InventoryValidationError,
    available_count,
    derive_inventory_hmac_key,
    get_inventory_summary,
    import_items,
)
from resellerbot_studio.security.secrets import SecretCipher
from resellerbot_studio.store.scope import StoreScope


class InventoryService:
    """Facade for encrypted inventory bulk imports and plaintext-free stock summaries."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        cipher: SecretCipher,
        hmac_secret: str,
    ) -> None:
        self._sessions = session_factory
        self._cipher = cipher
        self._derived_hmac_key = derive_inventory_hmac_key(hmac_secret)

    async def import_items(
        self,
        scope: StoreScope,
        *,
        product_id: int,
        lines: Sequence[str],
        unit_cost_vnd: int,
        batch_key: str,
    ) -> ImportResult:
        return await import_items(
            self._sessions,
            self._cipher,
            self._derived_hmac_key,
            scope,
            product_id=product_id,
            lines=lines,
            unit_cost_vnd=unit_cost_vnd,
            batch_key=batch_key,
        )

    async def get_summary(
        self,
        scope: StoreScope,
        *,
        product_id: int | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[InventorySummaryRow], int]:
        async with self._sessions() as session:
            return await get_inventory_summary(
                session, scope, product_id=product_id, limit=limit, offset=offset
            )

    async def available_count(self, scope: StoreScope, product_id: int) -> int:
        async with self._sessions() as session:
            return await available_count(session, scope.bot_id, product_id)


__all__ = [
    "MAX_BATCH_BYTES",
    "MAX_IMPORT_LINES",
    "MAX_LINE_BYTES",
    "ImportResult",
    "InventoryBatchSummary",
    "InventoryError",
    "InventoryInsufficientError",
    "InventoryModeError",
    "InventoryService",
    "InventorySummaryRow",
    "InventoryValidationError",
]

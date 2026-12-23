from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from resellerbot_studio.db.models import WalletTransaction
from resellerbot_studio.db.store_audit import record_store_audit
from resellerbot_studio.db.wallets import (
    CustomerWalletRow,
    LedgerReceipt,
    WalletSnapshot,
    WalletValidationError,
    get_balance,
    get_or_create_wallet,
    get_wallet,
    list_customers_with_wallets,
    list_entries,
    post_entry,
    reconcile_wallet_ledger,
)
from resellerbot_studio.store.scope import StoreScope


class WalletService:
    """Transactional facade for per-bot wallet reads, lazy creation, and audited adjustments."""

    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._sessions = session_factory

    async def get_or_create_wallet(
        self, scope: StoreScope, telegram_user_id: int
    ) -> WalletSnapshot:
        async with self._sessions.begin() as session:
            wallet = await get_or_create_wallet(session, scope, telegram_user_id)
            return WalletSnapshot(
                bot_id=wallet.bot_id,
                telegram_user_id=wallet.telegram_user_id,
                balance_vnd=wallet.balance_vnd,
                deposit_code=wallet.deposit_code,
                last_entry_seq=wallet.last_entry_seq,
                updated_at=wallet.updated_at,
            )

    async def get_balance(self, scope: StoreScope, telegram_user_id: int) -> int:
        async with self._sessions() as session:
            return await get_balance(session, scope, telegram_user_id)

    async def get_wallet(self, scope: StoreScope, telegram_user_id: int) -> WalletSnapshot | None:
        async with self._sessions() as session:
            return await get_wallet(session, scope, telegram_user_id)

    async def list_entries(
        self,
        scope: StoreScope,
        telegram_user_id: int,
        *,
        limit: int = 20,
        offset: int = 0,
    ) -> tuple[list[WalletTransaction], int]:
        async with self._sessions() as session:
            return await list_entries(session, scope, telegram_user_id, limit=limit, offset=offset)

    async def list_customers(
        self,
        scope: StoreScope,
        *,
        search: str | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> tuple[list[CustomerWalletRow], int]:
        async with self._sessions() as session:
            return await list_customers_with_wallets(
                session, scope, search=search, limit=limit, offset=offset
            )

    async def adjust_balance(
        self,
        scope: StoreScope,
        telegram_user_id: int,
        *,
        delta_vnd: int,
        idempotency_key: str,
        reason: str,
        ref_id: str | None = None,
    ) -> LedgerReceipt:
        clean_reason = reason.strip() if isinstance(reason, str) else ""
        if not clean_reason:
            raise WalletValidationError("reason_required", "Adjustment reason is required.")
        effective_ref_id = ref_id if ref_id is not None else idempotency_key
        async with self._sessions.begin() as session:
            receipt = await post_entry(
                session,
                scope,
                telegram_user_id,
                kind="adjustment",
                delta_vnd=delta_vnd,
                idempotency_key=idempotency_key,
                ref_type="admin_adjustment",
                ref_id=effective_ref_id,
                actor_kind=scope.actor_kind,
                actor_id=scope.actor_id,
                reason=clean_reason,
            )
            if not receipt.replayed:
                await record_store_audit(
                    session,
                    scope,
                    action="wallet_adjusted",
                    entity_type="wallet",
                    entity_id=str(telegram_user_id),
                    reason_code=clean_reason[:64],
                    delta_vnd=delta_vnd,
                )
            return receipt

    async def reconcile_ledger(
        self, scope: StoreScope, telegram_user_id: int | None = None
    ) -> list[dict[str, object]]:
        async with self._sessions() as session:
            return await reconcile_wallet_ledger(session, scope, telegram_user_id)

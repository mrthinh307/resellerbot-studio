from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from resellerbot_studio.config import load_usd_to_vnd_rate
from resellerbot_studio.db.banking import ensure_utc
from resellerbot_studio.db.checkout import CheckoutError, confirm_wallet_purchase
from resellerbot_studio.db.models import CheckoutSession, WalletTopup
from resellerbot_studio.db.store_jobs import JobClaim, JobOutcome, enqueue
from resellerbot_studio.security.secrets import SecretCipher
from resellerbot_studio.store.fulfillment import complete_order_in_session, fulfill_inventory_order
from resellerbot_studio.store.notifications import (
    TelegramSender,
    deliver_order_telegram,
    notify_customer_event,
    notify_owner_event,
)
from resellerbot_studio.store.refunds import refund_order_in_session
from resellerbot_studio.store.scope import StoreScope
from resellerbot_studio.store.supplier_orders import SupplierOrderCoordinator
from resellerbot_studio.store.worker import StoreJobWorker
from resellerbot_studio.suppliers.base import PurchaseResult
from resellerbot_studio.suppliers.registry import (
    SupplierAdapterFactory,
    default_supplier_adapter_factory,
)


def _parse_order_id(ref_id: str) -> int | None:
    cleaned = ref_id.strip()
    if cleaned.isascii() and cleaned.isdecimal():
        value = int(cleaned)
        return value if value > 0 else None
    return None


def register_store_job_handlers(
    worker: StoreJobWorker,
    session_factory: async_sessionmaker[AsyncSession],
    cipher: SecretCipher,
    *,
    telegram_sender: TelegramSender | None = None,
    supplier_adapter_factory: SupplierAdapterFactory | None = None,
) -> None:
    """Register all 8 durable Store job handlers on a StoreJobWorker instance."""
    coordinator = SupplierOrderCoordinator(
        session_factory,
        cipher,
        adapter_factory=supplier_adapter_factory or default_supplier_adapter_factory,
    )

    async def _on_fulfilled(
        session: AsyncSession,
        scope: StoreScope,
        order_id: int,
        result: PurchaseResult,
        now: datetime,
    ) -> None:
        await complete_order_in_session(
            session,
            scope,
            order_id=order_id,
            delivered_items=result.delivered_items or None,
            actual_cost_vnd=result.actual_cost_vnd,
            evidence_code=result.external_order_code,
            cipher=cipher,
            now=now,
        )

    async def _on_rejected(
        session: AsyncSession,
        scope: StoreScope,
        order_id: int,
        error_code: str,
        now: datetime,
    ) -> None:
        await refund_order_in_session(
            session,
            scope,
            order_id=order_id,
            actor_kind="worker",
            actor_id=scope.actor_id,
            reason=error_code,
            idempotency_key=f"supplier_reject:{order_id}",
            allow_unresolved_override=True,
            now=now,
        )

    async def _handle_supplier_purchase(scope: StoreScope, claim: JobClaim) -> JobOutcome:
        order_id = _parse_order_id(claim.ref_id)
        if order_id is None:
            return JobOutcome(status="cancelled", error_code="invalid_job_ref")
        return await coordinator.execute_supplier_purchase(
            scope,
            order_id,
            on_fulfilled=_on_fulfilled,
            on_rejected=_on_rejected,
        )

    async def _handle_supplier_reconcile(scope: StoreScope, claim: JobClaim) -> JobOutcome:
        order_id = _parse_order_id(claim.ref_id)
        if order_id is None:
            return JobOutcome(status="cancelled", error_code="invalid_job_ref")
        return await coordinator.reconcile_supplier_purchase(
            scope,
            order_id,
            on_rejected=_on_rejected,
        )

    async def _handle_inventory_deliver(scope: StoreScope, claim: JobClaim) -> JobOutcome:
        order_id = _parse_order_id(claim.ref_id)
        if order_id is None:
            return JobOutcome(status="cancelled", error_code="invalid_job_ref")
        return await fulfill_inventory_order(session_factory, cipher, scope, order_id)

    async def _handle_telegram_deliver(scope: StoreScope, claim: JobClaim) -> JobOutcome:
        if telegram_sender is None:
            return JobOutcome(status="needs_attention", error_code="missing_telegram_sender")
        order_id = _parse_order_id(claim.ref_id)
        if order_id is None:
            return JobOutcome(status="cancelled", error_code="invalid_job_ref")
        return await deliver_order_telegram(
            session_factory, cipher, telegram_sender, scope, order_id
        )

    async def _handle_notify_customer(scope: StoreScope, claim: JobClaim) -> JobOutcome:
        if telegram_sender is None:
            return JobOutcome(status="needs_attention", error_code="missing_telegram_sender")
        return await notify_customer_event(session_factory, telegram_sender, scope, claim.ref_id)

    async def _handle_notify_owner(scope: StoreScope, claim: JobClaim) -> JobOutcome:
        if telegram_sender is None:
            return JobOutcome(status="needs_attention", error_code="missing_telegram_sender")
        return await notify_owner_event(
            session_factory,
            telegram_sender,
            scope,
            claim.ref_id,
            dedup_key=claim.dedup_key,
        )

    async def _handle_checkout_auto_pay(scope: StoreScope, claim: JobClaim) -> JobOutcome:
        parts = claim.ref_id.strip().split(":")
        if len(parts) != 2:
            return JobOutcome(status="cancelled", error_code="invalid_job_ref")
        topup_id = _parse_order_id(parts[0])
        event_id = _parse_order_id(parts[1])
        if topup_id is None or event_id is None:
            return JobOutcome(status="cancelled", error_code="invalid_job_ref")

        async with session_factory() as session:
            topup = await session.scalar(
                select(WalletTopup).where(
                    WalletTopup.bot_id == scope.bot_id,
                    WalletTopup.id == topup_id,
                )
            )
        if topup is None or not topup.request_key.startswith("paynow:"):
            return JobOutcome(status="cancelled", error_code="topup_not_found")

        confirmation_id = topup.request_key.removeprefix("paynow:")
        user_id = int(topup.telegram_user_id)
        try:
            rate = load_usd_to_vnd_rate()
        except SystemExit:
            rate = 25_000

        customer_scope = StoreScope(
            bot_id=scope.bot_id,
            tenant_id=scope.tenant_id,
            actor_kind="customer",
            actor_id=str(user_id),
        )
        try:
            receipt = await confirm_wallet_purchase(
                session_factory,
                cipher,
                customer_scope,
                user_id,
                confirmation_id=confirmation_id,
                usd_to_vnd_rate=rate,
            )
        except CheckoutError as exc:
            async with session_factory.begin() as session:
                await enqueue(
                    session,
                    scope,
                    kind="telegram_notify_customer",
                    ref_id=f"paynow_fallback:{event_id}:{exc.code}",
                    dedup_key=f"notify:paynow:{topup_id}",
                )
            return JobOutcome(status="completed")

        notify_ref = (
            f"deposit:{event_id}"
            if receipt.replayed
            else f"paynow_ok:{receipt.order_id}:{event_id}"
        )
        async with session_factory.begin() as session:
            await enqueue(
                session,
                scope,
                kind="telegram_notify_customer",
                ref_id=notify_ref,
                dedup_key=f"notify:paynow:{topup_id}",
            )
        return JobOutcome(status="completed")

    async def _handle_topup_expire(scope: StoreScope, claim: JobClaim) -> JobOutcome:
        topup_id = _parse_order_id(claim.ref_id)
        if topup_id is None:
            return JobOutcome(status="cancelled", error_code="invalid_job_ref")
        now = datetime.now(UTC)
        async with session_factory.begin() as session:
            topup = await session.scalar(
                select(WalletTopup)
                .where(
                    WalletTopup.bot_id == scope.bot_id,
                    WalletTopup.id == topup_id,
                )
                .with_for_update()
            )
            if topup is None:
                return JobOutcome(status="cancelled", error_code="topup_not_found")
            if topup.status != "pending":
                return JobOutcome(status="completed")
            expires_at = ensure_utc(topup.expires_at)
            if expires_at > now:
                return JobOutcome(
                    status="retry",
                    error_code="not_yet_expired",
                    retry_after_seconds=max(1.0, (expires_at - now).total_seconds()),
                )
            if topup.request_key.startswith("paynow:"):
                confirmation_id = topup.request_key.removeprefix("paynow:")
                cs = await session.scalar(
                    select(CheckoutSession).where(
                        CheckoutSession.bot_id == scope.bot_id,
                        CheckoutSession.confirmation_id == confirmation_id,
                        CheckoutSession.telegram_user_id == topup.telegram_user_id,
                    )
                )
                if cs is not None and cs.status in {"confirmed", "cancelled"}:
                    topup.status = "cancelled"
                    return JobOutcome(status="completed")
                if cs is not None and cs.status == "draft":
                    cs.status = "expired"
                    cs.updated_at = now
            topup.status = "expired"
            await enqueue(
                session,
                scope,
                kind="telegram_notify_customer",
                ref_id=f"topup_expired:{topup.id}",
                dedup_key=f"notify:topup_expired:{topup.id}",
                available_at=now,
            )
        return JobOutcome(status="completed")

    worker.register_handler("supplier_purchase", _handle_supplier_purchase)
    worker.register_handler("supplier_reconcile", _handle_supplier_reconcile)
    worker.register_handler("inventory_deliver", _handle_inventory_deliver)
    worker.register_handler("telegram_deliver", _handle_telegram_deliver)
    worker.register_handler("telegram_notify_customer", _handle_notify_customer)
    worker.register_handler("telegram_notify_owner", _handle_notify_owner)
    worker.register_handler("checkout_auto_pay", _handle_checkout_auto_pay)
    worker.register_handler("topup_expire", _handle_topup_expire)


__all__ = ["register_store_job_handlers"]

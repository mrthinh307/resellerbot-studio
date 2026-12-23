from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from resellerbot_studio.db.inventory import release_reserved_items
from resellerbot_studio.db.models import Order, SupplierPurchase, WalletTransaction
from resellerbot_studio.db.store_audit import record_store_audit
from resellerbot_studio.db.store_jobs import cancel_jobs_for_ref, enqueue
from resellerbot_studio.db.wallets import WalletError, lock_bot_for_store, post_entry
from resellerbot_studio.store.scope import ActorKind, StoreScope

_CANCELLABLE_JOB_KINDS = (
    "telegram_deliver",
    "inventory_deliver",
    "supplier_purchase",
    "supplier_reconcile",
)


class FulfillmentError(Exception):
    """Base error for store fulfillment and refund operations."""

    def __init__(self, code: str, message: str | None = None) -> None:
        self.code = code
        super().__init__(message or code)


class FulfillmentConflictError(FulfillmentError):
    """Raised when an order state or optimistic version prevents the operation."""

    def __init__(self, code: str = "order_state_conflict", message: str | None = None) -> None:
        super().__init__(code, message)


class FulfillmentNotFoundError(FulfillmentError):
    """Raised when an order does not exist inside the current bot scope."""

    def __init__(self, code: str = "order_not_found", message: str | None = None) -> None:
        super().__init__(code, message)


class FulfillmentValidationError(FulfillmentError):
    """Raised when fulfillment or refund parameters fail validation."""

    def __init__(self, code: str = "invalid_fulfillment", message: str | None = None) -> None:
        super().__init__(code, message)


@dataclass(frozen=True)
class RefundReceipt:
    order_id: int
    order_code: str
    status: str
    refunded_vnd: int
    transaction_id: int | None
    recovered_cost_vnd: int
    version: int
    replayed: bool


def _utc_now(value: datetime | None = None) -> datetime:
    if value is None:
        return datetime.now(UTC)
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _clean_text(value: object, name: str, max_len: int, *, allow_empty: bool = False) -> str:
    if not isinstance(value, str):
        raise FulfillmentValidationError(message=f"{name} must be a string.")
    cleaned = value.strip()
    if not allow_empty and not cleaned:
        raise FulfillmentValidationError(message=f"{name} must not be blank.")
    if len(cleaned) > max_len:
        raise FulfillmentValidationError(message=f"{name} must be at most {max_len} characters.")
    return cleaned


async def refund_order_in_session(
    session: AsyncSession,
    scope: StoreScope,
    *,
    order_id: int,
    actor_kind: ActorKind,
    actor_id: str | None,
    reason: str,
    idempotency_key: str,
    expected_version: int | None = None,
    recover_cost: bool = False,
    allow_unresolved_override: bool = False,
    now: datetime | None = None,
) -> RefundReceipt:
    """Atomically refund an order inside the caller's transaction (never commits)."""
    clean_idem = _clean_text(idempotency_key, "idempotency_key", 128)
    clean_reason = _clean_text(reason, "reason", 255, allow_empty=True)
    del clean_idem  # Order refunds are keyed deterministically by order:refund:<order_id>.
    current_time = _utc_now(now)

    try:
        await lock_bot_for_store(session, scope)
    except WalletError as exc:
        raise FulfillmentNotFoundError(exc.code, str(exc)) from None

    order = await session.scalar(
        select(Order).where(Order.bot_id == scope.bot_id, Order.id == order_id).with_for_update()
    )
    if order is None:
        raise FulfillmentNotFoundError()

    if order.status == "refunded":
        existing_tx_id = await session.scalar(
            select(WalletTransaction.id).where(
                WalletTransaction.bot_id == scope.bot_id,
                WalletTransaction.kind == "refund",
                WalletTransaction.ref_type == "order",
                WalletTransaction.ref_id == str(order.id),
            )
        )
        return RefundReceipt(
            order_id=int(order.id),
            order_code=order.order_code,
            status=order.status,
            refunded_vnd=int(order.total_vnd),
            transaction_id=int(existing_tx_id) if existing_tx_id is not None else None,
            recovered_cost_vnd=int(order.recovered_cost_vnd),
            version=int(order.version),
            replayed=True,
        )

    if expected_version is not None and order.version != expected_version:
        raise FulfillmentConflictError("order_state_conflict", "Order version does not match.")

    purchase = await session.scalar(
        select(SupplierPurchase)
        .where(
            SupplierPurchase.bot_id == scope.bot_id,
            SupplierPurchase.order_id == order.id,
        )
        .with_for_update()
    )
    if purchase is not None and purchase.status == "calling":
        raise FulfillmentConflictError(
            "supplier_call_in_flight",
            "Cannot refund while a supplier purchase request is in flight.",
        )

    if order.needs_reconciliation and not allow_unresolved_override:
        raise FulfillmentConflictError(
            "order_needs_reconciliation",
            "Order requires reconciliation before it can be refunded.",
        )

    refund_tx_id: int | None = None
    if int(order.total_vnd) > 0:
        ledger_receipt = await post_entry(
            session,
            scope,
            order.telegram_user_id,
            kind="refund",
            delta_vnd=order.total_vnd,
            idempotency_key=f"order:refund:{order.id}",
            ref_type="order",
            ref_id=str(order.id),
            actor_kind=actor_kind,
            actor_id=actor_id,
            reason=clean_reason or order.order_code,
        )
        refund_tx_id = ledger_receipt.transaction_id

    await cancel_jobs_for_ref(
        session,
        scope,
        ref_id=str(order.id),
        kinds=_CANCELLABLE_JOB_KINDS,
    )

    if not order.was_completed:
        await release_reserved_items(session, scope, order_id=int(order.id))
        recovered = 0
        order.recovered_cost_vnd = 0
        order.profit_vnd = 0
    else:
        recovered = (order.actual_cost_vnd or 0) if recover_cost else 0
        order.recovered_cost_vnd = recovered
        if order.actual_cost_vnd is not None:
            order.profit_vnd = -(order.actual_cost_vnd - recovered)
        else:
            order.profit_vnd = None

    order.status = "refunded"
    order.delivery_status = "cancelled"
    order.needs_reconciliation = False
    order.refunded_at = current_time
    order.version += 1
    order.updated_at = current_time

    await enqueue(
        session,
        scope,
        kind="telegram_notify_owner",
        ref_id=f"failed_refund:{order.id}",
        dedup_key=f"notify_owner:failed_refund:{order.id}",
        available_at=current_time,
    )
    await enqueue(
        session,
        scope,
        kind="telegram_notify_customer",
        ref_id=f"refund:{order.id}",
        dedup_key=f"notify_customer:refund:{order.id}",
        available_at=current_time,
    )

    audit_scope = StoreScope(
        bot_id=scope.bot_id,
        tenant_id=scope.tenant_id,
        actor_kind=actor_kind,
        actor_id=actor_id,
    )
    await record_store_audit(
        session,
        audit_scope,
        action="order_refunded",
        entity_type="order",
        entity_id=order.id,
        reason_code=clean_reason[:64],
        delta_vnd=order.total_vnd,
    )
    await session.flush()

    return RefundReceipt(
        order_id=int(order.id),
        order_code=order.order_code,
        status=order.status,
        refunded_vnd=int(order.total_vnd),
        transaction_id=refund_tx_id,
        recovered_cost_vnd=recovered,
        version=int(order.version),
        replayed=False,
    )


async def refund_order(
    session_factory: async_sessionmaker[AsyncSession],
    scope: StoreScope,
    *,
    order_id: int,
    actor_kind: ActorKind,
    actor_id: str | None,
    reason: str,
    idempotency_key: str,
    expected_version: int | None = None,
    recover_cost: bool = False,
    allow_unresolved_override: bool = False,
    now: datetime | None = None,
) -> RefundReceipt:
    """Refund an order in its own database transaction."""
    async with session_factory.begin() as session:
        return await refund_order_in_session(
            session,
            scope,
            order_id=order_id,
            actor_kind=actor_kind,
            actor_id=actor_id,
            reason=reason,
            idempotency_key=idempotency_key,
            expected_version=expected_version,
            recover_cost=recover_cost,
            allow_unresolved_override=allow_unresolved_override,
            now=now,
        )


__all__ = [
    "FulfillmentConflictError",
    "FulfillmentError",
    "FulfillmentNotFoundError",
    "FulfillmentValidationError",
    "RefundReceipt",
    "refund_order",
    "refund_order_in_session",
]

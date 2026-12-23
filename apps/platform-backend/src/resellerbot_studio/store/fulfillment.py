import json
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from resellerbot_studio.db.inventory import mark_reserved_sold
from resellerbot_studio.db.models import InventoryItem, Order, StoreJob, SupplierPurchase
from resellerbot_studio.db.store_audit import record_store_audit
from resellerbot_studio.db.store_jobs import JobOutcome, enqueue
from resellerbot_studio.db.wallets import WalletError, lock_bot_for_store
from resellerbot_studio.security.secrets import SecretCipher
from resellerbot_studio.store.refunds import (
    FulfillmentConflictError,
    FulfillmentError,
    FulfillmentNotFoundError,
    FulfillmentValidationError,
    refund_order_in_session,
)
from resellerbot_studio.store.scope import INT64_MAX, ActorKind, StoreScope

MAX_MANUAL_DELIVERY_BYTES = 32 * 1024
_ALLOWED_COMPLETE_STATUSES: frozenset[str] = frozenset({"pending", "processing"})


@dataclass(frozen=True)
class FulfillmentReceipt:
    order_id: int
    order_code: str
    status: str
    delivery_status: str
    actual_cost_vnd: int | None
    profit_vnd: int | None
    version: int
    replayed: bool


def _utc_now(value: datetime | None = None) -> datetime:
    if value is None:
        return datetime.now(UTC)
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _validate_non_blank(value: object, name: str, max_len: int) -> str:
    if not isinstance(value, str):
        raise FulfillmentValidationError(message=f"{name} must be a string.")
    cleaned = value.strip()
    if not cleaned or len(cleaned) > max_len:
        raise FulfillmentValidationError(
            message=f"{name} must be 1..{max_len} non-blank characters."
        )
    return cleaned


def _validate_delivery_content(content: object) -> str:
    if not isinstance(content, str):
        raise FulfillmentValidationError(message="Delivery content must be a string.")
    cleaned = content.strip()
    if not cleaned:
        raise FulfillmentValidationError(message="Delivery content must not be blank.")
    if len(cleaned.encode("utf-8")) > MAX_MANUAL_DELIVERY_BYTES:
        raise FulfillmentValidationError(
            message=f"Delivery content exceeds {MAX_MANUAL_DELIVERY_BYTES} bytes."
        )
    return cleaned


def _validate_cost(value: int | None) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or value < 0 or value > INT64_MAX:
        raise FulfillmentValidationError(message="actual_cost_vnd must be a non-negative integer.")
    return value


def _receipt_from_order(order: Order, *, replayed: bool) -> FulfillmentReceipt:
    return FulfillmentReceipt(
        order_id=int(order.id),
        order_code=order.order_code,
        status=order.status,
        delivery_status=order.delivery_status,
        actual_cost_vnd=order.actual_cost_vnd,
        profit_vnd=order.profit_vnd,
        version=int(order.version),
        replayed=replayed,
    )


async def complete_order_in_session(
    session: AsyncSession,
    scope: StoreScope,
    *,
    order_id: int,
    delivered_items: Sequence[str] | None = None,
    receipt_text: str | None = None,
    actual_cost_vnd: int | None = None,
    evidence_code: str | None = None,
    cipher: SecretCipher,
    expected_version: int | None = None,
    now: datetime | None = None,
) -> FulfillmentReceipt:
    """Complete an order inside the caller's transaction (never commits)."""
    validated_cost = _validate_cost(actual_cost_vnd)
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
        raise FulfillmentConflictError(
            "order_state_conflict", "Refunded order cannot be completed."
        )
    if order.status == "completed":
        return _receipt_from_order(order, replayed=True)
    if order.status not in _ALLOWED_COMPLETE_STATUSES:
        raise FulfillmentConflictError(
            "order_state_conflict", f"Order in status {order.status!r} cannot be completed."
        )
    if expected_version is not None and order.version != expected_version:
        raise FulfillmentConflictError("order_state_conflict", "Order version does not match.")

    effective_cost = validated_cost
    if order.fulfillment_mode == "inventory":
        sold_items = await mark_reserved_sold(
            session, scope, order_id=int(order.id), now=current_time
        )
        if sold_items:
            effective_cost = sum(int(item.unit_cost_vnd) for item in sold_items)

    items_list = [str(item) for item in delivered_items] if delivered_items is not None else []
    payload = {"items": items_list, "receipt": receipt_text if receipt_text else None}
    order.delivery_encrypted = cipher.encrypt(json.dumps(payload, ensure_ascii=False))

    if effective_cost is not None:
        order.actual_cost_vnd = effective_cost
        order.profit_vnd = order.total_vnd - effective_cost
    elif order.actual_cost_vnd is not None:
        order.profit_vnd = order.total_vnd - order.actual_cost_vnd
    else:
        order.profit_vnd = None

    if evidence_code is not None:
        cleaned_ev = evidence_code.strip()[:128]
        order.evidence_code = cleaned_ev or None

    order.status = "completed"
    order.was_completed = True
    order.needs_reconciliation = False
    order.error_code = None
    order.completed_at = current_time
    order.delivery_status = "pending"
    order.delivery_parts_sent = 0
    order.delivery_parts_total = 0
    order.version += 1
    order.updated_at = current_time

    await enqueue(
        session,
        scope,
        kind="telegram_deliver",
        ref_id=str(order.id),
        dedup_key=f"deliver:{order.id}:v1",
        available_at=current_time,
    )
    await enqueue(
        session,
        scope,
        kind="telegram_notify_owner",
        ref_id=f"completed:{order.id}",
        dedup_key=f"notify_owner:completed:{order.id}",
        available_at=current_time,
    )
    await record_store_audit(
        session,
        scope,
        action="order_completed",
        entity_type="order",
        entity_id=order.id,
        reason_code=order.fulfillment_mode,
        delta_vnd=order.actual_cost_vnd,
    )
    await session.flush()
    return _receipt_from_order(order, replayed=False)


async def complete_order(
    session_factory: async_sessionmaker[AsyncSession],
    scope: StoreScope,
    *,
    order_id: int,
    delivered_items: Sequence[str] | None = None,
    receipt_text: str | None = None,
    actual_cost_vnd: int | None = None,
    evidence_code: str | None = None,
    cipher: SecretCipher,
    expected_version: int | None = None,
    now: datetime | None = None,
) -> FulfillmentReceipt:
    """Complete an order in its own database transaction."""
    async with session_factory.begin() as session:
        return await complete_order_in_session(
            session,
            scope,
            order_id=order_id,
            delivered_items=delivered_items,
            receipt_text=receipt_text,
            actual_cost_vnd=actual_cost_vnd,
            evidence_code=evidence_code,
            cipher=cipher,
            expected_version=expected_version,
            now=now,
        )


async def fulfill_inventory_order(
    session_factory: async_sessionmaker[AsyncSession],
    cipher: SecretCipher,
    scope: StoreScope,
    order_id: int,
    *,
    now: datetime | None = None,
) -> JobOutcome:
    """Fulfill a paid inventory order using only its pre-reserved items."""
    current_time = _utc_now(now)
    async with session_factory.begin() as session:
        try:
            await lock_bot_for_store(session, scope)
        except WalletError as exc:
            return JobOutcome(status="cancelled", error_code=exc.code)

        order = await session.scalar(
            select(Order)
            .where(Order.bot_id == scope.bot_id, Order.id == order_id)
            .with_for_update()
        )
        if order is None:
            return JobOutcome(status="cancelled", error_code="order_not_found")
        if order.status == "completed":
            return JobOutcome(status="completed")
        if order.status in {"refunded", "failed"}:
            return JobOutcome(status="cancelled", error_code=f"order_{order.status}")
        if order.fulfillment_mode != "inventory":
            return JobOutcome(status="needs_attention", error_code="invalid_fulfillment_mode")

        reserved_items = list(
            (
                await session.scalars(
                    select(InventoryItem)
                    .where(
                        InventoryItem.bot_id == scope.bot_id,
                        InventoryItem.order_id == order.id,
                        InventoryItem.status == "reserved",
                    )
                    .order_by(InventoryItem.id.asc())
                    .with_for_update()
                )
            ).all()
        )
        if not reserved_items:
            order.needs_reconciliation = True
            order.error_code = "missing_reserved_inventory"
            order.version += 1
            order.updated_at = current_time
            await enqueue(
                session,
                scope,
                kind="telegram_notify_owner",
                ref_id=f"reconciliation_needed:{order.id}",
                dedup_key=f"notify_owner:reconciliation_needed:{order.id}",
                available_at=current_time,
            )
            return JobOutcome(status="needs_attention", error_code="missing_reserved_inventory")

        delivered_items = [cipher.decrypt(item.payload_encrypted) for item in reserved_items]
        await complete_order_in_session(
            session,
            scope,
            order_id=int(order.id),
            delivered_items=delivered_items,
            cipher=cipher,
            now=current_time,
        )
        return JobOutcome(status="completed")


async def deliver_manual(
    session_factory: async_sessionmaker[AsyncSession],
    cipher: SecretCipher,
    scope: StoreScope,
    *,
    order_id: int,
    actor_kind: ActorKind,
    actor_id: str,
    content: str,
    idempotency_key: str,
    expected_version: int,
    now: datetime | None = None,
) -> FulfillmentReceipt:
    """Deliver a manual-mode order once; safe for duplicate clicks across Admin Web & Telegram."""
    clean_idem = _validate_non_blank(idempotency_key, "idempotency_key", 120)
    clean_content = _validate_delivery_content(content)
    clean_actor_id = _validate_non_blank(actor_id, "actor_id", 64)
    evidence = f"manual:{clean_idem}"
    actor_scope = StoreScope(
        bot_id=scope.bot_id,
        tenant_id=scope.tenant_id,
        actor_kind=actor_kind,
        actor_id=clean_actor_id,
    )

    async with session_factory.begin() as session:
        try:
            await lock_bot_for_store(session, actor_scope)
        except WalletError as exc:
            raise FulfillmentNotFoundError(exc.code, str(exc)) from None

        order = await session.scalar(
            select(Order)
            .where(Order.bot_id == actor_scope.bot_id, Order.id == order_id)
            .with_for_update()
        )
        if order is None:
            raise FulfillmentNotFoundError()

        if order.status == "completed" and order.evidence_code == evidence:
            return _receipt_from_order(order, replayed=True)
        if order.fulfillment_mode != "manual":
            raise FulfillmentConflictError(
                "invalid_fulfillment_mode",
                "Manual delivery is only permitted for manual orders.",
            )
        if order.status not in _ALLOWED_COMPLETE_STATUSES:
            raise FulfillmentConflictError(
                "order_state_conflict", "Order is not awaiting manual delivery."
            )
        if order.version != expected_version:
            raise FulfillmentConflictError("order_state_conflict", "Order version does not match.")

        receipt = await complete_order_in_session(
            session,
            actor_scope,
            order_id=int(order.id),
            delivered_items=None,
            receipt_text=clean_content,
            actual_cost_vnd=order.expected_cost_vnd,
            evidence_code=evidence,
            cipher=cipher,
            expected_version=expected_version,
            now=now,
        )
        await record_store_audit(
            session,
            actor_scope,
            action="order_manual_delivered",
            entity_type="order",
            entity_id=order.id,
            reason_code=clean_idem[:64],
        )
        return receipt


async def reconcile_supplier_order(
    session_factory: async_sessionmaker[AsyncSession],
    cipher: SecretCipher,
    scope: StoreScope,
    *,
    order_id: int,
    actor_user_id: int,
    resolution: Literal["complete", "reject"],
    evidence_code: str,
    content: str | None = None,
    actual_cost_vnd: int | None = None,
    reason: str = "",
    idempotency_key: str,
    expected_version: int,
    recover_cost: bool = False,
    now: datetime | None = None,
) -> FulfillmentReceipt:
    """Explicit operator reconciliation for a supplier order flagged needs_reconciliation."""
    if resolution not in {"complete", "reject"}:
        raise FulfillmentValidationError(message="resolution must be 'complete' or 'reject'.")
    clean_evidence = _validate_non_blank(evidence_code, "evidence_code", 128)
    clean_idem = _validate_non_blank(idempotency_key, "idempotency_key", 128)
    clean_content: str | None = None
    if resolution == "complete":
        clean_content = _validate_delivery_content(content)
    validated_cost = _validate_cost(actual_cost_vnd)
    current_time = _utc_now(now)
    actor_scope = StoreScope(
        bot_id=scope.bot_id,
        tenant_id=scope.tenant_id,
        actor_kind="admin_web",
        actor_id=str(actor_user_id),
    )

    async with session_factory.begin() as session:
        try:
            await lock_bot_for_store(session, actor_scope)
        except WalletError as exc:
            raise FulfillmentNotFoundError(exc.code, str(exc)) from None

        order = await session.scalar(
            select(Order)
            .where(Order.bot_id == actor_scope.bot_id, Order.id == order_id)
            .with_for_update()
        )
        if order is None:
            raise FulfillmentNotFoundError()
        if order.fulfillment_mode != "supplier":
            raise FulfillmentConflictError(
                "invalid_fulfillment_mode",
                "Only supplier orders can be reconciled through this workflow.",
            )

        if resolution == "complete" and order.status == "completed":
            if order.evidence_code == clean_evidence:
                return _receipt_from_order(order, replayed=True)
        if resolution == "reject" and order.status == "refunded":
            if order.evidence_code == clean_evidence:
                return _receipt_from_order(order, replayed=True)

        if not order.needs_reconciliation:
            raise FulfillmentConflictError(
                "order_not_reconcilable", "Order is not flagged for reconciliation."
            )
        if order.version != expected_version:
            raise FulfillmentConflictError("order_state_conflict", "Order version does not match.")

        purchase = await session.scalar(
            select(SupplierPurchase)
            .where(
                SupplierPurchase.bot_id == actor_scope.bot_id,
                SupplierPurchase.order_id == order.id,
            )
            .with_for_update()
        )
        if purchase is not None and purchase.status == "calling":
            raise FulfillmentConflictError(
                "supplier_call_in_flight",
                "Cannot reconcile while a supplier request is in flight.",
            )

        if resolution == "complete":
            effective_cost = validated_cost
            if effective_cost is None and purchase is not None:
                effective_cost = purchase.actual_cost_vnd
            if effective_cost is None:
                effective_cost = order.actual_cost_vnd

            receipt = await complete_order_in_session(
                session,
                actor_scope,
                order_id=int(order.id),
                delivered_items=None,
                receipt_text=clean_content,
                actual_cost_vnd=effective_cost,
                evidence_code=clean_evidence,
                cipher=cipher,
                expected_version=expected_version,
                now=current_time,
            )
            if purchase is not None:
                purchase.status = "fulfilled"
                purchase.external_order_code = purchase.external_order_code or clean_evidence
                if effective_cost is not None:
                    purchase.actual_cost_vnd = effective_cost
                purchase.last_error_code = None
                purchase.next_reconcile_at = None
                purchase.updated_at = current_time
            await record_store_audit(
                session,
                actor_scope,
                action="order_reconciled_complete",
                entity_type="order",
                entity_id=order.id,
                reason_code=clean_evidence[:64],
                delta_vnd=effective_cost,
            )
            return receipt

        if purchase is not None:
            purchase.status = "rejected"
            purchase.last_error_code = reason.strip()[:64] or "reconciled_rejected"
            purchase.next_reconcile_at = None
            purchase.updated_at = current_time

        order.evidence_code = clean_evidence
        refund_receipt = await refund_order_in_session(
            session,
            actor_scope,
            order_id=int(order.id),
            actor_kind="admin_web",
            actor_id=str(actor_user_id),
            reason=reason or f"reconcile:{clean_evidence}",
            idempotency_key=clean_idem,
            expected_version=expected_version,
            recover_cost=recover_cost,
            allow_unresolved_override=True,
            now=current_time,
        )
        await record_store_audit(
            session,
            actor_scope,
            action="order_reconciled_reject",
            entity_type="order",
            entity_id=order.id,
            reason_code=clean_evidence[:64],
        )
        return _receipt_from_order(order, replayed=refund_receipt.replayed)


async def resend_delivery(
    session_factory: async_sessionmaker[AsyncSession],
    scope: StoreScope,
    *,
    order_id: int,
    actor_kind: ActorKind,
    actor_id: str,
    idempotency_key: str,
    now: datetime | None = None,
) -> bool:
    """Re-enqueue Telegram delivery for a completed order without altering wallet or inventory."""
    clean_idem = _validate_non_blank(idempotency_key, "idempotency_key", 100)
    clean_actor_id = _validate_non_blank(actor_id, "actor_id", 64)
    current_time = _utc_now(now)
    dedup_key = f"deliver:{order_id}:resend:{clean_idem}"[:128]
    actor_scope = StoreScope(
        bot_id=scope.bot_id,
        tenant_id=scope.tenant_id,
        actor_kind=actor_kind,
        actor_id=clean_actor_id,
    )

    async with session_factory.begin() as session:
        try:
            await lock_bot_for_store(session, actor_scope)
        except WalletError as exc:
            raise FulfillmentNotFoundError(exc.code, str(exc)) from None

        order = await session.scalar(
            select(Order)
            .where(Order.bot_id == actor_scope.bot_id, Order.id == order_id)
            .with_for_update()
        )
        if order is None:
            raise FulfillmentNotFoundError()
        if order.status != "completed":
            raise FulfillmentConflictError(
                "order_state_conflict", "Only completed orders can be resent."
            )

        existing = await session.scalar(
            select(StoreJob.id).where(
                StoreJob.bot_id == actor_scope.bot_id,
                StoreJob.dedup_key == dedup_key,
            )
        )
        if existing is not None:
            return False

        await enqueue(
            session,
            actor_scope,
            kind="telegram_deliver",
            ref_id=str(order.id),
            dedup_key=dedup_key,
            available_at=current_time,
        )
        order.delivery_status = "pending"
        order.delivery_parts_sent = 0
        order.delivery_parts_total = 0
        order.updated_at = current_time
        await record_store_audit(
            session,
            actor_scope,
            action="order_delivery_resent",
            entity_type="order",
            entity_id=order.id,
            reason_code=clean_idem[:64],
        )
        return True


__all__ = [
    "MAX_MANUAL_DELIVERY_BYTES",
    "FulfillmentConflictError",
    "FulfillmentError",
    "FulfillmentNotFoundError",
    "FulfillmentReceipt",
    "FulfillmentValidationError",
    "complete_order",
    "complete_order_in_session",
    "deliver_manual",
    "fulfill_inventory_order",
    "reconcile_supplier_order",
    "resend_delivery",
]

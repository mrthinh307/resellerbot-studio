import json
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from resellerbot_studio.db.models import Order, SupplierPurchase, SupplierSource
from resellerbot_studio.db.store_audit import record_store_audit
from resellerbot_studio.db.store_jobs import JobOutcome, enqueue
from resellerbot_studio.security.secrets import SecretCipher
from resellerbot_studio.store.scope import StoreScope
from resellerbot_studio.suppliers.base import (
    PurchaseRequest,
    PurchaseResult,
    SupplierError,
    SupplierUnsupportedError,
)
from resellerbot_studio.suppliers.registry import (
    SupplierAdapterFactory,
    default_supplier_adapter_factory,
    provider_supports_purchase,
)

OnFulfilledHook = Callable[
    [AsyncSession, StoreScope, int, PurchaseResult, datetime], Awaitable[None]
]
OnRejectedHook = Callable[[AsyncSession, StoreScope, int, str, datetime], Awaitable[None]]

_TERMINAL_ORDER_STATES: frozenset[str] = frozenset({"completed", "refunded"})
_FAILED_LOOKUP_STATES: frozenset[str] = frozenset(
    {"failed", "cancelled", "canceled", "rejected", "refunded"}
)
_FULFILLED_LOOKUP_STATES: frozenset[str] = frozenset(
    {"fulfilled", "completed", "delivered", "activated"}
)
_SPECIAL_PRODUCT_SCHEMAS: frozenset[str] = frozenset(
    {"slot", "slot_chatgpt_business", "upgrade_account"}
)


def _utc_now(value: datetime | None = None) -> datetime:
    if value is None:
        return datetime.now(UTC)
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _derive_product_type(order: Order) -> str:
    reqs = order.requirements_snapshot
    if isinstance(reqs, dict):
        schema = str(reqs.get("schema") or "").strip().lower()
        if schema in _SPECIAL_PRODUCT_SCHEMAS:
            return schema
    return "account"


class SupplierOrderCoordinator:
    """Short-transaction orchestration for supplier purchases and order reconciliation."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        cipher: SecretCipher,
        *,
        adapter_factory: SupplierAdapterFactory = default_supplier_adapter_factory,
        reconcile_delay_seconds: int = 30,
        max_reconcile_attempts: int = 6,
    ) -> None:
        self._sessions = session_factory
        self._cipher = cipher
        self._adapter_factory = adapter_factory
        self._reconcile_delay_seconds = max(1, int(reconcile_delay_seconds))
        self._max_reconcile_attempts = max(1, int(max_reconcile_attempts))

    async def execute_supplier_purchase(
        self,
        scope: StoreScope,
        order_id: int,
        *,
        on_fulfilled: OnFulfilledHook | None = None,
        on_rejected: OnRejectedHook | None = None,
        now: datetime | None = None,
    ) -> JobOutcome:
        current_time = _utc_now(now)
        request_ctx: dict[str, Any] | None = None

        # Transaction 1: validate invariants, guard source changes, decrypt inputs, mark calling.
        async with self._sessions.begin() as session:
            order = await session.scalar(
                select(Order).where(Order.bot_id == scope.bot_id, Order.id == order_id)
            )
            if order is None:
                return JobOutcome(status="cancelled", error_code="order_not_found")
            if order.status in _TERMINAL_ORDER_STATES:
                return JobOutcome(status="completed")
            if order.status == "failed":
                return JobOutcome(status="cancelled", error_code="order_already_failed")

            purchase = await session.scalar(
                select(SupplierPurchase).where(
                    SupplierPurchase.bot_id == scope.bot_id,
                    SupplierPurchase.order_id == order_id,
                )
            )
            if purchase is None:
                return JobOutcome(status="needs_attention", error_code="supplier_purchase_missing")
            if purchase.status == "fulfilled":
                return JobOutcome(status="completed")
            if purchase.status == "accepted":
                reconcile_at = purchase.next_reconcile_at or (
                    current_time + timedelta(seconds=self._reconcile_delay_seconds)
                )
                await enqueue(
                    session,
                    scope,
                    kind="supplier_reconcile",
                    ref_id=str(order.id),
                    dedup_key=f"supplier_reconcile:{order.id}",
                    max_attempts=self._max_reconcile_attempts,
                    available_at=reconcile_at,
                )
                return JobOutcome(status="completed")
            if purchase.status == "rejected":
                return JobOutcome(
                    status="cancelled",
                    error_code=purchase.last_error_code or "supplier_rejected",
                )

            source = await session.scalar(
                select(SupplierSource).where(
                    SupplierSource.bot_id == scope.bot_id,
                    SupplierSource.id == purchase.source_id,
                )
            )
            source_changed = (
                source is None
                or order.source_id != purchase.source_id
                or (
                    order.source_id_snapshot is not None
                    and order.source_id_snapshot != purchase.source_id
                )
                or source.provider_type != purchase.provider_type
                or (
                    order.source_provider is not None
                    and order.source_provider != source.provider_type
                )
                or not provider_supports_purchase(source.provider_type)
            )
            if source_changed:
                purchase.status = "unknown"
                purchase.last_error_code = "supplier_source_changed"
                purchase.updated_at = current_time
                order.needs_reconciliation = True
                order.error_code = "supplier_source_changed"
                order.version += 1
                await enqueue(
                    session,
                    scope,
                    kind="telegram_notify_owner",
                    ref_id=str(order.id),
                    dedup_key=f"owner_alert:{order.id}:source_changed",
                )
                await record_store_audit(
                    session,
                    scope,
                    action="supplier_source_changed",
                    entity_type="order",
                    entity_id=order.id,
                    reason_code="supplier_source_changed",
                )
                return JobOutcome(status="needs_attention", error_code="supplier_source_changed")

            if not order.external_product_id:
                purchase.status = "unknown"
                purchase.last_error_code = "missing_external_product_id"
                order.needs_reconciliation = True
                order.error_code = "missing_external_product_id"
                order.version += 1
                await enqueue(
                    session,
                    scope,
                    kind="telegram_notify_owner",
                    ref_id=str(order.id),
                    dedup_key=f"owner_alert:{order.id}:reconciliation_needed",
                )
                return JobOutcome(
                    status="needs_attention", error_code="missing_external_product_id"
                )

            assert source is not None
            api_key = self._cipher.decrypt(source.api_key_encrypted)
            answers: dict[str, Any] | None = None
            if order.answers_encrypted:
                decoded = json.loads(self._cipher.decrypt(order.answers_encrypted))
                if isinstance(decoded, dict):
                    answers = decoded

            purchase.status = "calling"
            purchase.attempts += 1
            purchase.called_at = current_time
            purchase.updated_at = current_time
            if order.status == "pending":
                order.status = "processing"
                order.version += 1

            request_ctx = {
                "provider_type": source.provider_type,
                "api_url": source.api_url,
                "api_key": api_key,
                "request": PurchaseRequest(
                    idempotency_key=purchase.external_idempotency_key,
                    external_product_id=order.external_product_id,
                    quantity=order.quantity,
                    product_type=_derive_product_type(order),
                    answers=answers,
                ),
            }

        # Outbound HTTP call runs outside any database session or lock.
        assert request_ctx is not None
        adapter = self._adapter_factory(
            request_ctx["provider_type"],
            request_ctx["api_url"],
            request_ctx["api_key"],
        )
        if not getattr(adapter, "supports_purchase", False):
            result = PurchaseResult(
                status="rejected",
                error_code="supplier_purchase_unsupported",
                message="Supplier provider does not support automated purchases.",
            )
        else:
            try:
                result = await adapter.purchase(request_ctx["request"])
            except SupplierUnsupportedError as exc:
                result = PurchaseResult(status="rejected", error_code=exc.code)
            except SupplierError as exc:
                result = PurchaseResult(
                    status="unknown",
                    error_code=exc.code,
                    retry_after=exc.retry_after,
                )

        # Transaction 2: persist outcome, schedule follow-up jobs, and audit.
        async with self._sessions.begin() as session:
            order = await session.scalar(
                select(Order).where(Order.bot_id == scope.bot_id, Order.id == order_id)
            )
            purchase = await session.scalar(
                select(SupplierPurchase).where(
                    SupplierPurchase.bot_id == scope.bot_id,
                    SupplierPurchase.order_id == order_id,
                )
            )
            if order is None or purchase is None:
                return JobOutcome(status="needs_attention", error_code="order_not_found")
            if order.status in _TERMINAL_ORDER_STATES:
                return JobOutcome(status="completed")

            if result.status == "fulfilled":
                purchase.status = "fulfilled"
                purchase.external_order_code = (
                    result.external_order_code or purchase.external_order_code
                )
                purchase.actual_cost_amount = result.actual_cost_amount
                purchase.actual_cost_currency = result.actual_cost_currency
                purchase.actual_cost_vnd = result.actual_cost_vnd
                purchase.last_error_code = None
                purchase.next_reconcile_at = None
                purchase.updated_at = current_time

                if on_fulfilled is not None:
                    await on_fulfilled(session, scope, order_id, result, current_time)
                else:
                    if result.delivered_items:
                        order.delivery_encrypted = self._cipher.encrypt(
                            json.dumps(list(result.delivered_items), ensure_ascii=False)
                        )
                    order.status = "completed"
                    order.was_completed = True
                    order.needs_reconciliation = False
                    order.error_code = None
                    order.completed_at = current_time
                    order.version += 1
                    if result.external_order_code:
                        order.evidence_code = result.external_order_code
                    if result.actual_cost_vnd is not None:
                        order.actual_cost_vnd = result.actual_cost_vnd
                        order.profit_vnd = order.total_vnd - result.actual_cost_vnd
                    await enqueue(
                        session,
                        scope,
                        kind="telegram_deliver",
                        ref_id=str(order.id),
                        dedup_key=f"telegram_deliver:{order.id}",
                    )
                    await enqueue(
                        session,
                        scope,
                        kind="telegram_notify_owner",
                        ref_id=str(order.id),
                        dedup_key=f"owner_alert:{order.id}:completed",
                    )

                await record_store_audit(
                    session,
                    scope,
                    action="supplier_purchase_fulfilled",
                    entity_type="order",
                    entity_id=order.id,
                    delta_vnd=result.actual_cost_vnd,
                )
                return JobOutcome(status="completed")

            if result.status == "accepted":
                reconcile_at = current_time + timedelta(seconds=self._reconcile_delay_seconds)
                purchase.status = "accepted"
                purchase.external_order_code = (
                    result.external_order_code or purchase.external_order_code
                )
                purchase.actual_cost_amount = result.actual_cost_amount
                purchase.actual_cost_currency = result.actual_cost_currency
                purchase.actual_cost_vnd = result.actual_cost_vnd
                purchase.last_error_code = None
                purchase.next_reconcile_at = reconcile_at
                purchase.updated_at = current_time

                order.status = "processing"
                if result.external_order_code:
                    order.evidence_code = result.external_order_code
                if result.actual_cost_vnd is not None:
                    order.actual_cost_vnd = result.actual_cost_vnd
                order.version += 1

                await enqueue(
                    session,
                    scope,
                    kind="supplier_reconcile",
                    ref_id=str(order.id),
                    dedup_key=f"supplier_reconcile:{order.id}",
                    max_attempts=self._max_reconcile_attempts,
                    available_at=reconcile_at,
                )
                await record_store_audit(
                    session,
                    scope,
                    action="supplier_purchase_accepted",
                    entity_type="order",
                    entity_id=order.id,
                    delta_vnd=result.actual_cost_vnd,
                )
                return JobOutcome(status="completed")

            if result.status == "rejected":
                error_code = result.error_code or "supplier_rejected"
                purchase.status = "rejected"
                purchase.last_error_code = error_code
                purchase.next_reconcile_at = None
                purchase.updated_at = current_time

                if on_rejected is not None:
                    await on_rejected(session, scope, order_id, error_code, current_time)
                else:
                    order.status = "failed"
                    order.failed_at = current_time
                    order.error_code = error_code
                    order.delivery_status = "cancelled"
                    order.version += 1
                    await enqueue(
                        session,
                        scope,
                        kind="telegram_notify_owner",
                        ref_id=str(order.id),
                        dedup_key=f"owner_alert:{order.id}:rejected",
                    )

                await record_store_audit(
                    session,
                    scope,
                    action="supplier_purchase_rejected",
                    entity_type="order",
                    entity_id=order.id,
                    reason_code=error_code,
                )
                return JobOutcome(status="completed")

            # Unknown outcome: never blindly refund or mint a new idempotency key.
            error_code = result.error_code or "supplier_unknown_outcome"
            retry_delay = (
                int(result.retry_after)
                if result.retry_after is not None
                else self._reconcile_delay_seconds
            )
            purchase.status = "unknown"
            purchase.last_error_code = error_code
            purchase.external_order_code = (
                result.external_order_code or purchase.external_order_code
            )
            purchase.next_reconcile_at = current_time + timedelta(seconds=max(1, retry_delay))
            purchase.updated_at = current_time

            order.status = "processing"
            order.needs_reconciliation = True
            order.error_code = error_code
            order.version += 1

            await enqueue(
                session,
                scope,
                kind="telegram_notify_owner",
                ref_id=str(order.id),
                dedup_key=f"owner_alert:{order.id}:reconciliation_needed",
            )
            await record_store_audit(
                session,
                scope,
                action="supplier_purchase_unknown",
                entity_type="order",
                entity_id=order.id,
                reason_code=error_code,
            )
            if result.retry_after is not None:
                return JobOutcome(
                    status="retry",
                    error_code=error_code,
                    retry_after_seconds=float(max(1, result.retry_after)),
                )
            return JobOutcome(status="needs_attention", error_code=error_code)

    async def reconcile_supplier_purchase(
        self,
        scope: StoreScope,
        order_id: int,
        *,
        on_rejected: OnRejectedHook | None = None,
        now: datetime | None = None,
    ) -> JobOutcome:
        current_time = _utc_now(now)
        lookup_ctx: dict[str, Any] | None = None

        async with self._sessions.begin() as session:
            order = await session.scalar(
                select(Order).where(Order.bot_id == scope.bot_id, Order.id == order_id)
            )
            if order is None:
                return JobOutcome(status="cancelled", error_code="order_not_found")
            if order.status in _TERMINAL_ORDER_STATES:
                return JobOutcome(status="completed")

            purchase = await session.scalar(
                select(SupplierPurchase).where(
                    SupplierPurchase.bot_id == scope.bot_id,
                    SupplierPurchase.order_id == order_id,
                )
            )
            if purchase is None:
                return JobOutcome(status="needs_attention", error_code="supplier_purchase_missing")

            source = await session.scalar(
                select(SupplierSource).where(
                    SupplierSource.bot_id == scope.bot_id,
                    SupplierSource.id == purchase.source_id,
                )
            )
            if (
                source is None
                or order.source_id != purchase.source_id
                or source.provider_type != purchase.provider_type
                or not provider_supports_purchase(source.provider_type)
            ):
                order.needs_reconciliation = True
                order.error_code = "supplier_source_changed"
                order.version += 1
                purchase.last_error_code = "supplier_source_changed"
                await enqueue(
                    session,
                    scope,
                    kind="telegram_notify_owner",
                    ref_id=str(order.id),
                    dedup_key=f"owner_alert:{order.id}:source_changed",
                )
                return JobOutcome(status="needs_attention", error_code="supplier_source_changed")

            if not purchase.external_order_code:
                order.needs_reconciliation = True
                order.error_code = "missing_external_order_code"
                order.version += 1
                await enqueue(
                    session,
                    scope,
                    kind="telegram_notify_owner",
                    ref_id=str(order.id),
                    dedup_key=f"owner_alert:{order.id}:reconciliation_needed",
                )
                return JobOutcome(
                    status="needs_attention", error_code="missing_external_order_code"
                )

            lookup_ctx = {
                "provider_type": source.provider_type,
                "api_url": source.api_url,
                "api_key": self._cipher.decrypt(source.api_key_encrypted),
                "external_order_code": purchase.external_order_code,
            }

        assert lookup_ctx is not None
        adapter = self._adapter_factory(
            lookup_ctx["provider_type"],
            lookup_ctx["api_url"],
            lookup_ctx["api_key"],
        )
        lookup = await adapter.lookup_order(lookup_ctx["external_order_code"])

        async with self._sessions.begin() as session:
            order = await session.scalar(
                select(Order).where(Order.bot_id == scope.bot_id, Order.id == order_id)
            )
            purchase = await session.scalar(
                select(SupplierPurchase).where(
                    SupplierPurchase.bot_id == scope.bot_id,
                    SupplierPurchase.order_id == order_id,
                )
            )
            if order is None or purchase is None:
                return JobOutcome(status="needs_attention", error_code="order_not_found")
            if order.status in _TERMINAL_ORDER_STATES:
                return JobOutcome(status="completed")

            if lookup.error_code:
                return JobOutcome(
                    status="retry",
                    error_code=lookup.error_code,
                    retry_after_seconds=float(self._reconcile_delay_seconds),
                )

            if not lookup.found:
                order.needs_reconciliation = True
                order.error_code = "supplier_order_not_found"
                order.version += 1
                await enqueue(
                    session,
                    scope,
                    kind="telegram_notify_owner",
                    ref_id=str(order.id),
                    dedup_key=f"owner_alert:{order.id}:reconciliation_needed",
                )
                return JobOutcome(status="needs_attention", error_code="supplier_order_not_found")

            if lookup.actual_cost_amount is not None:
                purchase.actual_cost_amount = lookup.actual_cost_amount
            if lookup.actual_cost_currency is not None:
                purchase.actual_cost_currency = lookup.actual_cost_currency
            if lookup.actual_cost_vnd is not None:
                purchase.actual_cost_vnd = lookup.actual_cost_vnd
                order.actual_cost_vnd = lookup.actual_cost_vnd

            order_state = (lookup.order_status or "").strip().lower()
            fulfill_state = (lookup.fulfillment_status or "").strip().lower()

            if order_state in _FAILED_LOOKUP_STATES or fulfill_state in _FAILED_LOOKUP_STATES:
                purchase.status = "rejected"
                purchase.last_error_code = "supplier_order_failed"
                purchase.next_reconcile_at = None
                purchase.updated_at = current_time
                if on_rejected is not None:
                    await on_rejected(
                        session, scope, order_id, "supplier_order_failed", current_time
                    )
                else:
                    order.status = "failed"
                    order.failed_at = current_time
                    order.needs_reconciliation = False
                    order.error_code = "supplier_order_failed"
                    order.delivery_status = "cancelled"
                    order.version += 1
                    await enqueue(
                        session,
                        scope,
                        kind="telegram_notify_owner",
                        ref_id=str(order.id),
                        dedup_key=f"owner_alert:{order.id}:rejected",
                    )
                await record_store_audit(
                    session,
                    scope,
                    action="supplier_reconcile_rejected",
                    entity_type="order",
                    entity_id=order.id,
                    reason_code="supplier_order_failed",
                )
                return JobOutcome(status="completed")

            if order_state in _FULFILLED_LOOKUP_STATES or fulfill_state in _FULFILLED_LOOKUP_STATES:
                # Order history does not return delivered credentials; never invent fake delivery.
                purchase.status = "fulfilled"
                purchase.next_reconcile_at = None
                purchase.updated_at = current_time
                order.needs_reconciliation = True
                order.error_code = "supplier_fulfilled_missing_delivery"
                order.version += 1
                await enqueue(
                    session,
                    scope,
                    kind="telegram_notify_owner",
                    ref_id=str(order.id),
                    dedup_key=f"owner_alert:{order.id}:reconciliation_needed",
                )
                await record_store_audit(
                    session,
                    scope,
                    action="supplier_reconcile_missing_delivery",
                    entity_type="order",
                    entity_id=order.id,
                    reason_code="supplier_fulfilled_missing_delivery",
                )
                return JobOutcome(
                    status="needs_attention",
                    error_code="supplier_fulfilled_missing_delivery",
                )

            purchase.next_reconcile_at = current_time + timedelta(
                seconds=self._reconcile_delay_seconds
            )
            purchase.updated_at = current_time
            return JobOutcome(
                status="retry",
                error_code="supplier_still_pending",
                retry_after_seconds=float(self._reconcile_delay_seconds),
            )

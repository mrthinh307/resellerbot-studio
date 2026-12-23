import json
from datetime import date, timedelta
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field, SecretStr, StrictBool, StrictInt
from sqlalchemy import String, cast, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from resellerbot_studio.admin_api.store import (
    get_sessions_from_request,
    make_actor_session_dep,
    make_scoped_bot_dep,
    make_store_scope,
    parse_nonnegative_int64,
    parse_positive_int64,
)
from resellerbot_studio.db.admin_sessions import SessionAuthRow
from resellerbot_studio.db.models import BotInstance, Order, SupplierPurchase
from resellerbot_studio.db.store_audit import record_store_audit
from resellerbot_studio.db.store_reports import local_date_bounds_utc
from resellerbot_studio.db.wallets import WalletConflictError, WalletError
from resellerbot_studio.security.secrets import SecretCipher
from resellerbot_studio.store.fulfillment import (
    deliver_manual,
    reconcile_supplier_order,
    resend_delivery,
)
from resellerbot_studio.store.refunds import (
    FulfillmentConflictError,
    FulfillmentError,
    FulfillmentNotFoundError,
    FulfillmentValidationError,
    refund_order,
)


class OrderSummaryResponse(BaseModel):
    id: str
    bot_id: str
    order_code: str
    telegram_user_id: str
    product_id: str
    product_name_vi: str
    product_name_en: str
    fulfillment_mode: str
    source_origin: str
    source_provider: str | None
    quantity: int
    unit_price_vnd: str
    total_vnd: str
    expected_cost_vnd: str | None
    actual_cost_vnd: str | None
    recovered_cost_vnd: str
    profit_vnd: str | None
    display_currency: str
    display_amount: str
    payment_channel: str
    status: str
    delivery_status: str
    needs_reconciliation: bool
    error_code: str | None
    version: int
    created_at: str
    paid_at: str | None
    completed_at: str | None
    failed_at: str | None
    refunded_at: str | None


class OrderListResponse(BaseModel):
    items: list[OrderSummaryResponse]
    total: int
    limit: int
    offset: int


class SupplierPurchaseMetadataResponse(BaseModel):
    status: str
    provider_type: str
    external_order_code: str | None
    attempts: int
    actual_cost_amount: str | None
    actual_cost_currency: str | None
    actual_cost_vnd: str | None
    last_error_code: str | None
    next_reconcile_at: str | None
    called_at: str | None
    updated_at: str


class OrderDetailResponse(OrderSummaryResponse):
    locale: str
    base_currency: str
    exchange_rate: int
    was_completed: bool
    evidence_code: str | None
    has_delivery: bool
    delivery_parts_sent: int
    delivery_parts_total: int
    requirements_snapshot: dict[str, Any] | None
    masked_customer_answers: dict[str, Any] | None
    allowed_actions: list[str]
    supplier_purchase: SupplierPurchaseMetadataResponse | None
    updated_at: str


class DeliverManualForm(BaseModel):
    model_config = ConfigDict(extra="forbid")

    content: SecretStr = Field(min_length=1, max_length=32_768)
    idempotency_key: str = Field(min_length=1, max_length=120)
    expected_version: StrictInt = Field(ge=1)


class RefundOrderForm(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: str = Field(min_length=1, max_length=255)
    idempotency_key: str = Field(min_length=1, max_length=128)
    expected_version: StrictInt = Field(ge=1)
    recover_cost: StrictBool = False


class ResendOrderForm(BaseModel):
    model_config = ConfigDict(extra="forbid")

    idempotency_key: str = Field(min_length=1, max_length=100)


class ReconcileOrderForm(BaseModel):
    model_config = ConfigDict(extra="forbid")

    resolution: Literal["complete", "reject"]
    evidence_code: str = Field(min_length=1, max_length=128)
    content: SecretStr | None = Field(default=None, max_length=32_768)
    actual_cost_vnd: int | str | None = None
    reason: str = Field(default="", max_length=255)
    recover_cost: StrictBool = False
    idempotency_key: str = Field(min_length=1, max_length=128)
    expected_version: StrictInt = Field(ge=1)


class FulfillmentActionResponse(BaseModel):
    order_id: str
    order_code: str
    status: str
    delivery_status: str
    actual_cost_vnd: str | None
    profit_vnd: str | None
    version: int
    replayed: bool


class RefundActionResponse(BaseModel):
    order_id: str
    order_code: str
    status: str
    refunded_vnd: str
    transaction_id: str
    recovered_cost_vnd: str
    version: int
    replayed: bool


class ResendActionResponse(BaseModel):
    order_id: str
    enqueued: bool


def _escape_like(term: str) -> str:
    return term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _mask_scalar(key: str, value: Any) -> str:
    text = str(value).strip()
    if not text:
        return ""
    lower_key = key.lower()
    if "@" in text or "email" in lower_key:
        local, sep, domain = text.partition("@")
        if sep and domain:
            prefix = local[:1] if local else ""
            return f"{prefix}***@{domain}"
    if "phone" in lower_key:
        return f"***{text[-4:]}" if len(text) > 4 else "***"
    if len(text) <= 2:
        return "***"
    return f"{text[:2]}***"


def _mask_answers(raw: Any) -> dict[str, Any] | None:
    if not isinstance(raw, dict):
        return None
    masked: dict[str, Any] = {}
    for key, value in raw.items():
        if value is None:
            masked[str(key)] = None
        elif isinstance(value, list):
            masked[str(key)] = [_mask_scalar(str(key), item) for item in value]
        elif isinstance(value, dict):
            masked[str(key)] = _mask_answers(value)
        else:
            masked[str(key)] = _mask_scalar(str(key), value)
    return masked


def _allowed_actions(order: Order, purchase_status: str | None) -> list[str]:
    actions: list[str] = []
    if order.fulfillment_mode == "manual" and order.status in {"pending", "processing"}:
        actions.append("deliver")
    if (
        order.status != "refunded"
        and not order.needs_reconciliation
        and purchase_status != "calling"
    ):
        actions.append("refund")
    if order.status == "completed":
        actions.append("resend")
    if (
        order.fulfillment_mode == "supplier"
        and order.needs_reconciliation
        and purchase_status != "calling"
    ):
        actions.append("reconcile")
    return actions


def _summary_fields(order: Order) -> dict[str, Any]:
    return {
        "id": str(order.id),
        "bot_id": str(order.bot_id),
        "order_code": order.order_code,
        "telegram_user_id": str(order.telegram_user_id),
        "product_id": str(order.product_id_snapshot),
        "product_name_vi": order.product_name_vi,
        "product_name_en": order.product_name_en,
        "fulfillment_mode": order.fulfillment_mode,
        "source_origin": order.source_origin,
        "source_provider": order.source_provider,
        "quantity": order.quantity,
        "unit_price_vnd": str(order.unit_price_vnd),
        "total_vnd": str(order.total_vnd),
        "expected_cost_vnd": (
            str(order.expected_cost_vnd) if order.expected_cost_vnd is not None else None
        ),
        "actual_cost_vnd": (
            str(order.actual_cost_vnd) if order.actual_cost_vnd is not None else None
        ),
        "recovered_cost_vnd": str(order.recovered_cost_vnd),
        "profit_vnd": str(order.profit_vnd) if order.profit_vnd is not None else None,
        "display_currency": order.display_currency,
        "display_amount": order.display_amount,
        "payment_channel": order.payment_channel,
        "status": order.status,
        "delivery_status": order.delivery_status,
        "needs_reconciliation": bool(order.needs_reconciliation),
        "error_code": order.error_code,
        "version": int(order.version),
        "created_at": order.created_at.isoformat(),
        "paid_at": order.paid_at.isoformat() if order.paid_at is not None else None,
        "completed_at": order.completed_at.isoformat() if order.completed_at is not None else None,
        "failed_at": order.failed_at.isoformat() if order.failed_at is not None else None,
        "refunded_at": order.refunded_at.isoformat() if order.refunded_at is not None else None,
    }


def _map_fulfillment_error(exc: Exception) -> HTTPException:
    if isinstance(exc, FulfillmentNotFoundError):
        return HTTPException(404, detail=exc.code)
    if isinstance(exc, (FulfillmentConflictError, WalletConflictError)):
        return HTTPException(409, detail=exc.code)
    if isinstance(exc, FulfillmentValidationError):
        return HTTPException(422, detail=exc.code)
    if isinstance(exc, (FulfillmentError, WalletError)):
        if exc.code == "bot_not_found":
            return HTTPException(404, detail=exc.code)
        return HTTPException(409, detail=exc.code)
    return HTTPException(500, detail="order_action_failed")


def install_order_routes(
    app: FastAPI,
    prefix: str,
    resolve_active_bot,
    resolve_session=None,
) -> None:
    """Install per-bot order management and operator fulfillment endpoints."""
    router = APIRouter(prefix=prefix + "/bots/{bot_id}/orders")
    scoped_bot = make_scoped_bot_dep(resolve_active_bot)
    get_actor_session = make_actor_session_dep(resolve_session)

    def get_cipher(request: Request) -> SecretCipher:
        return request.app.state.cipher

    Bot = Annotated[BotInstance, Depends(scoped_bot)]
    Sessions = Annotated[async_sessionmaker[AsyncSession], Depends(get_sessions_from_request)]
    Cipher = Annotated[SecretCipher, Depends(get_cipher)]
    ActorSession = Annotated[SessionAuthRow, Depends(get_actor_session)]

    @router.get("", response_model=OrderListResponse)
    async def list_orders(
        bot: Bot,
        sessions: Sessions,
        response: Response,
        status: Annotated[str | None, Query(max_length=24)] = None,
        source: Literal["all", "supplier", "own"] | None = None,
        start_date: Annotated[date | None, Query()] = None,
        end_date: Annotated[date | None, Query()] = None,
        search: Annotated[str | None, Query(max_length=64)] = None,
        needs_reconciliation: Annotated[bool | None, Query()] = None,
        limit: Annotated[int, Query(ge=1, le=100)] = 20,
        offset: Annotated[int, Query(ge=0)] = 0,
    ) -> OrderListResponse:
        response.headers["Cache-Control"] = "no-store"
        filters = [Order.bot_id == bot.id]
        if status and status.strip() and status.strip() != "all":
            filters.append(Order.status == status.strip())
        if source and source != "all":
            filters.append(Order.source_origin == source)
        if needs_reconciliation is not None:
            filters.append(Order.needs_reconciliation.is_(needs_reconciliation))
        if start_date is not None or end_date is not None:
            s_date = start_date or (end_date - timedelta(days=365))
            e_date = end_date or start_date
            assert s_date is not None and e_date is not None
            try:
                start_utc, end_utc, _ = local_date_bounds_utc(s_date, e_date)
            except ValueError as exc:
                raise HTTPException(422, detail=str(exc)) from None
            filters.append(Order.created_at >= start_utc)
            filters.append(Order.created_at < end_utc)
        if search and search.strip():
            pattern = f"%{_escape_like(search.strip())}%"
            filters.append(
                or_(
                    Order.order_code.ilike(pattern, escape="\\"),
                    cast(Order.telegram_user_id, String).ilike(pattern, escape="\\"),
                )
            )

        async with sessions() as session:
            total = int(await session.scalar(select(func.count(Order.id)).where(*filters)) or 0)
            rows = list(
                (
                    await session.scalars(
                        select(Order)
                        .where(*filters)
                        .order_by(Order.created_at.desc(), Order.id.desc())
                        .limit(limit)
                        .offset(offset)
                    )
                ).all()
            )
        return OrderListResponse(
            items=[OrderSummaryResponse(**_summary_fields(order)) for order in rows],
            total=total,
            limit=limit,
            offset=offset,
        )

    @router.get("/{order_id}", response_model=OrderDetailResponse)
    async def read_order_detail(
        order_id: str,
        bot: Bot,
        sessions: Sessions,
        cipher: Cipher,
        session_row: ActorSession,
        response: Response,
    ) -> OrderDetailResponse:
        response.headers["Cache-Control"] = "no-store"
        oid = parse_positive_int64(order_id, "invalid_order_id")
        scope = make_store_scope(bot, session_row)

        async with sessions.begin() as session:
            order = await session.scalar(
                select(Order).where(Order.bot_id == bot.id, Order.id == oid)
            )
            if order is None:
                raise HTTPException(404, detail="order_not_found")
            purchase = await session.scalar(
                select(SupplierPurchase).where(
                    SupplierPurchase.bot_id == bot.id,
                    SupplierPurchase.order_id == order.id,
                )
            )
            masked_answers: dict[str, Any] | None = None
            if order.answers_encrypted:
                try:
                    raw_answers = json.loads(cipher.decrypt(order.answers_encrypted))
                except Exception:
                    masked_answers = {"value": "***"}
                else:
                    masked_answers = _mask_answers(raw_answers)
                await record_store_audit(
                    session,
                    scope,
                    action="order_detail_viewed",
                    entity_type="order",
                    entity_id=order.id,
                    reason_code="masked_answers_viewed",
                )

            purchase_meta = (
                SupplierPurchaseMetadataResponse(
                    status=purchase.status,
                    provider_type=purchase.provider_type,
                    external_order_code=purchase.external_order_code,
                    attempts=purchase.attempts,
                    actual_cost_amount=purchase.actual_cost_amount,
                    actual_cost_currency=purchase.actual_cost_currency,
                    actual_cost_vnd=(
                        str(purchase.actual_cost_vnd)
                        if purchase.actual_cost_vnd is not None
                        else None
                    ),
                    last_error_code=purchase.last_error_code,
                    next_reconcile_at=(
                        purchase.next_reconcile_at.isoformat()
                        if purchase.next_reconcile_at is not None
                        else None
                    ),
                    called_at=(
                        purchase.called_at.isoformat() if purchase.called_at is not None else None
                    ),
                    updated_at=purchase.updated_at.isoformat(),
                )
                if purchase is not None
                else None
            )

            return OrderDetailResponse(
                **_summary_fields(order),
                locale=order.locale,
                base_currency=order.base_currency,
                exchange_rate=int(order.exchange_rate),
                was_completed=bool(order.was_completed),
                evidence_code=order.evidence_code,
                has_delivery=bool(order.delivery_encrypted),
                delivery_parts_sent=int(order.delivery_parts_sent),
                delivery_parts_total=int(order.delivery_parts_total),
                requirements_snapshot=order.requirements_snapshot,
                masked_customer_answers=masked_answers,
                allowed_actions=_allowed_actions(
                    order, purchase.status if purchase is not None else None
                ),
                supplier_purchase=purchase_meta,
                updated_at=order.updated_at.isoformat(),
            )

    @router.post("/{order_id}/deliver", response_model=FulfillmentActionResponse)
    async def deliver_order_manual(
        order_id: str,
        form: DeliverManualForm,
        bot: Bot,
        sessions: Sessions,
        cipher: Cipher,
        session_row: ActorSession,
        response: Response,
    ) -> FulfillmentActionResponse:
        response.headers["Cache-Control"] = "no-store"
        oid = parse_positive_int64(order_id, "invalid_order_id")
        scope = make_store_scope(bot, session_row)
        try:
            receipt = await deliver_manual(
                sessions,
                cipher,
                scope,
                order_id=oid,
                actor_kind="admin_web",
                actor_id=str(session_row.user_id),
                content=form.content.get_secret_value(),
                idempotency_key=form.idempotency_key,
                expected_version=form.expected_version,
            )
        except (FulfillmentError, WalletError) as exc:
            raise _map_fulfillment_error(exc) from None
        return FulfillmentActionResponse(
            order_id=str(receipt.order_id),
            order_code=receipt.order_code,
            status=receipt.status,
            delivery_status=receipt.delivery_status,
            actual_cost_vnd=(
                str(receipt.actual_cost_vnd) if receipt.actual_cost_vnd is not None else None
            ),
            profit_vnd=str(receipt.profit_vnd) if receipt.profit_vnd is not None else None,
            version=receipt.version,
            replayed=receipt.replayed,
        )

    @router.post("/{order_id}/refund", response_model=RefundActionResponse)
    async def refund_order_endpoint(
        order_id: str,
        form: RefundOrderForm,
        bot: Bot,
        sessions: Sessions,
        session_row: ActorSession,
        response: Response,
    ) -> RefundActionResponse:
        response.headers["Cache-Control"] = "no-store"
        oid = parse_positive_int64(order_id, "invalid_order_id")
        scope = make_store_scope(bot, session_row)
        try:
            receipt = await refund_order(
                sessions,
                scope,
                order_id=oid,
                actor_kind="admin_web",
                actor_id=str(session_row.user_id),
                reason=form.reason,
                idempotency_key=form.idempotency_key,
                expected_version=form.expected_version,
                recover_cost=form.recover_cost,
            )
        except (FulfillmentError, WalletError) as exc:
            raise _map_fulfillment_error(exc) from None
        return RefundActionResponse(
            order_id=str(receipt.order_id),
            order_code=receipt.order_code,
            status=receipt.status,
            refunded_vnd=str(receipt.refunded_vnd),
            transaction_id=str(receipt.transaction_id)
            if receipt.transaction_id is not None
            else "",
            recovered_cost_vnd=str(receipt.recovered_cost_vnd),
            version=receipt.version,
            replayed=receipt.replayed,
        )

    @router.post("/{order_id}/resend", response_model=ResendActionResponse)
    async def resend_order_endpoint(
        order_id: str,
        form: ResendOrderForm,
        bot: Bot,
        sessions: Sessions,
        session_row: ActorSession,
        response: Response,
    ) -> ResendActionResponse:
        response.headers["Cache-Control"] = "no-store"
        oid = parse_positive_int64(order_id, "invalid_order_id")
        scope = make_store_scope(bot, session_row)
        try:
            enqueued = await resend_delivery(
                sessions,
                scope,
                order_id=oid,
                actor_kind="admin_web",
                actor_id=str(session_row.user_id),
                idempotency_key=form.idempotency_key,
            )
        except (FulfillmentError, WalletError) as exc:
            raise _map_fulfillment_error(exc) from None
        return ResendActionResponse(order_id=str(oid), enqueued=enqueued)

    @router.post("/{order_id}/reconcile", response_model=FulfillmentActionResponse)
    async def reconcile_order_endpoint(
        order_id: str,
        form: ReconcileOrderForm,
        bot: Bot,
        sessions: Sessions,
        cipher: Cipher,
        session_row: ActorSession,
        response: Response,
    ) -> FulfillmentActionResponse:
        response.headers["Cache-Control"] = "no-store"
        oid = parse_positive_int64(order_id, "invalid_order_id")
        parsed_cost = (
            parse_nonnegative_int64(form.actual_cost_vnd, "invalid_actual_cost_vnd")
            if form.actual_cost_vnd is not None
            else None
        )
        scope = make_store_scope(bot, session_row)
        try:
            receipt = await reconcile_supplier_order(
                sessions,
                cipher,
                scope,
                order_id=oid,
                actor_user_id=session_row.user_id,
                resolution=form.resolution,
                evidence_code=form.evidence_code,
                content=form.content.get_secret_value() if form.content is not None else None,
                actual_cost_vnd=parsed_cost,
                reason=form.reason,
                idempotency_key=form.idempotency_key,
                expected_version=form.expected_version,
                recover_cost=form.recover_cost,
            )
        except (FulfillmentError, WalletError) as exc:
            raise _map_fulfillment_error(exc) from None
        return FulfillmentActionResponse(
            order_id=str(receipt.order_id),
            order_code=receipt.order_code,
            status=receipt.status,
            delivery_status=receipt.delivery_status,
            actual_cost_vnd=(
                str(receipt.actual_cost_vnd) if receipt.actual_cost_vnd is not None else None
            ),
            profit_vnd=str(receipt.profit_vnd) if receipt.profit_vnd is not None else None,
            version=receipt.version,
            replayed=receipt.replayed,
        )

    app.include_router(router)


__all__ = [
    "DeliverManualForm",
    "FulfillmentActionResponse",
    "OrderDetailResponse",
    "OrderListResponse",
    "OrderSummaryResponse",
    "ReconcileOrderForm",
    "RefundActionResponse",
    "RefundOrderForm",
    "ResendActionResponse",
    "ResendOrderForm",
    "SupplierPurchaseMetadataResponse",
    "install_order_routes",
]

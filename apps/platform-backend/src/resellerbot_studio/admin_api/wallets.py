from typing import Annotated

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Query, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from resellerbot_studio.admin_api.store import (
    get_sessions_from_request,
    make_actor_session_dep,
    make_scoped_bot_dep,
    make_store_scope,
    parse_nonzero_delta_vnd,
    parse_positive_int64,
)
from resellerbot_studio.db.admin_sessions import SessionAuthRow
from resellerbot_studio.db.models import BotInstance
from resellerbot_studio.db.store_audit import record_store_audit
from resellerbot_studio.db.wallets import (
    InsufficientBalanceError,
    WalletConflictError,
    WalletError,
    WalletValidationError,
    get_wallet,
    list_customers_with_wallets,
    list_entries,
    post_entry,
)


class CustomerSummaryResponse(BaseModel):
    bot_id: str
    telegram_user_id: str
    language: str | None
    balance_vnd: str
    deposit_code: str | None
    has_wallet: bool
    updated_at: str | None


class CustomerListResponse(BaseModel):
    items: list[CustomerSummaryResponse]
    total: int
    limit: int
    offset: int


class WalletDetailResponse(BaseModel):
    bot_id: str
    telegram_user_id: str
    balance_vnd: str
    deposit_code: str | None
    has_wallet: bool
    last_entry_seq: int
    updated_at: str | None


class WalletTransactionResponse(BaseModel):
    id: str
    bot_id: str
    telegram_user_id: str
    seq: int
    kind: str
    delta_vnd: str
    balance_after_vnd: str
    idempotency_key: str
    ref_type: str
    ref_id: str
    actor_kind: str
    actor_id: str | None
    reason: str
    created_at: str


class WalletTransactionListResponse(BaseModel):
    items: list[WalletTransactionResponse]
    total: int
    limit: int
    offset: int


class WalletAdjustmentForm(BaseModel):
    model_config = ConfigDict(extra="forbid")

    delta_vnd: int | str
    reason: str = Field(min_length=1, max_length=255)
    idempotency_key: str = Field(min_length=1, max_length=128)


class WalletAdjustmentResponse(BaseModel):
    transaction_id: str
    bot_id: str
    telegram_user_id: str
    seq: int
    kind: str
    delta_vnd: str
    balance_after_vnd: str
    idempotency_key: str
    ref_type: str
    ref_id: str
    replayed: bool


def _map_wallet_error(exc: WalletError) -> HTTPException:
    if isinstance(exc, (InsufficientBalanceError, WalletConflictError)):
        return HTTPException(409, detail=exc.code)
    if isinstance(exc, WalletValidationError):
        return HTTPException(422, detail=exc.code)
    if exc.code == "bot_not_found":
        return HTTPException(404, detail=exc.code)
    return HTTPException(400, detail=exc.code)


def install_wallet_routes(
    app: FastAPI,
    prefix: str,
    resolve_active_bot,
    resolve_session=None,
) -> None:
    """Install per-bot customer wallet listing, ledger, and adjustment endpoints."""
    router = APIRouter(prefix=prefix + "/bots/{bot_id}/customers")
    scoped_bot = make_scoped_bot_dep(resolve_active_bot)
    get_actor_session = make_actor_session_dep(resolve_session)

    Bot = Annotated[BotInstance, Depends(scoped_bot)]
    Sessions = Annotated[async_sessionmaker[AsyncSession], Depends(get_sessions_from_request)]
    ActorSession = Annotated[SessionAuthRow, Depends(get_actor_session)]

    @router.get("", response_model=CustomerListResponse)
    async def list_customers(
        bot: Bot,
        sessions: Sessions,
        session_row: ActorSession,
        response: Response,
        search: Annotated[str | None, Query(max_length=64)] = None,
        limit: Annotated[int, Query(ge=1, le=100)] = 20,
        offset: Annotated[int, Query(ge=0)] = 0,
    ) -> CustomerListResponse:
        response.headers["Cache-Control"] = "no-store"
        scope = make_store_scope(bot, session_row)
        async with sessions() as session:
            try:
                items, total = await list_customers_with_wallets(
                    session, scope, search=search, limit=limit, offset=offset
                )
            except WalletError as exc:
                raise _map_wallet_error(exc) from None
        return CustomerListResponse(
            items=[
                CustomerSummaryResponse(
                    bot_id=str(row.bot_id),
                    telegram_user_id=str(row.telegram_user_id),
                    language=row.language,
                    balance_vnd=str(row.balance_vnd),
                    deposit_code=row.deposit_code,
                    has_wallet=row.has_wallet,
                    updated_at=row.updated_at.isoformat() if row.updated_at is not None else None,
                )
                for row in items
            ],
            total=total,
            limit=limit,
            offset=offset,
        )

    @router.get("/{user_id}/wallet", response_model=WalletDetailResponse)
    async def read_customer_wallet(
        user_id: str,
        bot: Bot,
        sessions: Sessions,
        session_row: ActorSession,
        response: Response,
    ) -> WalletDetailResponse:
        response.headers["Cache-Control"] = "no-store"
        uid = parse_positive_int64(user_id, "invalid_user_id")
        scope = make_store_scope(bot, session_row)
        async with sessions() as session:
            try:
                snapshot = await get_wallet(session, scope, uid)
            except WalletError as exc:
                raise _map_wallet_error(exc) from None
        if snapshot is None:
            return WalletDetailResponse(
                bot_id=str(bot.id),
                telegram_user_id=str(uid),
                balance_vnd="0",
                deposit_code=None,
                has_wallet=False,
                last_entry_seq=0,
                updated_at=None,
            )
        return WalletDetailResponse(
            bot_id=str(snapshot.bot_id),
            telegram_user_id=str(snapshot.telegram_user_id),
            balance_vnd=str(snapshot.balance_vnd),
            deposit_code=snapshot.deposit_code,
            has_wallet=True,
            last_entry_seq=snapshot.last_entry_seq,
            updated_at=snapshot.updated_at.isoformat(),
        )

    @router.get("/{user_id}/transactions", response_model=WalletTransactionListResponse)
    async def list_customer_transactions(
        user_id: str,
        bot: Bot,
        sessions: Sessions,
        session_row: ActorSession,
        response: Response,
        limit: Annotated[int, Query(ge=1, le=100)] = 20,
        offset: Annotated[int, Query(ge=0)] = 0,
    ) -> WalletTransactionListResponse:
        response.headers["Cache-Control"] = "no-store"
        uid = parse_positive_int64(user_id, "invalid_user_id")
        scope = make_store_scope(bot, session_row)
        async with sessions() as session:
            try:
                rows, total = await list_entries(session, scope, uid, limit=limit, offset=offset)
            except WalletError as exc:
                raise _map_wallet_error(exc) from None
        return WalletTransactionListResponse(
            items=[
                WalletTransactionResponse(
                    id=str(tx.id),
                    bot_id=str(tx.bot_id),
                    telegram_user_id=str(tx.telegram_user_id),
                    seq=tx.seq,
                    kind=tx.kind,
                    delta_vnd=str(tx.delta_vnd),
                    balance_after_vnd=str(tx.balance_after_vnd),
                    idempotency_key=tx.idempotency_key,
                    ref_type=tx.ref_type,
                    ref_id=tx.ref_id,
                    actor_kind=tx.actor_kind,
                    actor_id=tx.actor_id,
                    reason=tx.reason,
                    created_at=tx.created_at.isoformat(),
                )
                for tx in rows
            ],
            total=total,
            limit=limit,
            offset=offset,
        )

    @router.post("/{user_id}/adjustments", response_model=WalletAdjustmentResponse)
    async def create_wallet_adjustment(
        user_id: str,
        form: WalletAdjustmentForm,
        bot: Bot,
        sessions: Sessions,
        session_row: ActorSession,
        response: Response,
    ) -> WalletAdjustmentResponse:
        response.headers["Cache-Control"] = "no-store"
        uid = parse_positive_int64(user_id, "invalid_user_id")
        delta = parse_nonzero_delta_vnd(form.delta_vnd)
        reason = form.reason.strip()
        idem_key = form.idempotency_key.strip()
        if not reason:
            raise HTTPException(422, detail="invalid_reason")
        if not idem_key:
            raise HTTPException(422, detail="invalid_idempotency_key")
        scope = make_store_scope(bot, session_row)

        async with sessions.begin() as session:
            try:
                receipt = await post_entry(
                    session,
                    scope,
                    uid,
                    kind="adjustment",
                    delta_vnd=delta,
                    idempotency_key=idem_key,
                    ref_type="manual_adjustment",
                    ref_id=idem_key,
                    actor_kind="admin_web",
                    actor_id=str(session_row.user_id),
                    reason=reason,
                )
                if not receipt.replayed:
                    await record_store_audit(
                        session,
                        scope,
                        action="wallet_adjusted",
                        entity_type="wallet",
                        entity_id=str(uid),
                        reason_code=reason[:64],
                        delta_vnd=delta,
                    )
            except WalletError as exc:
                raise _map_wallet_error(exc) from None

        return WalletAdjustmentResponse(
            transaction_id=str(receipt.transaction_id),
            bot_id=str(receipt.bot_id),
            telegram_user_id=str(receipt.telegram_user_id),
            seq=receipt.seq,
            kind=receipt.kind,
            delta_vnd=str(receipt.delta_vnd),
            balance_after_vnd=str(receipt.balance_after_vnd),
            idempotency_key=receipt.idempotency_key,
            ref_type=receipt.ref_type,
            ref_id=receipt.ref_id,
            replayed=receipt.replayed,
        )

    app.include_router(router)


__all__ = [
    "CustomerListResponse",
    "CustomerSummaryResponse",
    "WalletAdjustmentForm",
    "WalletAdjustmentResponse",
    "WalletDetailResponse",
    "WalletTransactionListResponse",
    "WalletTransactionResponse",
    "install_wallet_routes",
]

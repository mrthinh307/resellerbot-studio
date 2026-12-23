import logging
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, SecretStr, StrictBool, StrictInt
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from resellerbot_studio.admin_api.auth import COOKIE_NAME
from resellerbot_studio.db.admin_sessions import SessionAuthRow
from resellerbot_studio.db.banking import (
    BankAccountInUseError,
    BankEventConflictError,
    BankEventView,
    BankingError,
    BankSettingsConflictError,
    BankSettingsView,
    bank_event_to_view,
    get_bank_event,
    get_bank_settings,
    list_bank_events,
    save_bank_settings,
)
from resellerbot_studio.db.models import BotInstance
from resellerbot_studio.security.secrets import SecretCipher
from resellerbot_studio.store.scope import INT64_MAX, StoreScope
from resellerbot_studio.store.sepay import (
    MAX_WEBHOOK_BODY_BYTES,
    WebhookAuthError,
    WebhookPayloadError,
    process_sepay_webhook,
    resolve_bank_event,
)

logger = logging.getLogger(__name__)


class BankSettingsUpdateForm(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_version: StrictInt = Field(ge=0)
    environment: Literal["test", "live"] = "test"
    bank_code: str = Field(default="", max_length=32)
    account_number: str = Field(default="", max_length=64)
    account_name: str = Field(default="", max_length=120)
    webhook_secret: SecretStr | None = Field(default=None, max_length=512)
    clear_webhook_secret: StrictBool = False
    is_enabled: StrictBool = False


class BankSettingsResponse(BaseModel):
    bot_id: str
    provider: str
    environment: str
    bank_code: str
    account_number: str
    account_name: str
    is_enabled: bool
    has_webhook_secret: bool
    version: int
    webhook_url: str | None
    updated_at: str | None


class BankEventResponse(BaseModel):
    id: str
    bot_id: str
    provider: str
    environment: str
    provider_transaction_id: str
    amount_vnd: str
    account_number: str
    bank_code: str
    detected_code: str | None
    transferred_at: str
    status: str
    reason_code: str
    matched_topup_id: str | None
    matched_user_id: str | None
    wallet_transaction_id: str | None
    resolved_by_user_id: int | None
    resolution_reason: str
    resolved_at: str | None
    created_at: str


class BankEventListResponse(BaseModel):
    items: list[BankEventResponse]
    total: int
    limit: int
    offset: int


class BankEventResolveForm(BaseModel):
    model_config = ConfigDict(extra="forbid")

    decision: Literal["credit", "reject"]
    telegram_user_id: int | str | None = None
    reason: str = Field(min_length=1, max_length=255)
    idempotency_key: str = Field(min_length=1, max_length=128)


def _settings_response(view: BankSettingsView) -> BankSettingsResponse:
    return BankSettingsResponse(
        bot_id=str(view.bot_id),
        provider=view.provider,
        environment=view.environment,
        bank_code=view.bank_code,
        account_number=view.account_number,
        account_name=view.account_name,
        is_enabled=view.is_enabled,
        has_webhook_secret=view.has_webhook_secret,
        version=view.version,
        webhook_url=view.webhook_url,
        updated_at=view.updated_at.isoformat() if view.updated_at is not None else None,
    )


def _event_response(view: BankEventView) -> BankEventResponse:
    return BankEventResponse(
        id=str(view.id),
        bot_id=str(view.bot_id),
        provider=view.provider,
        environment=view.environment,
        provider_transaction_id=view.provider_transaction_id,
        amount_vnd=str(view.amount_vnd),
        account_number=view.account_number,
        bank_code=view.bank_code,
        detected_code=view.detected_code,
        transferred_at=view.transferred_at.isoformat(),
        status=view.status,
        reason_code=view.reason_code,
        matched_topup_id=str(view.matched_topup_id) if view.matched_topup_id is not None else None,
        matched_user_id=str(view.matched_user_id) if view.matched_user_id is not None else None,
        wallet_transaction_id=(
            str(view.wallet_transaction_id) if view.wallet_transaction_id is not None else None
        ),
        resolved_by_user_id=view.resolved_by_user_id,
        resolution_reason=view.resolution_reason,
        resolved_at=view.resolved_at.isoformat() if view.resolved_at is not None else None,
        created_at=view.created_at.isoformat(),
    )


def _parse_telegram_user_id(value: int | str | None) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool):
        raise HTTPException(400, detail="invalid_user_id")
    if isinstance(value, int):
        uid = value
    elif isinstance(value, str):
        stripped = value.strip()
        if not (stripped.isascii() and stripped.isdigit()):
            raise HTTPException(400, detail="invalid_user_id")
        uid = int(stripped)
    else:
        raise HTTPException(400, detail="invalid_user_id")
    if uid <= 0 or uid > INT64_MAX:
        raise HTTPException(400, detail="invalid_user_id")
    return uid


def _banking_error_status(error: BankingError) -> int:
    if isinstance(
        error, (BankSettingsConflictError, BankAccountInUseError, BankEventConflictError)
    ):
        return 409
    if error.code in {"bot_not_found", "bank_event_not_found", "customer_not_found"}:
        return 404
    return 400


async def _read_bounded_body(request: Request, max_bytes: int) -> bytes:
    chunks: list[bytes] = []
    total = 0
    async for chunk in request.stream():
        if not chunk:
            continue
        total += len(chunk)
        if total > max_bytes:
            raise WebhookPayloadError("payload_too_large", "Webhook body exceeds size limit.")
        chunks.append(chunk)
    return b"".join(chunks)


def install_banking_routes(
    app: FastAPI,
    prefix: str,
    resolve_active_bot,
    *,
    public_webhook_base_url: str | None = None,
    resolve_session=None,
) -> None:
    """Install per-bot bank settings, review queue, and SePay webhook endpoints."""
    admin_router = APIRouter(prefix=prefix + "/bots/{bot_id}")

    @app.exception_handler(BankingError)
    async def banking_error(_request: Request, error: BankingError):
        return JSONResponse(
            {"detail": error.code},
            status_code=_banking_error_status(error),
            headers={"Cache-Control": "no-store"},
        )

    def scoped_bot(
        bot_id: int, active: Annotated[BotInstance, Depends(resolve_active_bot)]
    ) -> BotInstance:
        if bot_id != active.id:
            raise HTTPException(404, detail="bot_not_found")
        return active

    def get_sessions(request: Request) -> async_sessionmaker[AsyncSession]:
        sessions = getattr(request.app.state, "sessions", None)
        if sessions is not None:
            return sessions
        worker = getattr(request.app.state, "store_worker", None)
        worker_sessions = getattr(worker, "_sessions", None)
        if worker_sessions is not None:
            return worker_sessions
        raise HTTPException(500, detail="sessions_unavailable")

    def get_cipher(request: Request) -> SecretCipher:
        return request.app.state.cipher

    async def get_actor_session(request: Request) -> SessionAuthRow:
        if resolve_session is not None:
            return await resolve_session(request, request.app.state.admin_auth)
        return await request.app.state.admin_auth.require_session(request.cookies.get(COOKIE_NAME))

    Bot = Annotated[BotInstance, Depends(scoped_bot)]
    Sessions = Annotated[async_sessionmaker[AsyncSession], Depends(get_sessions)]
    Cipher = Annotated[SecretCipher, Depends(get_cipher)]
    ActorSession = Annotated[SessionAuthRow, Depends(get_actor_session)]

    def _scope(bot: BotInstance, session_row: SessionAuthRow) -> StoreScope:
        return StoreScope(
            bot_id=bot.id,
            tenant_id=bot.tenant_id,
            actor_kind="admin_web",
            actor_id=str(session_row.user_id),
        )

    @admin_router.get("/bank-settings", response_model=BankSettingsResponse)
    async def read_bank_settings(
        bot: Bot, sessions: Sessions, session_row: ActorSession, response: Response
    ) -> BankSettingsResponse:
        response.headers["Cache-Control"] = "no-store"
        async with sessions() as session:
            view = await get_bank_settings(
                session,
                _scope(bot, session_row),
                public_webhook_base_url=public_webhook_base_url,
            )
        return _settings_response(view)

    @admin_router.put("/bank-settings", response_model=BankSettingsResponse)
    async def update_bank_settings(
        form: BankSettingsUpdateForm,
        bot: Bot,
        sessions: Sessions,
        cipher: Cipher,
        session_row: ActorSession,
        response: Response,
    ) -> BankSettingsResponse:
        response.headers["Cache-Control"] = "no-store"
        raw_secret = (
            form.webhook_secret.get_secret_value() if form.webhook_secret is not None else None
        )
        async with sessions.begin() as session:
            view = await save_bank_settings(
                session,
                _scope(bot, session_row),
                cipher,
                expected_version=form.expected_version,
                environment=form.environment,
                bank_code=form.bank_code,
                account_number=form.account_number,
                account_name=form.account_name,
                webhook_secret=raw_secret,
                clear_webhook_secret=form.clear_webhook_secret,
                is_enabled=form.is_enabled,
                actor_user_id=session_row.user_id,
                public_webhook_base_url=public_webhook_base_url,
            )
        return _settings_response(view)

    @admin_router.get("/bank-events", response_model=BankEventListResponse)
    async def get_bank_events(
        bot: Bot,
        sessions: Sessions,
        session_row: ActorSession,
        response: Response,
        status: Annotated[str | None, Query(max_length=24)] = None,
        reason_code: Annotated[str | None, Query(max_length=64)] = None,
        limit: Annotated[int, Query(ge=1, le=100)] = 50,
        offset: Annotated[int, Query(ge=0)] = 0,
    ) -> BankEventListResponse:
        response.headers["Cache-Control"] = "no-store"
        async with sessions() as session:
            items, total = await list_bank_events(
                session,
                _scope(bot, session_row),
                status=status,
                reason_code=reason_code,
                limit=limit,
                offset=offset,
            )
        return BankEventListResponse(
            items=[_event_response(item) for item in items],
            total=total,
            limit=limit,
            offset=offset,
        )

    @admin_router.get("/bank-events/{event_id}", response_model=BankEventResponse)
    async def read_bank_event(
        event_id: int,
        bot: Bot,
        sessions: Sessions,
        response: Response,
    ) -> BankEventResponse:
        response.headers["Cache-Control"] = "no-store"
        async with sessions() as session:
            row = await get_bank_event(session, bot.id, event_id)
        if row is None:
            raise HTTPException(404, detail="bank_event_not_found")
        return _event_response(bank_event_to_view(row))

    @admin_router.post("/bank-events/{event_id}/resolve", response_model=BankEventResponse)
    async def resolve_event(
        event_id: int,
        form: BankEventResolveForm,
        bot: Bot,
        sessions: Sessions,
        session_row: ActorSession,
        response: Response,
    ) -> BankEventResponse:
        response.headers["Cache-Control"] = "no-store"
        parsed_uid = _parse_telegram_user_id(form.telegram_user_id)
        view = await resolve_bank_event(
            sessions,
            _scope(bot, session_row),
            event_id=event_id,
            decision=form.decision,
            telegram_user_id=parsed_uid,
            reason=form.reason,
            actor_user_id=session_row.user_id,
            idempotency_key=form.idempotency_key,
        )
        return _event_response(view)

    app.include_router(admin_router)

    @app.post("/webhooks/bank/sepay/{bot_id}")
    async def sepay_webhook(bot_id: int, request: Request) -> JSONResponse:
        if bot_id <= 0 or bot_id > INT64_MAX:
            return JSONResponse(
                {"detail": "invalid_signature"},
                status_code=401,
                headers={"Cache-Control": "no-store"},
            )
        try:
            raw_body = await _read_bounded_body(request, MAX_WEBHOOK_BODY_BYTES)
            sessions = get_sessions(request)
            cipher = get_cipher(request)
            await process_sepay_webhook(
                sessions,
                cipher,
                bot_id=bot_id,
                raw_body=raw_body,
                signature_header=request.headers.get("X-SePay-Signature"),
                timestamp_header=request.headers.get("X-SePay-Timestamp"),
            )
        except WebhookAuthError:
            return JSONResponse(
                {"detail": "invalid_signature"},
                status_code=401,
                headers={"Cache-Control": "no-store"},
            )
        except WebhookPayloadError as exc:
            status_code = 413 if exc.code == "payload_too_large" else 400
            return JSONResponse(
                {"detail": exc.code},
                status_code=status_code,
                headers={"Cache-Control": "no-store"},
            )
        except Exception as exc:
            logger.error(
                "SePay webhook processing failed for bot %s (%s).", bot_id, type(exc).__name__
            )
            return JSONResponse(
                {"detail": "temporary_error"},
                status_code=503,
                headers={"Cache-Control": "no-store"},
            )
        return JSONResponse(
            {"success": True},
            status_code=200,
            headers={"Cache-Control": "no-store"},
        )


__all__ = [
    "BankEventListResponse",
    "BankEventResolveForm",
    "BankEventResponse",
    "BankSettingsResponse",
    "BankSettingsUpdateForm",
    "install_banking_routes",
]

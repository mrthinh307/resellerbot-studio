from typing import Annotated

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field, SecretStr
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
from resellerbot_studio.db.inventory import (
    MAX_IMPORT_LINES,
    InventoryError,
    InventoryModeError,
    InventoryValidationError,
    get_inventory_summary,
    import_items,
)
from resellerbot_studio.db.models import BotInstance
from resellerbot_studio.security.secrets import SecretCipher


class InventoryBatchSummaryResponse(BaseModel):
    batch_key: str
    total_count: int
    available_count: int
    reserved_count: int
    sold_count: int
    unit_cost_vnd: str
    created_at: str


class InventoryProductSummaryResponse(BaseModel):
    product_id: str
    product_name_vi: str
    product_name_en: str
    fulfillment_mode: str
    available_count: int
    reserved_count: int
    sold_count: int
    recent_batches: list[InventoryBatchSummaryResponse]


class InventoryListResponse(BaseModel):
    items: list[InventoryProductSummaryResponse]
    total: int
    limit: int
    offset: int


class InventoryImportForm(BaseModel):
    model_config = ConfigDict(extra="forbid")

    product_id: int | str
    lines: list[SecretStr] = Field(min_length=1, max_length=MAX_IMPORT_LINES)
    unit_cost_vnd: int | str
    batch_key: str = Field(min_length=1, max_length=64)


class InventoryImportResponse(BaseModel):
    product_id: str
    batch_key: str
    imported_count: int
    duplicate_count: int
    skipped_empty_count: int
    total_available: int


def _map_inventory_error(exc: InventoryError) -> HTTPException:
    if isinstance(exc, InventoryModeError):
        return HTTPException(409, detail=exc.code)
    if isinstance(exc, InventoryValidationError):
        return HTTPException(422, detail=exc.code)
    if exc.code in {"bot_not_found", "product_not_found"}:
        return HTTPException(404, detail=exc.code)
    return HTTPException(400, detail=exc.code)


def install_inventory_routes(
    app: FastAPI,
    prefix: str,
    resolve_active_bot,
    resolve_session=None,
) -> None:
    """Install per-bot inventory summary and bulk encrypted import endpoints."""
    router = APIRouter(prefix=prefix + "/bots/{bot_id}/inventory")
    scoped_bot = make_scoped_bot_dep(resolve_active_bot)
    get_actor_session = make_actor_session_dep(resolve_session)

    def get_cipher(request: Request) -> SecretCipher:
        return request.app.state.cipher

    def get_hmac_key(request: Request) -> str:
        key = getattr(request.app.state, "inventory_hmac_key", None)
        if not key:
            raise HTTPException(500, detail="inventory_hmac_unavailable")
        return str(key)

    Bot = Annotated[BotInstance, Depends(scoped_bot)]
    Sessions = Annotated[async_sessionmaker[AsyncSession], Depends(get_sessions_from_request)]
    Cipher = Annotated[SecretCipher, Depends(get_cipher)]
    HmacKey = Annotated[str, Depends(get_hmac_key)]
    ActorSession = Annotated[SessionAuthRow, Depends(get_actor_session)]

    @router.get("", response_model=InventoryListResponse)
    async def list_inventory(
        bot: Bot,
        sessions: Sessions,
        session_row: ActorSession,
        response: Response,
        product_id: Annotated[str | None, Query(max_length=24)] = None,
        limit: Annotated[int, Query(ge=1, le=100)] = 50,
        offset: Annotated[int, Query(ge=0)] = 0,
    ) -> InventoryListResponse:
        response.headers["Cache-Control"] = "no-store"
        parsed_pid = (
            parse_positive_int64(product_id, "invalid_product_id")
            if product_id is not None and product_id.strip()
            else None
        )
        scope = make_store_scope(bot, session_row)
        async with sessions() as session:
            try:
                rows, total = await get_inventory_summary(
                    session, scope, product_id=parsed_pid, limit=limit, offset=offset
                )
            except InventoryError as exc:
                raise _map_inventory_error(exc) from None

        return InventoryListResponse(
            items=[
                InventoryProductSummaryResponse(
                    product_id=str(row.product_id),
                    product_name_vi=row.product_name_vi,
                    product_name_en=row.product_name_en,
                    fulfillment_mode=row.fulfillment_mode,
                    available_count=row.available_count,
                    reserved_count=row.reserved_count,
                    sold_count=row.sold_count,
                    recent_batches=[
                        InventoryBatchSummaryResponse(
                            batch_key=b.batch_key,
                            total_count=b.total_count,
                            available_count=b.available_count,
                            reserved_count=b.reserved_count,
                            sold_count=b.sold_count,
                            unit_cost_vnd=str(b.unit_cost_vnd),
                            created_at=b.created_at.isoformat(),
                        )
                        for b in row.recent_batches
                    ],
                )
                for row in rows
            ],
            total=total,
            limit=limit,
            offset=offset,
        )

    @router.post("/import", response_model=InventoryImportResponse)
    async def import_inventory_batch(
        form: InventoryImportForm,
        bot: Bot,
        sessions: Sessions,
        cipher: Cipher,
        hmac_key: HmacKey,
        session_row: ActorSession,
        response: Response,
    ) -> InventoryImportResponse:
        response.headers["Cache-Control"] = "no-store"
        pid = parse_positive_int64(form.product_id, "invalid_product_id")
        unit_cost = parse_nonnegative_int64(form.unit_cost_vnd, "invalid_unit_cost_vnd")
        raw_lines = [line.get_secret_value() for line in form.lines]
        scope = make_store_scope(bot, session_row)

        try:
            result = await import_items(
                sessions,
                cipher,
                hmac_key,
                scope,
                product_id=pid,
                lines=raw_lines,
                unit_cost_vnd=unit_cost,
                batch_key=form.batch_key,
            )
        except InventoryError as exc:
            raise _map_inventory_error(exc) from None

        return InventoryImportResponse(
            product_id=str(result.product_id),
            batch_key=result.batch_key,
            imported_count=result.imported_count,
            duplicate_count=result.duplicate_count,
            skipped_empty_count=result.skipped_empty_count,
            total_available=result.total_available,
        )

    app.include_router(router)


__all__ = [
    "InventoryBatchSummaryResponse",
    "InventoryImportForm",
    "InventoryImportResponse",
    "InventoryListResponse",
    "InventoryProductSummaryResponse",
    "install_inventory_routes",
]

from datetime import UTC, date, datetime, timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Query, Request, Response
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from resellerbot_studio.admin_api.auth import COOKIE_NAME
from resellerbot_studio.db.admin_sessions import SessionAuthRow
from resellerbot_studio.db.models import BotInstance
from resellerbot_studio.db.store_reports import VN_TZ, operational_health, overview
from resellerbot_studio.store.scope import INT64_MAX, StoreScope


class DailyReportPointResponse(BaseModel):
    date: str
    supplier_revenue_vnd: str
    own_revenue_vnd: str
    net_revenue_vnd: str
    gross_profit_vnd: str
    order_count: int
    refunded_count: int


class OperationalHealthResponse(BaseModel):
    ledger_discrepancy_count: int
    paid_unsettled_orders_count: int
    needs_reconciliation_orders_count: int
    expired_lease_jobs_count: int
    needs_attention_jobs_count: int
    expired_reservations_count: int
    pending_bank_reviews_count: int
    missing_owner_alert_target: bool


class StoreOverviewResponse(BaseModel):
    start_date: str
    end_date: str
    source: str
    timezone: str
    currency: str
    gross_revenue_vnd: str
    refunded_revenue_vnd: str
    net_revenue_vnd: str
    actual_cost_vnd: str
    recovered_cost_vnd: str
    gross_profit_vnd: str
    missing_cost_orders: int
    order_counts: dict[str, int]
    orders_created_count: int
    refunds_in_period_count: int
    daily: list[DailyReportPointResponse]
    health: OperationalHealthResponse


def make_store_scope(bot: BotInstance, session_row: SessionAuthRow) -> StoreScope:
    return StoreScope(
        bot_id=bot.id,
        tenant_id=bot.tenant_id,
        actor_kind="admin_web",
        actor_id=str(session_row.user_id),
    )


def make_scoped_bot_dep(resolve_active_bot):
    def scoped_bot(
        bot_id: int, active: Annotated[BotInstance, Depends(resolve_active_bot)]
    ) -> BotInstance:
        if bot_id != active.id:
            raise HTTPException(404, detail="bot_not_found")
        return active

    return scoped_bot


def get_sessions_from_request(request: Request) -> async_sessionmaker[AsyncSession]:
    sessions = getattr(request.app.state, "sessions", None)
    if sessions is not None:
        return sessions
    worker = getattr(request.app.state, "store_worker", None)
    worker_sessions = getattr(worker, "_sessions", None)
    if worker_sessions is not None:
        return worker_sessions
    raise HTTPException(500, detail="sessions_unavailable")


def make_actor_session_dep(resolve_session):
    async def get_actor_session(request: Request) -> SessionAuthRow:
        if resolve_session is not None:
            return await resolve_session(request, request.app.state.admin_auth)
        return await request.app.state.admin_auth.require_session(request.cookies.get(COOKIE_NAME))

    return get_actor_session


def parse_positive_int64(value: int | str, detail: str = "invalid_id") -> int:
    if isinstance(value, bool):
        raise HTTPException(422, detail=detail)
    if isinstance(value, int):
        parsed = value
    elif isinstance(value, str):
        cleaned = value.strip()
        if not (cleaned.isascii() and cleaned.isdigit()):
            raise HTTPException(422, detail=detail)
        parsed = int(cleaned)
    else:
        raise HTTPException(422, detail=detail)
    if parsed <= 0 or parsed > INT64_MAX:
        raise HTTPException(422, detail=detail)
    return parsed


def parse_nonnegative_int64(value: int | str, detail: str = "invalid_amount") -> int:
    if isinstance(value, bool):
        raise HTTPException(422, detail=detail)
    if isinstance(value, int):
        parsed = value
    elif isinstance(value, str):
        cleaned = value.strip()
        if not (cleaned.isascii() and cleaned.isdigit()):
            raise HTTPException(422, detail=detail)
        parsed = int(cleaned)
    else:
        raise HTTPException(422, detail=detail)
    if parsed < 0 or parsed > INT64_MAX:
        raise HTTPException(422, detail=detail)
    return parsed


def parse_nonzero_delta_vnd(value: int | str) -> int:
    if isinstance(value, bool):
        raise HTTPException(422, detail="invalid_delta_vnd")
    if isinstance(value, int):
        parsed = value
    elif isinstance(value, str):
        cleaned = value.strip()
        if cleaned.startswith(("+", "-")):
            sign = -1 if cleaned[0] == "-" else 1
            digits = cleaned[1:]
        else:
            sign = 1
            digits = cleaned
        if not (digits.isascii() and digits.isdigit()):
            raise HTTPException(422, detail="invalid_delta_vnd")
        parsed = sign * int(digits)
    else:
        raise HTTPException(422, detail="invalid_delta_vnd")
    if parsed == 0 or parsed < -INT64_MAX or parsed > INT64_MAX:
        raise HTTPException(422, detail="invalid_delta_vnd")
    return parsed


def install_store_routes(
    app: FastAPI,
    prefix: str,
    resolve_active_bot,
    resolve_session=None,
) -> None:
    """Install Store overview and operational health endpoints."""
    router = APIRouter(prefix=prefix + "/bots/{bot_id}")
    scoped_bot = make_scoped_bot_dep(resolve_active_bot)
    get_actor_session = make_actor_session_dep(resolve_session)

    Bot = Annotated[BotInstance, Depends(scoped_bot)]
    Sessions = Annotated[async_sessionmaker[AsyncSession], Depends(get_sessions_from_request)]
    ActorSession = Annotated[SessionAuthRow, Depends(get_actor_session)]

    @router.get("/overview", response_model=StoreOverviewResponse)
    async def read_store_overview(
        bot: Bot,
        sessions: Sessions,
        session_row: ActorSession,
        response: Response,
        start_date: Annotated[date | None, Query()] = None,
        end_date: Annotated[date | None, Query()] = None,
        source: Literal["all", "supplier", "own"] = "all",
    ) -> StoreOverviewResponse:
        response.headers["Cache-Control"] = "no-store"
        today_vn = datetime.now(UTC).astimezone(VN_TZ).date()
        resolved_end = end_date or today_vn
        resolved_start = start_date or (resolved_end - timedelta(days=29))
        scope = make_store_scope(bot, session_row)

        async with sessions() as session:
            try:
                report = await overview(
                    session,
                    scope,
                    start_date=resolved_start,
                    end_date=resolved_end,
                    source=source,
                )
            except ValueError as exc:
                code = str(exc)
                if code == "bot_not_found":
                    raise HTTPException(404, detail=code) from None
                raise HTTPException(422, detail=code) from None
            health = await operational_health(session, scope)

        daily_raw = report["daily"]
        assert isinstance(daily_raw, list)
        order_counts = report["order_counts"]
        assert isinstance(order_counts, dict)

        return StoreOverviewResponse(
            start_date=str(report["start_date"]),
            end_date=str(report["end_date"]),
            source=str(report["source"]),
            timezone=str(report["timezone"]),
            currency="VND",
            gross_revenue_vnd=str(report["gross_revenue_vnd"]),
            refunded_revenue_vnd=str(report["refunded_revenue_vnd"]),
            net_revenue_vnd=str(report["net_revenue_vnd"]),
            actual_cost_vnd=str(report["actual_cost_vnd"]),
            recovered_cost_vnd=str(report["recovered_cost_vnd"]),
            gross_profit_vnd=str(report["gross_profit_vnd"]),
            missing_cost_orders=int(report["missing_cost_orders"]),
            order_counts={str(k): int(v) for k, v in order_counts.items()},
            orders_created_count=int(report["orders_created_count"]),
            refunds_in_period_count=int(report["refunds_in_period_count"]),
            daily=[
                DailyReportPointResponse(
                    date=str(day["date"]),
                    supplier_revenue_vnd=str(day["supplier_revenue_vnd"]),
                    own_revenue_vnd=str(day["own_revenue_vnd"]),
                    net_revenue_vnd=str(day["net_revenue_vnd"]),
                    gross_profit_vnd=str(day["gross_profit_vnd"]),
                    order_count=int(day["order_count"]),
                    refunded_count=int(day["refunded_count"]),
                )
                for day in daily_raw
            ],
            health=OperationalHealthResponse(
                ledger_discrepancy_count=int(health["ledger_discrepancy_count"]),
                paid_unsettled_orders_count=int(health["paid_unsettled_orders_count"]),
                needs_reconciliation_orders_count=int(health["needs_reconciliation_orders_count"]),
                expired_lease_jobs_count=int(health["expired_lease_jobs_count"]),
                needs_attention_jobs_count=int(health["needs_attention_jobs_count"]),
                expired_reservations_count=int(health["expired_reservations_count"]),
                pending_bank_reviews_count=int(health["pending_bank_reviews_count"]),
                missing_owner_alert_target=bool(health["missing_owner_alert_target"]),
            ),
        )

    app.include_router(router)


__all__ = [
    "DailyReportPointResponse",
    "OperationalHealthResponse",
    "StoreOverviewResponse",
    "get_sessions_from_request",
    "install_store_routes",
    "make_actor_session_dep",
    "make_scoped_bot_dep",
    "make_store_scope",
    "parse_nonnegative_int64",
    "parse_nonzero_delta_vnd",
    "parse_positive_int64",
]

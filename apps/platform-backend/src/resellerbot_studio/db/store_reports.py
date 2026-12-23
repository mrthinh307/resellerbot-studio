from datetime import UTC, date, datetime, timedelta, timezone, tzinfo
from typing import Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from resellerbot_studio.db.models import (
    BankEvent,
    BotInstance,
    BotSetting,
    InventoryItem,
    Order,
    StoreJob,
)
from resellerbot_studio.db.wallets import reconcile_wallet_ledger
from resellerbot_studio.store.scope import StoreScope

try:
    VN_TZ: tzinfo = ZoneInfo("Asia/Ho_Chi_Minh")
except (ZoneInfoNotFoundError, KeyError, ValueError):
    VN_TZ = timezone(timedelta(hours=7))

MAX_RANGE_DAYS = 366
_ALLOWED_SOURCES: frozenset[str] = frozenset({"all", "supplier", "own"})
_ORDER_STATUSES: tuple[str, ...] = ("pending", "processing", "completed", "failed", "refunded")


def _ensure_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def resolve_timezone(tz: str) -> tzinfo:
    cleaned = tz.strip()
    if cleaned == "Asia/Ho_Chi_Minh":
        return VN_TZ
    try:
        return ZoneInfo(cleaned)
    except (ZoneInfoNotFoundError, KeyError, ValueError):
        raise ValueError("invalid_timezone") from None


def local_date_bounds_utc(
    start_date: date, end_date: date, tz: str = "Asia/Ho_Chi_Minh"
) -> tuple[datetime, datetime, tzinfo]:
    """Convert inclusive local dates [start_date, end_date] to half-open UTC [start, end)."""
    if end_date < start_date:
        raise ValueError("invalid_date_range")
    span_days = (end_date - start_date).days + 1
    if span_days > MAX_RANGE_DAYS:
        raise ValueError("date_range_too_large")
    zone = resolve_timezone(tz)
    start_local = datetime(start_date.year, start_date.month, start_date.day, tzinfo=zone)
    end_next = end_date + timedelta(days=1)
    end_local = datetime(end_next.year, end_next.month, end_next.day, tzinfo=zone)
    return start_local.astimezone(UTC), end_local.astimezone(UTC), zone


async def _verify_bot_scope(session: AsyncSession, scope: StoreScope) -> BotInstance:
    bot = await session.scalar(
        select(BotInstance).where(
            BotInstance.id == scope.bot_id,
            BotInstance.tenant_id == scope.tenant_id,
        )
    )
    if bot is None:
        raise ValueError("bot_not_found")
    return bot


async def overview(
    session: AsyncSession,
    scope: StoreScope,
    *,
    start_date: date,
    end_date: date,
    source: Literal["all", "supplier", "own"] = "all",
    tz: str = "Asia/Ho_Chi_Minh",
) -> dict[str, object]:
    """Aggregate Store KPIs and zero-filled daily series without any fan-out joins."""
    if source not in _ALLOWED_SOURCES:
        raise ValueError("invalid_source")
    await _verify_bot_scope(session, scope)
    start_utc, end_utc, zone = local_date_bounds_utc(start_date, end_date, tz)

    # Widen SQL pre-filter by +-1 day to avoid SQLite string offset mismatches;
    # exact half-open [start_utc, end_utc) filtering happens in Python below.
    sql_lo = start_utc - timedelta(days=1)
    sql_hi = end_utc + timedelta(days=1)

    stmt = select(
        Order.status,
        Order.source_origin,
        Order.total_vnd,
        Order.actual_cost_vnd,
        Order.recovered_cost_vnd,
        Order.was_completed,
        Order.created_at,
        Order.completed_at,
        Order.refunded_at,
    ).where(
        Order.bot_id == scope.bot_id,
        or_(
            (Order.created_at >= sql_lo) & (Order.created_at < sql_hi),
            (Order.completed_at >= sql_lo) & (Order.completed_at < sql_hi),
            (Order.refunded_at >= sql_lo) & (Order.refunded_at < sql_hi),
        ),
    )
    if source != "all":
        stmt = stmt.where(Order.source_origin == source)

    rows = (await session.execute(stmt)).all()

    daily_map: dict[str, dict[str, object]] = {}
    cursor = start_date
    while cursor <= end_date:
        key = cursor.isoformat()
        daily_map[key] = {
            "date": key,
            "supplier_revenue_vnd": 0,
            "own_revenue_vnd": 0,
            "net_revenue_vnd": 0,
            "gross_profit_vnd": 0,
            "order_count": 0,
            "refunded_count": 0,
        }
        cursor += timedelta(days=1)

    order_counts: dict[str, int] = {status: 0 for status in _ORDER_STATUSES}
    gross_revenue_vnd = 0
    refunded_revenue_vnd = 0
    actual_cost_vnd = 0
    recovered_cost_vnd = 0
    missing_cost_orders = 0
    refunds_in_period_count = 0

    for (
        status,
        source_origin,
        total_vnd,
        row_actual_cost,
        row_recovered_cost,
        was_completed,
        created_at,
        completed_at,
        refunded_at,
    ) in rows:
        total = int(total_vnd)
        rec_cost = int(row_recovered_cost or 0)
        created_utc = _ensure_utc(created_at) if created_at is not None else None
        completed_utc = _ensure_utc(completed_at) if completed_at is not None else None
        refunded_utc = _ensure_utc(refunded_at) if refunded_at is not None else None

        if created_utc is not None and start_utc <= created_utc < end_utc:
            if status in order_counts:
                order_counts[status] += 1
            c_key = created_utc.astimezone(zone).date().isoformat()
            if c_key in daily_map:
                daily_map[c_key]["order_count"] = int(daily_map[c_key]["order_count"]) + 1

        if was_completed and completed_utc is not None and start_utc <= completed_utc < end_utc:
            gross_revenue_vnd += total
            comp_key = completed_utc.astimezone(zone).date().isoformat()
            origin_field = (
                "supplier_revenue_vnd" if source_origin == "supplier" else "own_revenue_vnd"
            )
            if comp_key in daily_map:
                bucket = daily_map[comp_key]
                bucket[origin_field] = int(bucket[origin_field]) + total
                bucket["net_revenue_vnd"] = int(bucket["net_revenue_vnd"]) + total
            if row_actual_cost is not None:
                known_cost = int(row_actual_cost)
                actual_cost_vnd += known_cost
                if comp_key in daily_map:
                    bucket = daily_map[comp_key]
                    bucket["gross_profit_vnd"] = int(bucket["gross_profit_vnd"]) + (
                        total - known_cost
                    )
            else:
                missing_cost_orders += 1
                if comp_key in daily_map:
                    bucket = daily_map[comp_key]
                    bucket["gross_profit_vnd"] = int(bucket["gross_profit_vnd"]) + total

        if refunded_utc is not None and start_utc <= refunded_utc < end_utc:
            refunds_in_period_count += 1
            ref_key = refunded_utc.astimezone(zone).date().isoformat()
            if ref_key in daily_map:
                daily_map[ref_key]["refunded_count"] = int(daily_map[ref_key]["refunded_count"]) + 1
            if was_completed:
                refunded_revenue_vnd += total
                recovered_cost_vnd += rec_cost
                if ref_key in daily_map:
                    bucket = daily_map[ref_key]
                    origin_field = (
                        "supplier_revenue_vnd" if source_origin == "supplier" else "own_revenue_vnd"
                    )
                    bucket[origin_field] = int(bucket[origin_field]) - total
                    bucket["net_revenue_vnd"] = int(bucket["net_revenue_vnd"]) - total
                    bucket["gross_profit_vnd"] = int(bucket["gross_profit_vnd"]) - (
                        total - rec_cost
                    )

    net_revenue_vnd = gross_revenue_vnd - refunded_revenue_vnd
    gross_profit_vnd = net_revenue_vnd - actual_cost_vnd + recovered_cost_vnd

    return {
        "start_date": start_date.isoformat(),
        "end_date": end_date.isoformat(),
        "source": source,
        "timezone": tz,
        "currency": "VND",
        "gross_revenue_vnd": gross_revenue_vnd,
        "refunded_revenue_vnd": refunded_revenue_vnd,
        "net_revenue_vnd": net_revenue_vnd,
        "actual_cost_vnd": actual_cost_vnd,
        "recovered_cost_vnd": recovered_cost_vnd,
        "gross_profit_vnd": gross_profit_vnd,
        "missing_cost_orders": missing_cost_orders,
        "order_counts": order_counts,
        "orders_created_count": sum(order_counts.values()),
        "refunds_in_period_count": refunds_in_period_count,
        "daily": list(daily_map.values()),
    }


async def operational_health(
    session: AsyncSession,
    scope: StoreScope,
    *,
    now: datetime | None = None,
) -> dict[str, int | bool]:
    """Read-only operational health counters scoped strictly to one bot."""
    bot = await _verify_bot_scope(session, scope)
    current_time = _ensure_utc(now) if now is not None else datetime.now(UTC)

    discrepancies = await reconcile_wallet_ledger(session, scope)
    paid_unsettled = int(
        await session.scalar(
            select(func.count(Order.id)).where(
                Order.bot_id == scope.bot_id,
                Order.status.in_(("pending", "processing")),
            )
        )
        or 0
    )
    needs_reconciliation = int(
        await session.scalar(
            select(func.count(Order.id)).where(
                Order.bot_id == scope.bot_id,
                Order.needs_reconciliation.is_(True),
            )
        )
        or 0
    )
    expired_leases = int(
        await session.scalar(
            select(func.count(StoreJob.id)).where(
                StoreJob.bot_id == scope.bot_id,
                StoreJob.status == "running",
                StoreJob.leased_until < current_time,
            )
        )
        or 0
    )
    needs_attention_jobs = int(
        await session.scalar(
            select(func.count(StoreJob.id)).where(
                StoreJob.bot_id == scope.bot_id,
                StoreJob.status == "needs_attention",
            )
        )
        or 0
    )
    expired_reservations = int(
        await session.scalar(
            select(func.count(InventoryItem.id)).where(
                InventoryItem.bot_id == scope.bot_id,
                InventoryItem.status == "reserved",
                InventoryItem.reserved_until < current_time,
            )
        )
        or 0
    )
    pending_bank_reviews = int(
        await session.scalar(
            select(func.count(BankEvent.id)).where(
                BankEvent.bot_id == scope.bot_id,
                BankEvent.status.in_(("needs_review", "anomaly")),
            )
        )
        or 0
    )
    setting = await session.get(BotSetting, scope.bot_id)
    alerts_enabled = True if setting is None else bool(setting.owner_order_alerts)
    missing_owner_alert_target = alerts_enabled and bot.owner_telegram_id is None

    return {
        "ledger_discrepancy_count": len(discrepancies),
        "paid_unsettled_orders_count": paid_unsettled,
        "needs_reconciliation_orders_count": needs_reconciliation,
        "expired_lease_jobs_count": expired_leases,
        "needs_attention_jobs_count": needs_attention_jobs,
        "expired_reservations_count": expired_reservations,
        "pending_bank_reviews_count": pending_bank_reviews,
        "missing_owner_alert_target": missing_owner_alert_target,
    }


__all__ = [
    "MAX_RANGE_DAYS",
    "VN_TZ",
    "local_date_bounds_utc",
    "operational_health",
    "overview",
    "resolve_timezone",
]

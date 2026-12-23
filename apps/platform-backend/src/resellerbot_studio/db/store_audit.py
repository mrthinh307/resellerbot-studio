from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from resellerbot_studio.db.models import StoreAuditEvent
from resellerbot_studio.store.scope import StoreScope


def _clean_required(value: str | int, name: str, max_len: int) -> str:
    cleaned = str(value).strip()
    if not cleaned:
        raise ValueError(f"{name} must not be blank.")
    if len(cleaned) > max_len:
        return cleaned[:max_len]
    return cleaned


async def record_store_audit(
    session: AsyncSession,
    scope: StoreScope,
    *,
    action: str,
    entity_type: str,
    entity_id: str | int,
    reason_code: str = "",
    delta_vnd: int | None = None,
) -> StoreAuditEvent:
    """Append an immutable store audit event inside the caller's transaction (never commits)."""
    if delta_vnd is not None and (isinstance(delta_vnd, bool) or not isinstance(delta_vnd, int)):
        raise ValueError("delta_vnd must be an integer or None.")

    event = StoreAuditEvent(
        bot_id=scope.bot_id,
        actor_kind=scope.actor_kind,
        actor_id=scope.actor_id,
        action=_clean_required(action, "action", 48),
        entity_type=_clean_required(entity_type, "entity_type", 32),
        entity_id=_clean_required(entity_id, "entity_id", 128),
        reason_code=reason_code.strip()[:64] if reason_code else "",
        delta_vnd=delta_vnd,
    )
    session.add(event)
    await session.flush()
    return event


async def list_store_audit(
    session: AsyncSession,
    bot_id: int,
    *,
    entity_type: str | None = None,
    entity_id: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> list[StoreAuditEvent]:
    """List append-only store audit events scoped strictly to a single bot."""
    safe_limit = max(1, min(200, int(limit)))
    safe_offset = max(0, int(offset))
    stmt = select(StoreAuditEvent).where(StoreAuditEvent.bot_id == bot_id)
    if entity_type is not None:
        stmt = stmt.where(StoreAuditEvent.entity_type == entity_type)
    if entity_id is not None:
        stmt = stmt.where(StoreAuditEvent.entity_id == str(entity_id))
    stmt = (
        stmt.order_by(StoreAuditEvent.created_at.desc(), StoreAuditEvent.id.desc())
        .limit(safe_limit)
        .offset(safe_offset)
    )
    return list((await session.scalars(stmt)).all())

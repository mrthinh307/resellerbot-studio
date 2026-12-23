from dataclasses import dataclass
from time import time

from sqlalchemy import delete, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from resellerbot_studio.db.models import AdminWebSession, PlatformUser, Tenant


@dataclass(frozen=True)
class SessionAuthRow:
    token_hash: str
    user_id: int
    email: str
    display_name: str
    role: str
    tenant_id: int | None
    telegram_user_id: int | None
    active_bot_id: int | None


class AdminSessionRepository:
    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._sessions = session_factory

    async def create(
        self, token_hash: str, user_id: int, active_bot_id: int | None, ttl: int
    ) -> None:
        now = int(time())
        async with self._sessions.begin() as session:
            await session.execute(delete(AdminWebSession).where(AdminWebSession.expires_at <= now))
            session.add(
                AdminWebSession(
                    token_hash=token_hash,
                    user_id=user_id,
                    active_bot_id=active_bot_id,
                    expires_at=now + ttl,
                )
            )

    async def get_valid(self, token_hash: str) -> SessionAuthRow | None:
        now = int(time())
        statement = (
            select(AdminWebSession, PlatformUser)
            .join(PlatformUser, AdminWebSession.user_id == PlatformUser.id)
            .outerjoin(Tenant, PlatformUser.tenant_id == Tenant.id)
            .where(
                AdminWebSession.token_hash == token_hash,
                AdminWebSession.expires_at > now,
                PlatformUser.is_active.is_(True),
                or_(PlatformUser.role == "super_admin", Tenant.status == "active"),
            )
        )
        async with self._sessions() as session:
            row = (await session.execute(statement)).one_or_none()
            if row is None:
                return None
            web_session, user = row
            return SessionAuthRow(
                token_hash=web_session.token_hash,
                user_id=user.id,
                email=user.email,
                display_name=user.display_name,
                role=user.role,
                tenant_id=user.tenant_id,
                telegram_user_id=user.telegram_user_id,
                active_bot_id=web_session.active_bot_id,
            )

    async def set_active_bot(self, token_hash: str, active_bot_id: int | None) -> bool:
        async with self._sessions.begin() as session:
            result = await session.execute(
                update(AdminWebSession)
                .where(AdminWebSession.token_hash == token_hash)
                .values(active_bot_id=active_bot_id)
            )
            return bool(result.rowcount)

    async def revoke(self, token_hash: str) -> None:
        async with self._sessions.begin() as session:
            await session.execute(
                delete(AdminWebSession).where(AdminWebSession.token_hash == token_hash)
            )

    async def revoke_for_user(self, user_id: int, *, except_token_hash: str | None = None) -> None:
        statement = delete(AdminWebSession).where(AdminWebSession.user_id == user_id)
        if except_token_hash is not None:
            statement = statement.where(AdminWebSession.token_hash != except_token_hash)
        async with self._sessions.begin() as session:
            await session.execute(statement)

    async def revoke_for_tenant(self, tenant_id: int) -> None:
        user_ids = select(PlatformUser.id).where(PlatformUser.tenant_id == tenant_id)
        async with self._sessions.begin() as session:
            await session.execute(
                delete(AdminWebSession).where(AdminWebSession.user_id.in_(user_ids))
            )

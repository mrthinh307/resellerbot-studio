from asyncio import Semaphore, to_thread
from collections import OrderedDict, deque
from hmac import digest
from secrets import token_urlsafe
from time import monotonic

from fastapi import HTTPException
from pwdlib import PasswordHash
from pwdlib.exceptions import UnknownHashError

from resellerbot_studio.db.admin_sessions import AdminSessionRepository, SessionAuthRow
from resellerbot_studio.db.platform import PlatformRepository

COOKIE_NAME = "telebot_admin"
SESSION_TTL = 8 * 60 * 60
_PASSWORD_HASH = PasswordHash.recommended()
_DUMMY_PASSWORD_HASH = _PASSWORD_HASH.hash("resellerbot-studio-timing-guard")
_MAX_PASSWORD_VERIFICATIONS = 4


def hash_password(password: str) -> str:
    return _PASSWORD_HASH.hash(password)


class AdminAuth:
    _MAX_LOGIN_KEYS = 4096

    def __init__(
        self,
        platform: PlatformRepository,
        sessions: AdminSessionRepository,
        hmac_secret: str,
    ) -> None:
        self._platform = platform
        self._sessions = sessions
        self._hmac_secret = hmac_secret
        self._attempts: OrderedDict[tuple[str, str], deque[float]] = OrderedDict()
        self._password_verifications = Semaphore(_MAX_PASSWORD_VERIFICATIONS)

    def _digest(self, token: str) -> str:
        return digest(
            self._hmac_secret.encode("utf-8"),
            f"platform-session:{token}".encode("utf-8"),
            "sha256",
        ).hex()

    async def login(
        self,
        email: str,
        password: str,
        previous_token: str | None,
        client_host: str | None = None,
    ) -> str:
        now = monotonic()
        client_id = (client_host or "unknown").strip() or "unknown"
        attempt_key = (client_id, email.strip().casefold())
        attempts = self._attempts.get(attempt_key)
        if attempts is None:
            if len(self._attempts) >= self._MAX_LOGIN_KEYS:
                self._attempts.popitem(last=False)
            attempts = deque()
            self._attempts[attempt_key] = attempts
        else:
            self._attempts.move_to_end(attempt_key)
        while attempts and now - attempts[0] >= 60:
            attempts.popleft()
        if len(attempts) >= 5:
            raise HTTPException(429, detail="rate_limited", headers={"Retry-After": "60"})

        if self._password_verifications.locked():
            raise HTTPException(429, detail="rate_limited", headers={"Retry-After": "1"})
        await self._password_verifications.acquire()
        attempts.append(now)
        try:
            record = await self._platform.get_user_by_email(email)
            target_hash = record[0].password_hash if record is not None else _DUMMY_PASSWORD_HASH
            try:
                password_matches = await to_thread(_PASSWORD_HASH.verify, password, target_hash)
            except (UnknownHashError, ValueError):
                raise HTTPException(503, detail="login_unavailable") from None
        finally:
            self._password_verifications.release()

        if record is None or not password_matches:
            raise HTTPException(401, detail="invalid_credentials")

        user, tenant = record
        if not user.is_active or (
            user.role != "super_admin" and (tenant is None or tenant.status != "active")
        ):
            raise HTTPException(403, detail="account_disabled")

        self._attempts.pop(attempt_key, None)

        await self.logout(previous_token)
        token = token_urlsafe(32)
        scope_tenant_id = None if user.role == "super_admin" else user.tenant_id
        active_bot_id = await self._platform.get_first_bot_id(tenant_id=scope_tenant_id)
        await self._sessions.create(self._digest(token), user.id, active_bot_id, SESSION_TTL)
        return token

    async def require_session(self, token: str | None) -> SessionAuthRow:
        if token and len(token) == 43:
            session = await self._sessions.get_valid(self._digest(token))
            if session is not None:
                return session
        raise HTTPException(401, detail="sign_in_required")

    async def set_active_bot(self, session: SessionAuthRow, bot_id: int) -> None:
        await self._sessions.set_active_bot(session.token_hash, bot_id)

    async def change_password(
        self, session: SessionAuthRow, current_password: str, new_password: str
    ) -> None:
        user = await self._platform.get_user_by_id(session.user_id)
        if user is None:
            raise HTTPException(401, detail="sign_in_required")
        try:
            matches = await to_thread(_PASSWORD_HASH.verify, current_password, user.password_hash)
        except (UnknownHashError, ValueError):
            raise HTTPException(503, detail="login_unavailable") from None
        if not matches:
            raise HTTPException(400, detail="invalid_current_password")

        new_hash = await to_thread(hash_password, new_password)
        await self._platform.update_password(user.id, new_hash)
        await self._sessions.revoke_for_user(user.id, except_token_hash=session.token_hash)

    async def logout(self, token: str | None) -> None:
        if token and len(token) == 43:
            await self._sessions.revoke(self._digest(token))

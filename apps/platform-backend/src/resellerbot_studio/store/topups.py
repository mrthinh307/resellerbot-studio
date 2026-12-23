import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from urllib.parse import urlencode

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from resellerbot_studio.db.banking import (
    TopupError,
    create_topup_row,
    ensure_utc,
    get_topup_by_code,
    get_topup_by_request_key,
)
from resellerbot_studio.db.models import BotBankSetting, BotInstance, WalletTopup
from resellerbot_studio.db.wallets import WalletError, get_or_create_wallet, lock_bot_for_store
from resellerbot_studio.store.scope import INT64_MAX, StoreScope, is_store_module_enabled

TOPUP_TTL_SECONDS = 1800
_SUFFIX_ALPHABET = "23456789ABCDEFGHJKLMNPQRSTUVWXYZ"
_SUFFIX_LENGTH = 8
_MAX_CODE_RETRIES = 16


@dataclass(frozen=True)
class TopupInstructions:
    """Snapshot of bank transfer instructions for a customer wallet topup."""

    topup_id: int
    bot_id: int
    telegram_user_id: int
    full_code: str
    expected_vnd: int
    environment: str
    bank_code: str
    account_number: str
    account_name: str
    status: str
    expires_at: datetime
    replayed: bool


def _utc_now(now: datetime | None = None) -> datetime:
    if now is None:
        return datetime.now(UTC)
    return ensure_utc(now)


def _validate_user_id(user_id: object) -> int:
    if isinstance(user_id, bool) or not isinstance(user_id, int):
        raise TopupError("invalid_user_id", "user_id must be a positive integer.")
    if user_id <= 0 or user_id > INT64_MAX:
        raise TopupError("invalid_user_id", "user_id exceeds valid int64 bounds.")
    return user_id


def _validate_expected_vnd(expected_vnd: object) -> int:
    if isinstance(expected_vnd, bool) or not isinstance(expected_vnd, int):
        raise TopupError("invalid_amount", "expected_vnd must be a positive integer.")
    if expected_vnd <= 0 or expected_vnd > INT64_MAX:
        raise TopupError("invalid_amount", "expected_vnd must be between 1 and INT64_MAX.")
    return expected_vnd


def _validate_request_key(request_key: object) -> str:
    if not isinstance(request_key, str):
        raise TopupError("invalid_request_key", "request_key must be a non-blank string.")
    cleaned = request_key.strip()
    if not cleaned or len(cleaned) > 128:
        raise TopupError("invalid_request_key", "request_key must be 1..128 characters.")
    return cleaned


def _to_instructions(row: WalletTopup, *, replayed: bool) -> TopupInstructions:
    return TopupInstructions(
        topup_id=int(row.id),
        bot_id=int(row.bot_id),
        telegram_user_id=int(row.telegram_user_id),
        full_code=row.full_code,
        expected_vnd=int(row.expected_vnd),
        environment=row.environment,
        bank_code=row.bank_code,
        account_number=row.account_number,
        account_name=row.account_name,
        status=row.status,
        expires_at=ensure_utc(row.expires_at),
        replayed=replayed,
    )


def _generate_suffix() -> str:
    return "".join(secrets.choice(_SUFFIX_ALPHABET) for _ in range(_SUFFIX_LENGTH))


def build_sepay_qr_url(
    bank_code: str,
    account_number: str,
    amount_vnd: int,
    memo_code: str,
) -> str:
    """Build a SePay VietQR image URL for a bank transfer top-up or pay-now order."""
    query = urlencode(
        {
            "acc": account_number.strip(),
            "bank": bank_code.strip(),
            "amount": str(int(amount_vnd)),
            "des": memo_code.strip(),
        }
    )
    return f"https://qr.sepay.vn/img?{query}"


async def create_topup_in_session(
    session: AsyncSession,
    scope: StoreScope,
    user_id: int,
    *,
    expected_vnd: int,
    request_key: str,
    bot: BotInstance | None = None,
    now: datetime | None = None,
) -> TopupInstructions:
    """Create (or idempotently replay) a 30-minute topup inside an active transaction."""
    uid = _validate_user_id(user_id)
    amount = _validate_expected_vnd(expected_vnd)
    clean_key = _validate_request_key(request_key)
    current_time = _utc_now(now)

    if bot is None:
        try:
            bot = await lock_bot_for_store(session, scope)
        except WalletError as exc:
            raise TopupError(exc.code, str(exc)) from exc

    # Idempotent replay check comes before mutable enabled/status checks.
    existing = await get_topup_by_request_key(session, scope.bot_id, clean_key, for_update=True)
    if existing is not None:
        if int(existing.telegram_user_id) != uid or int(existing.expected_vnd) != amount:
            raise TopupError(
                "request_key_conflict",
                "request_key was already used with a different user or amount.",
            )
        return _to_instructions(existing, replayed=True)

    if not is_store_module_enabled(bot.enabled_modules):
        raise TopupError("store_module_disabled", "Store module is not enabled for this bot.")
    if bot.status in {"paused", "suspended", "archived"}:
        raise TopupError("bot_not_active", "This bot is not currently accepting new topups.")

    bank_settings = await session.scalar(
        select(BotBankSetting).where(BotBankSetting.bot_id == scope.bot_id)
    )
    if (
        bank_settings is None
        or not bank_settings.is_enabled
        or not bank_settings.bank_code
        or not bank_settings.account_number
        or not bank_settings.account_name
        or not bank_settings.webhook_secret_encrypted
    ):
        raise TopupError(
            "bank_topup_disabled",
            "Bank transfer topups are not configured or enabled for this bot.",
        )

    wallet = await get_or_create_wallet(session, scope, uid)
    expires_at = current_time + timedelta(seconds=TOPUP_TTL_SECONDS)

    for _ in range(_MAX_CODE_RETRIES):
        full_code = f"NP{wallet.deposit_code}{_generate_suffix()}"
        try:
            async with session.begin_nested():
                row = await create_topup_row(
                    session,
                    bot_id=scope.bot_id,
                    telegram_user_id=uid,
                    request_key=clean_key,
                    full_code=full_code,
                    expected_vnd=amount,
                    environment=bank_settings.environment,
                    bank_code=bank_settings.bank_code,
                    account_number=bank_settings.account_number,
                    account_name=bank_settings.account_name,
                    expires_at=expires_at,
                    status="pending",
                    created_at=current_time,
                )
            return _to_instructions(row, replayed=False)
        except IntegrityError:
            replay = await get_topup_by_request_key(
                session, scope.bot_id, clean_key, for_update=True
            )
            if replay is not None:
                if int(replay.telegram_user_id) != uid or int(replay.expected_vnd) != amount:
                    raise TopupError(
                        "request_key_conflict",
                        "request_key was already used with a different user or amount.",
                    ) from None
                return _to_instructions(replay, replayed=True)
            continue

    raise TopupError("topup_code_exhausted", "Could not allocate a unique topup code.")


async def create_topup(
    session_factory: async_sessionmaker[AsyncSession],
    scope: StoreScope,
    user_id: int,
    *,
    expected_vnd: int,
    request_key: str,
    now: datetime | None = None,
) -> TopupInstructions:
    """Create (or idempotently replay) a 30-minute VND bank transfer topup request."""
    async with session_factory.begin() as session:
        return await create_topup_in_session(
            session,
            scope,
            user_id,
            expected_vnd=expected_vnd,
            request_key=request_key,
            now=now,
        )


async def get_topup_status(
    session_factory: async_sessionmaker[AsyncSession],
    scope: StoreScope,
    user_id: int,
    full_code: str,
) -> TopupInstructions | None:
    """Fetch topup instructions strictly scoped to (bot_id, tenant_id, user_id)."""
    uid = _validate_user_id(user_id)
    async with session_factory() as session:
        bot = await session.scalar(
            select(BotInstance.id).where(
                BotInstance.id == scope.bot_id,
                BotInstance.tenant_id == scope.tenant_id,
            )
        )
        if bot is None:
            return None
        row = await get_topup_by_code(session, scope.bot_id, full_code)
        if row is None or int(row.telegram_user_id) != uid:
            return None
        return _to_instructions(row, replayed=False)


__all__ = [
    "TOPUP_TTL_SECONDS",
    "TopupInstructions",
    "build_sepay_qr_url",
    "create_topup",
    "create_topup_in_session",
    "get_topup_status",
]
